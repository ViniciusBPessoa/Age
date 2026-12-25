"""Aprovar um plano: o único caminho que escreve na agenda.

ARQUITETURA.md §5.8. Dois canais chegam aqui, o clique no cartão e o
"pode" na conversa, e os dois precisam das mesmas garantias:

- **do dono**: o plano é lido com `user_id` e sob RLS;
- **uma vez só**: a linha do plano é travada antes de olhar o estado.
  Dois pedidos ao mesmo tempo viram um depois do outro, e o segundo
  encontra o plano decidido;
- **da versão vista**: se o cliente manda a versão de cada item, item que
  mudou no meio do caminho não é aplicado.

Antes disto, repetir o pedido criava o evento de novo (medido: 5 pedidos
simultâneos, 5 eventos iguais).
"""

from __future__ import annotations

import logging
from uuid import UUID

from age_contracts.logs import descreve
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.calendar.local import LocalCalendar
from app.adapters.tasks.local import LocalTasks
from app.domain.plan_diff import ItemStatus, Plan, PlanStatus, Target
from app.domain.plan_executor import ExecutionResult, apply_plan
from app.repositories.plans import load_plan, mark_applied, record_undo_log
from app.repositories.study import link_sessions_to_events
from app.repositories.tasks import LOCAL_EVENTS, LOCAL_TASKS, create_link
from app.services import provas, sessoes_do_plano
from app.services.registros import Registros

log = logging.getLogger("core-api.aprovacao")


class PlanoNaoEncontrado(LookupError):
    """Não existe, ou é de outra conta: a resposta é a mesma."""


class PlanoJaDecidido(Exception):
    """Aplicado, rejeitado ou expirado. Aprovação não se repete."""


class PropostaMudou(Exception):
    """O que se quer aprovar não é mais o que estava na tela."""


async def aprovar_plano(
    db: AsyncSession,
    user_id: UUID,
    plan_id: UUID,
    *,
    item_ids: list[UUID] | None = None,
    versoes: dict[UUID, str] | None = None,
    confirm_blocking: bool = False,
) -> ExecutionResult:
    plan = await load_plan(db, user_id, plan_id, travar=True)
    if plan is None:
        raise PlanoNaoEncontrado
    if plan.status != PlanStatus.PROPOSED:
        raise PlanoJaDecidido
    _conferir_o_que_foi_visto(plan, item_ids, versoes)

    result = await apply_plan(
        plan,
        LocalCalendar(db=db, user_id=user_id),
        # A porta de tarefa vai sempre, mesmo em plano só de agenda: o
        # executor só a usa se houver item `Target.TASK`, e instanciar é
        # barato. Decidir aqui duplicaria uma regra que é do executor.
        tasks=LocalTasks(db=db, user_id=user_id),
        registros=Registros(db, user_id),
        item_ids=item_ids,
        confirm_blocking=confirm_blocking,
    )

    # Recusa de pré-voo NÃO encerra a proposta: é um PEDIDO de
    # confirmação. Nada foi tentado, nada foi escrito, e a proposta segue
    # esperando.
    if result.refused_upfront:
        return result

    await mark_applied(db, user_id, plan_id, result)
    await record_undo_log(db, user_id, plan_id, result)
    await sessoes_do_plano.acompanhar(db, user_id, plan, result)
    await provas.acompanhar(db, user_id, plan, result)
    await _vincular(db, user_id, plan, result)
    return result


def _conferir_o_que_foi_visto(
    plan: Plan, item_ids: list[UUID] | None, versoes: dict[UUID, str] | None
) -> None:
    pendentes = {i.id: i for i in plan.items if i.status == ItemStatus.PENDING}
    pedidos = set(item_ids) if item_ids is not None else set(pendentes)

    # Item que saiu da proposta (descartado em outra aba): aprovar "o
    # resto" calado seria decidir pela pessoa.
    if not pedidos <= set(pendentes):
        raise PropostaMudou
    if versoes is None:
        return

    # Aceitar um item arrasta os ligados a ele (§5.7.1), então a versão
    # deles também precisa ter sido vista.
    alcance = {g.id for i in pedidos for g in plan.linked_group(i)} | pedidos
    for item_id in alcance & set(pendentes):
        if versoes.get(item_id) != pendentes[item_id].versao:
            raise PropostaMudou


async def _vincular(
    db: AsyncSession, user_id: UUID, plan: Plan, result: ExecutionResult
) -> None:
    """Liga o que acabou de entrar. Falha aqui não derruba a aprovação.

    Os eventos já estão na agenda; perder o vínculo é degradação (o painel
    de estudo fica incompleto, a tarefa não diz "3h reservadas"), não
    corrupção. Cada passo num savepoint: sem ele, o erro de um abortaria a
    transação inteira, com os eventos junto.
    """
    try:
        async with db.begin_nested():
            sessoes = await link_sessions_to_events(db, user_id, plan.id)
        if sessoes:
            log.info("%d sessões de estudo vinculadas", sessoes)
    except Exception as exc:  # noqa: BLE001
        log.warning(
            "não foi possível vincular sessões de estudo: %s", descreve(exc)
        )

    try:
        async with db.begin_nested():
            pares = await _persist_task_event_links(db, user_id, plan, result)
        if pares:
            log.info("%d pares tarefa/evento vinculados", pares)
    except Exception as exc:  # noqa: BLE001
        log.warning("não foi possível vincular tarefa e evento: %s", descreve(exc))


async def _persist_task_event_links(db, user_id, plan, result) -> int:
    """Grava em `task_event_links` os pares que acabaram de ser aplicados.

    São DUAS origens, e a diferença entre elas é a razão de o segundo
    laço existir:

    1. **`item.links`** — o par proposto junto, em que os dois lados são
       itens DESTE plano (`reserve_time_for_task`). O vínculo só é
       gravado quando os dois foram aplicados com sucesso: gravar com
       meio par seria pior que não gravar, porque o Age afirmaria ter
       reservado tempo para uma tarefa que não existe. Como o executor
       reverte o grupo inteiro na falha parcial (§5.8), "os dois
       aplicados" é a situação normal, e a checagem cobre o caso em que
       a reversão também falhou.

    2. **`item.event_refs`** — o bloco que JÁ ESTAVA na agenda. Aqui o
       lado do evento não é item de plano nenhum, e era exatamente isso
       que o código perdia: o laço de `links` resolve cada id com
       `plan.item(...)`, que devolve `None` para quem não é item deste
       plano, e o vínculo morria num `continue`. Medido na conta de
       verdade: 8 tarefas pedidas "vinculadas a esses horários", 8
       linhas de `plan_items` com `links = []`, zero vínculos, e uma
       resposta afirmando "todos ligados ao bloco em que cada um cabe".

    A garantia é a mesma nas duas, com provas diferentes: do lado da
    tarefa, `applied_ref` só existe se a linha foi criada agora; do lado
    do evento, `event_refs` só chega aqui depois de `promote_drafts`
    resolver o id contra a agenda sob RLS.
    """
    applied_ref = {r.item_id: r.applied_ref for r in result.applied}
    pairs = 0

    for item in plan.items:
        if item.target != Target.TASK or not item.links:
            continue
        task_ref = applied_ref.get(item.id)
        if not task_ref:
            continue

        for linked_id in item.links:
            other = plan.item(linked_id)
            if other is None or other.target != Target.EVENT:
                continue
            event_ref = applied_ref.get(other.id)
            if not event_ref:
                # O evento não foi aplicado: não há bloco para apontar.
                continue

            await create_link(
                db,
                user_id,
                task_ref_kind=LOCAL_TASKS,
                task_ref_id=str(task_ref),
                event_ref_kind=LOCAL_EVENTS,
                event_ref_id=str(event_ref),
                plan_id=plan.id,
            )
            pairs += 1

    for item in plan.items:
        if item.target != Target.TASK or not item.event_refs:
            continue
        task_ref = applied_ref.get(item.id)
        if not task_ref:
            continue

        for kind, event_ref in item.event_refs:
            # `plan_id` vai junto para o desfazer achar estes vínculos
            # por `remove_links_for_plan`, igual aos do par proposto.
            #
            # `create_link` é idempotente pelo índice único parcial,
            # então religar um par que já existe não duplica nem falha —
            # o que importa porque a mesma tarefa pode cobrir o mesmo
            # bloco em dois planos diferentes.
            await create_link(
                db,
                user_id,
                task_ref_kind=LOCAL_TASKS,
                task_ref_id=str(task_ref),
                event_ref_kind=kind,
                event_ref_id=str(event_ref),
                plan_id=plan.id,
            )
            pairs += 1

    return pairs
