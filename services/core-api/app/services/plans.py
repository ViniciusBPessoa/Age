"""Rever um plano: listar, abrir, rejeitar, mexer num item e desfazer (§5.8).

Aprovar fica em `aprovacao.py`; criar a partir do rascunho, em `plan_store.py`.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from age_contracts.logs import descreve
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.calendar.local import LocalCalendar
from app.adapters.tasks.local import LocalTasks
from app.core.erros import NaoEncontrado, PedidoInvalido
from app.domain.plan_diff import Plan
from app.domain.registro import Registro
from app.repositories import plans
from app.repositories.tasks import remove_links_for_plan
from app.services import sessoes_do_plano
from app.services.plan_store import promote_drafts
from app.services.registros import Registros

log = logging.getLogger("core-api.plans")


async def listar(
    db: AsyncSession, user_id: UUID, *, filtro: str, limite: int
) -> list[Plan]:
    # Promove rascunhos do worker antes de listar (§2.3.2).
    await promote_drafts(db, user_id)
    out = []
    for plan_id in await plans.ids_dos_planos(db, user_id, filtro, limite):
        plan = await plans.load_plan(db, user_id, plan_id)
        if plan is not None:
            out.append(plan)
    return out


async def abrir(db: AsyncSession, user_id: UUID, plan_id: UUID) -> Plan:
    await promote_drafts(db, user_id)
    return await _exigir(db, user_id, plan_id)


async def _exigir(db: AsyncSession, user_id: UUID, plan_id: UUID) -> Plan:
    plan = await plans.load_plan(db, user_id, plan_id)
    if plan is None:
        raise NaoEncontrado("plan_not_found", "Plano não encontrado.")
    return plan


async def rejeitar(db: AsyncSession, user_id: UUID, plan_id: UUID) -> None:
    await _exigir(db, user_id, plan_id)
    await plans.mark_rejected(db, user_id, plan_id)


def _item_desconhecido() -> NaoEncontrado:
    return NaoEncontrado("item_not_found", "Item não encontrado ou já decidido.")


async def descartar_item(db: AsyncSession, user_id: UUID, item_id: UUID) -> None:
    """Descarta UM item proposto, sem mexer nos outros do mesmo plano.

    Existe por um relato direto: "está lá como proposta, não posso mais
    alterar, não posso mais editar". O `reject` do plano inteiro já
    existia, mas quem recebeu 18 blocos de estudo e quer tirar 3 não
    tinha como — era tudo ou nada.

    Só toca item `pending`: aplicado já virou evento na agenda, e
    apagar de lá é operação de agenda, não de plano (§5.8).
    """
    if not await plans.descartar_item(db, user_id, item_id):
        raise _item_desconhecido()


async def remarcar_item(
    db: AsyncSession, user_id: UUID, item_id: UUID, start: datetime, end: datetime
) -> None:
    """Muda o horário de um item proposto antes de aprová-lo.

    O par natural do descarte: "esse bloco serve, mas não às 8h15".
    Sem isto a única saída é rejeitar e pedir tudo de novo ao modelo,
    gastando um turno para mover meia hora.

    Edita só `start` e `end` do payload. Título e calendário saem do
    que foi proposto: o que esta função resolve é horário, e abrir o
    payload inteiro à edição transformaria aprovação em formulário.
    """
    if end <= start:
        raise PedidoInvalido("invalid_window", "O fim precisa vir depois do início.")
    if not await plans.remarcar_item(db, user_id, item_id, start, end):
        raise _item_desconhecido()


@dataclass(frozen=True)
class Desfeito:
    feitos: int
    total: int
    problemas: list[str]


async def desfazer_plano(db: AsyncSession, user_id: UUID, plan_id: UUID) -> Desfeito:
    """Desfaz um plano aplicado, dentro da janela de 7 dias (§5.8).

    A reversão é compensatória: deletar o que criamos, mover de volta o
    que movemos, recriar o que deletamos. Fingir atomicidade seria
    mentira, então o que não deu é reportado.
    """
    records = await plans.a_desfazer(db, user_id, plan_id)
    if not records:
        raise NaoEncontrado("nothing_to_undo", "Não há nada para desfazer neste plano.")

    provider = LocalCalendar(db=db, user_id=user_id)
    tasks = LocalTasks(db=db, user_id=user_id)
    undone = 0
    problems: list[str] = []

    for _item_id, op, snapshot, applied_ref, target in records:
        # SAVEPOINT por item. Sem isto, a primeira exceção aborta a
        # transação inteira e todos os itens seguintes falham com
        # `current transaction is aborted` — o try/except por item não
        # funciona no Postgres sem savepoint.
        #
        # Importa porque a reversão é compensatória (§5.8): desfazer 3
        # de 4 é melhor que desfazer nenhum, e o usuário precisa saber
        # exatamente o que sobrou.
        try:
            async with db.begin_nested():
                if target == "record":
                    registro = plans.payload_from_json(snapshot)
                    if isinstance(registro, Registro):
                        await Registros(db, user_id).desfazer(registro)
                elif target == "task":
                    await _undo_task(tasks, op, snapshot, applied_ref)
                elif op == "CREATE" and applied_ref:
                    # O id aplicado é o do primeiro: numa série, saem todos.
                    await provider.delete_series(applied_ref)
                elif op in ("MOVE", "UPDATE") and snapshot:
                    await provider.restore_from_snapshot(snapshot)
                    await sessoes_do_plano.seguir_evento(db, user_id, snapshot["id"])
                elif op == "DELETE" and applied_ref:
                    await provider.restore_event(applied_ref)
            undone += 1
        except Exception as exc:  # noqa: BLE001
            title = (snapshot or {}).get("title", applied_ref or "item")
            log.warning("falha ao desfazer %s: %s", op, descreve(exc))
            problems.append(f"'{title}' não pôde ser revertido")

    # Os vínculos criados pelo plano saem junto: um par desfeito não
    # deve continuar afirmando que a tarefa tem tempo reservado.
    try:
        await remove_links_for_plan(db, user_id, plan_id)
    except Exception as exc:  # noqa: BLE001
        log.warning("não foi possível remover vínculos do plano: %s", descreve(exc))

    await sessoes_do_plano.desfazer(db, user_id, plan_id)
    await plans.marcar_desfeito(db, user_id, plan_id)
    return Desfeito(feitos=undone, total=len(records), problemas=problems)


async def _undo_task(tasks, op: str, snapshot: dict | None, ref: str | None):
    """Reversão compensatória na porta de tarefa (§5.8).

    `COMPLETE` é o caso que merece atenção: desfazer significa REABRIR,
    e uma tarefa marcada como feita por engano desaparece da lista sem
    a pessoa saber. É a reversão que mais importa funcionar.
    """
    if op == "CREATE" and ref:
        await tasks.delete_task("", ref)
    elif op == "DELETE" and ref:
        await tasks.restore_task(ref)
    elif op == "COMPLETE" and ref:
        await tasks.reopen_task((snapshot or {}).get("list_id", ""), ref)
    elif op in ("MOVE", "UPDATE") and snapshot:
        await tasks.update_task(plans.task_from_json(snapshot))
