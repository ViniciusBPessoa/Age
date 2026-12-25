"""Promoção de rascunhos: `ai.plan_drafts` vira `core.plans`.

ARQUITETURA.md §5.7 e §2.3.2. Resolve os eventos referenciados e valida
conflitos. A validação roda aqui, na leitura — não na proposta — então um
conflito que surgiu nesse intervalo aparece.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from age_contracts.logs import descreve
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.plan_diff import (
    DEFAULT_TTL,
    DiffItem,
    Op,
    Plan,
    Target,
    validate_plan,
)
from app.domain.plan_draft import build_item, relink
from app.ports.calendar import BusyInterval, Event, Flexibility
from app.ports.tasks import Task
from app.repositories import plans as repo
from app.repositories import preferences as preferencias
from app.services import series
from app.services.calendar_access import (
    load_policy,
    read_events,
    read_events_longo,
)
from app.services.registros import montar as montar_registro

log = logging.getLogger("core-api.plan_store")


# ---------------------------------------------------------------
# Promoção de rascunho
# ---------------------------------------------------------------
async def promote_drafts(db: AsyncSession, user_id: UUID) -> list[UUID]:
    """Converte rascunhos do worker em planos validados.

    Idempotente: rascunho já promovido é ignorado.

    `FOR UPDATE SKIP LOCKED` não é otimização, é correção.

    Desde que `GET /conversations/{id}/messages` também promove, DUAS
    rotas chamam esta função, e no fim de um turno a tela chama as duas
    quase juntas. Medido na conta do usuário: `/plans` às 23:57:47.938
    e `/messages` às 23:57:47.944 — **6 milissegundos** de diferença.

    As duas transações leram o mesmo rascunho com `promoted = false`,
    as duas promoveram, e o usuário ficou com DOIS planos idênticos de
    7 itens: 12 cartões onde deviam haver 6. Foi o que ele relatou como
    "ele marcou coisa duplicada, fez uma lambança".

    `SKIP LOCKED` e não só `FOR UPDATE`: quem perde a corrida pula o
    rascunho em vez de esperar e promover depois. Esperar daria o mesmo
    resultado duplicado, só mais devagar — o `UPDATE` do vencedor ainda
    não estaria visível para a outra transação.

    Meu teste de idempotência não pegou isto porque rodava as duas
    promoções EM SEQUÊNCIA, e em sequência o código antigo acertava.
    """
    drafts = await repo.rascunhos_pendentes(db, user_id)
    if not drafts:
        return []

    created: list[UUID] = []
    for draft_id, _turn_id, conversation_id, summary, items in drafts:
        try:
            # Savepoint: sem ele, um erro do Postgres neste rascunho
            # deixaria a transação inteira abortada, e o UPDATE abaixo
            # derrubaria a leitura da conversa em toda visita.
            async with db.begin_nested():
                plan_id = await _promote_one(
                    db, user_id, conversation_id, summary, items or []
                )
        except Exception as exc:  # noqa: BLE001
            # Rascunho ruim não deve impedir os outros nem travar a
            # leitura da conversa. Marca como promovido para não ficar
            # tentando eternamente.
            log.warning(
                "rascunho %s não pôde ser promovido: %s", draft_id, descreve(exc)
            )
            await repo.encerrar_rascunho(db, user_id, draft_id)
            continue

        await repo.encerrar_rascunho(db, user_id, draft_id, plan_id)
        created.append(plan_id)

    return created


async def build_plan_from_items(
    db: AsyncSession,
    user_id: UUID,
    *,
    summary: str,
    raw_items: list[dict],
    conversation_id: UUID | None = None,
) -> UUID:
    """Cria um plano a partir de itens montados pela UI, não pelo LLM.

    Existe para os botões que §8.1 descreve como atalhos do chat — o
    "reservar tempo" da lista de tarefas é o primeiro deles: "chama
    `POST /api/tasks/{id}/schedule`, que gera o par ligado — mesmo
    resultado de pedir no chat, sem precisar escrever".

    ## Por que não pela fila, como o worker faz

    O caminho do worker é inserir em `ai.plan_drafts` e deixar o
    core-api promover. Não serve aqui, e a razão é a fronteira de
    §2.3.2: o `core_api` tem **SELECT** em `ai`, e um `UPDATE` cirúrgico
    só nas colunas `promoted` e `promoted_plan_id` (migration 0004 do
    ai-worker). Ele não pode inserir rascunho, e alargar esse GRANT para
    acomodar um botão de UI trocaria uma garantia estrutural por
    conveniência — o schema `ai` deixaria de ser escrito só por quem o
    possui.

    Passar pelo worker também seria pior em produto: a reserva de tempo
    aqui não precisa de modelo nenhum. O horário vem do `find_free_slots`
    (determinístico, §5.3) ou do próprio usuário, e enfileirar um job de
    LLM para montar um item que a UI já conhece gastaria token e
    adicionaria a latência da fila a um clique.

    ## O que ela NÃO faz

    Não aplica. Devolve o id de um plano `proposed`, que passa pela
    mesma revisão granular de §5.8 — inclusive a detecção de conflito,
    porque `validate_plan` roda igual. Um atalho que escrevesse direto
    na agenda seria um segundo caminho de escrita sem `PlanDiff`, sem
    motivo registrado e fora do `plan_undo_log`.
    """
    return await _promote_one(db, user_id, conversation_id, summary, raw_items)


async def _promote_one(
    db: AsyncSession,
    user_id: UUID,
    conversation_id: UUID | None,
    summary: str | None,
    raw_items: list[dict],
) -> UUID:
    policy = await load_policy(db, user_id)

    # Rascunhos de ROTINA são tratados antes: cada um vira a série em
    # `core.routines` mais um item de plano por ocorrência da janela.
    #
    # Por que a série é criada aqui e não na aplicação: ela não é uma
    # mudança de agenda, é a declaração do compromisso. O que passa por
    # aprovação são os EVENTOS — e sem a série existindo, as ocorrências
    # não teriam a que pertencer, e "fui à academia essa semana?" ficaria
    # sem resposta porque não haveria aderência para consultar.
    #
    # A série nasce pausada em `routines.paused_at`? Não: nasce ativa,
    # mas sem nenhum evento na agenda até a aprovação. É o estado
    # honesto — o compromisso existe, o tempo ainda não foi reservado.
    expanded_items: list[dict] = []
    for raw in raw_items:
        if raw.get("target") != "routine":
            expanded_items.append(raw)
            continue
        try:
            expanded_items.extend(
                await _promote_routine(db, user_id, raw, policy.timezone)
            )
        except (ValueError, KeyError) as exc:
            log.info("rascunho de rotina descartado: %s", descreve(exc))

    raw_items = expanded_items

    # Calendario de escrita, resolvido AQUI e nao no executor: o
    # executor recebe o provedor por porta (secao 3.2) e nao deve saber
    # o conceito de "calendario default". Resolver aqui tambem deixa o
    # item do plano completo quando o usuario o revisa.
    write_calendar_id = await _resolve_write_calendar(db, user_id)
    # Mesma resolução para a lista: o executor recebe a porta e não
    # deve conhecer o conceito de "lista default" (§3.3).
    write_list_id = await _resolve_write_list(db, user_id, raw_items)
    existing_tasks = await _load_tasks_by_id(db, user_id, raw_items)
    # Blocos que JÁ ESTÃO na agenda e que alguma tarefa passa a cobrir
    # (§5.7.1). Resolvidos por ID, e não pela janela de `read_events`
    # abaixo: a janela é derivada dos horários DO PLANO, então um plano
    # só de tarefas tem janela "de ontem até daqui a 7 dias" e perderia
    # justamente o bloco de duas semanas à frente.
    blocos_resolvidos = await _resolver_blocos(db, user_id, raw_items)
    items: list[DiffItem] = []
    # Mapa do id do rascunho para o id do DiffItem, para refazer os
    # vínculos do par ligado (§5.7.1) depois de todos os itens
    # existirem — um item pode referenciar outro que vem depois.
    draft_to_item: dict[str, UUID] = {}

    # Janela que cobre todos os itens, para carregar o contexto de
    # validação de uma vez.
    moments = []
    for raw in raw_items:
        payload = raw.get("payload", {})
        for key in ("start", "new_start"):
            if payload.get(key):
                try:
                    moments.append(datetime.fromisoformat(payload[key]))
                except ValueError:
                    pass

    now = datetime.now(UTC)
    # A janela cobre os EVENTOS DO PLANO, não de hoje até eles. Incluir
    # `now` no mínimo parecia defensivo e quebrava qualquer plano para
    # daqui a mais de 90 dias: a janela virava "hoje até o evento" e
    # estourava o limite de §7.0.
    if moments:
        window_start = min(moments) - timedelta(days=1)
        window_end = max(moments) + timedelta(days=1)
    else:
        # Sem horário em nenhum item: janela curta em torno de agora.
        window_start = now - timedelta(days=1)
        window_end = now + timedelta(days=7)

    # `para_modelo`: o aviso de choque fica guardado na proposta, e a conversa
    # o lê de volta ao confirmar.
    existing = await read_events_longo(
        db, user_id, window_start, window_end, para_modelo=True
    )
    # Compromisso de fora não pode ser movido nem apagado, nem por proposta.
    by_id = {e.id: e for e in existing if e.id and e.externo is None}
    # Dos mesmos eventos, e não de `read_busy`: aquela recusa período maior
    # que 90 dias, e um plano com prova no fim do semestre se perdia.
    busy = [
        BusyInterval(start=e.start, end=e.end) for e in existing if e.ocupa
    ]

    # A janela sai dos horários DO PLANO, e um item que só REFERENCIA um
    # evento (MOVE, DELETE) não traz horário nenhum — então não empurra
    # a janela. Sem nenhum horário em item nenhum, a janela vira "ontem
    # até daqui a 7 dias", e um evento de novembro cai fora dela.
    #
    # Medido na conta real em 25/10/2026: três ids recusados com "não
    # existe na agenda" eram os filmes da Pixar, vivos em
    # `core.local_events`. O plano nasceu vazio e a tela ofereceu
    # "Aplicar os 0 itens".
    #
    # `_resolver_blocos` nunca teve esse problema porque resolve POR ID,
    # e a docstring de `task_store.resolve_events` já dizia por quê:
    # obrigar quem chama a reconstruir a janela certa "falharia em
    # silêncio justamente para o bloco que está um dia fora dela".
    by_id.update(await _eventos_referenciados(db, user_id, raw_items, by_id))

    for index, raw in enumerate(raw_items):
        op = raw.get("op", "")
        reason = (raw.get("reason") or "").strip()
        payload = raw.get("payload", {})

        if not reason:
            # `reason` é obrigatório por contrato (§5.6). Rascunho sem
            # ele é descartado em vez de ganhar motivo inventado.
            log.info("item %s descartado: sem reason", index)
            continue

        try:
            if raw.get("target") == "record":
                items.append(
                    DiffItem(
                        id=uuid4(),
                        target=Target.RECORD,
                        op=Op.CREATE,
                        reason=reason,
                        sequence=index,
                        after=await montar_registro(
                            db, user_id, payload, timezone=policy.timezone
                        ),
                    )
                )
                continue
            item = build_item(
                op=op,
                target=raw.get("target", "event"),
                reason=reason,
                payload=payload,
                sequence=index,
                existing=by_id,
                existing_tasks=existing_tasks,
                timezone=policy.timezone,
                write_calendar_id=write_calendar_id,
                write_list_id=write_list_id,
                blocos_resolvidos=blocos_resolvidos,
            )
        except (ValueError, KeyError, TypeError) as exc:
            log.info("item %s descartado: %s", index, descreve(exc))
            continue

        if item is not None:
            items.append(item)
            if raw.get("id"):
                draft_to_item[str(raw["id"])] = item.id

    # Vínculos, agora que todos os itens têm id definitivo. Um item cujo
    # par foi descartado perde o vínculo em vez de apontar para o vazio:
    # meio par é pior que nenhum, e `linked_group` trataria um id
    # inexistente como grupo de um só.
    items = relink(items, raw_items, draft_to_item)
    items, repetem = await series.conferir(db, user_id, items, policy.tz)

    # Plano sem NENHUM item não vira cartão.
    #
    # Medido na conta real: o Age respondeu "Preparei os 4 vínculos,
    # todos aceitos", com os quatro numa tabela, e a tela mostrou
    # "0 itens · 0 marcados" com o botão "Aplicar os 0 itens". Os quatro
    # haviam caído um a um, cada um com seu `log.info`, e o plano nasceu
    # assim mesmo.
    #
    # Um cartão que não pode aplicar nada é pior que erro nenhum: ele
    # confirma por escrito o que não aconteceu. Levantar aqui faz o
    # chamador registrar `log.warning` — visível — e marcar o rascunho
    # como promovido, sem ficar tentando eternamente.
    #
    # Isto NÃO é o caso de ALGUNS itens caírem: esse continua gerando
    # plano com os que sobraram, porque aprovação é granular (§5.8).
    if raw_items and not items:
        raise ValueError(
            f"todos os {len(raw_items)} itens foram descartados; "
            "não há plano para propor"
        )

    plan = Plan(
        id=uuid4(),
        user_id=user_id,
        conversation_id=conversation_id,
        items=items,
        summary=summary or "",
        expires_at=now + DEFAULT_TTL,
    )
    plan = validate_plan(
        plan,
        busy,
        [e for e in existing if e.flexibility == Flexibility.FIXED and e.ocupa],
        now=now,
        max_hours_per_day=policy.max_hours_per_day,
        series=repetem,
    )

    await repo.persist_plan(db, plan)
    return plan.id


async def _resolve_write_calendar(db: AsyncSession, user_id: UUID) -> str:
    """Onde o Age escreve por padrao.

    Respeita `default_write_calendar_id` das preferencias (modo hibrido,
    secao 3.2.1); senao usa o calendario nativo, criando-o se preciso.
    """
    from app.adapters.calendar.local import LocalCalendar

    preferred = await preferencias.calendario_de_escrita(db, user_id)

    if preferred:
        return preferred

    local = LocalCalendar(db=db, user_id=user_id)
    default = await local.ensure_default_calendar()
    return default.id


async def _promote_routine(
    db: AsyncSession, user_id: UUID, raw: dict, timezone_name: str
) -> list[dict]:
    """Cria a série e devolve um rascunho de evento por ocorrência.

    A janela é de 28 dias por padrão — o mesmo horizonte que §5.9.4 usa
    para contar conflitos ("só 2 conflitos no mês"). Materializar um ano
    de uma vez encheria a agenda de eventos que o usuário ainda não
    decidiu manter, e cada rematerialização é idempotente, então não há
    perda em fazer por janelas.
    """
    from datetime import timedelta as _td

    from app.repositories.routines import create_routine, materialize

    payload = raw.get("payload", {})
    reason = (raw.get("reason") or "").strip()
    if not reason:
        raise ValueError("rotina sem reason")

    title = payload.get("title")
    rrule = payload.get("rrule")
    first_start = payload.get("first_start")
    duration_min = payload.get("duration_min")
    if not (title and rrule and first_start and duration_min):
        raise ValueError("rotina incompleta")

    from zoneinfo import ZoneInfo

    tz = ZoneInfo(timezone_name)
    started = datetime.fromisoformat(first_start)
    if started.tzinfo is None:
        started = started.replace(tzinfo=tz)

    routine_id = await create_routine(
        db,
        user_id,
        title=title,
        rrule=rrule,
        duration_min=int(duration_min),
        started_at=started,
        flexibility=payload.get("flexibility", "flexible"),
        target_per_week=payload.get("target_per_week"),
    )

    routine = await _load_routine_for_promotion(db, user_id, routine_id)
    window_end = started + _td(days=28)
    await materialize(
        db, user_id, routine, window_start=started, window_end=window_end
    )

    from app.domain.routines import expand

    occurrences = expand(
        routine, window_start=started, window_end=window_end
    )

    # Um item de plano por ocorrência. O usuário aprova a série inteira
    # ou escolhe quais ocorrências quer — aprovação granular de §8.1
    # funciona aqui sem nada especial, porque cada ocorrência é um item.
    out: list[dict] = []
    for index, occurrence in enumerate(occurrences):
        out.append(
            {
                "id": f"{raw.get('id')}-{index}",
                "op": "CREATE",
                "target": "event",
                "reason": (
                    reason
                    if index == 0
                    else f"{reason} (ocorrência {index + 1} da série)"
                ),
                "payload": {
                    "title": title,
                    "start": occurrence.start.isoformat(),
                    "end": occurrence.end.isoformat(),
                    "flexibility": payload.get("flexibility", "flexible"),
                    "routine_id": str(routine_id),
                },
                "sequence": index,
            }
        )
    return out


async def _load_routine_for_promotion(db, user_id, routine_id):
    from app.repositories.routines import load_routine

    routine = await load_routine(db, user_id, routine_id)
    if routine is None:  # pragma: no cover — acabou de ser criada
        raise ValueError("rotina criada mas não encontrada")
    return routine


async def _resolve_write_list(
    db: AsyncSession, user_id: UUID, raw_items: list[dict]
) -> str:
    """Onde o Age escreve tarefa por padrão (§3.3.3).

    Só cria a lista nativa se o rascunho tiver algum item de tarefa: um
    plano que só mexe na agenda não deve ter como efeito colateral criar
    uma lista que o usuário nunca pediu.
    """
    if not any(raw.get("target") == "task" for raw in raw_items):
        return ""

    preferred = await preferencias.lista_de_escrita(db, user_id)
    if preferred:
        return preferred

    from app.adapters.tasks.local import LocalTasks

    default = await LocalTasks(db=db, user_id=user_id).ensure_default_list()
    return default.id


async def _load_tasks_by_id(
    db: AsyncSession, user_id: UUID, raw_items: list[dict]
) -> dict[str, Task]:
    """Carrega só as tarefas citadas nos rascunhos.

    Carregar a lista inteira seria mais simples e errado: quem usa o
    produto de verdade tem dezenas de tarefas, e o plano mexe em três.
    """
    wanted = {
        str(raw.get("payload", {}).get("task_id"))
        for raw in raw_items
        if raw.get("target") == "task"
        and raw.get("payload", {}).get("task_id")
    }
    for raw in raw_items:
        if raw.get("target") == "task":
            for tid in raw.get("payload", {}).get("ordered_ids") or []:
                wanted.add(str(tid))

    if not wanted:
        return {}

    from app.repositories.tasks import read_tasks

    # `include_done=True`: uma tarefa concluída entre a proposta e a
    # promoção tem de ser ENCONTRADA, para o conflito aparecer na
    # revalidação. Se ela não viesse, o item seria descartado como
    # "não existe" e o usuário procuraria o que não se perdeu.
    everything = await read_tasks(db, user_id, include_done=True)
    return {
        e.task.id: e.task
        for e in everything
        if e.task.id and e.task.id in wanted
    }


async def _eventos_referenciados(
    db: AsyncSession,
    user_id: UUID,
    raw_items: list[dict],
    ja_tem: dict[str, Event],
) -> dict[str, Event]:
    """Eventos citados por id que a janela do plano não alcançou.

    Complementa `by_id`, não o substitui: a janela continua sendo o
    caminho barato do caso comum (plano com horário próprio), e isto
    cobre só o que ela deixa de fora.

    Busca apenas o que FALTA — um plano cujos eventos já estão na
    janela não faz consulta nenhuma a mais.
    """
    faltando: list[str] = []
    for raw in raw_items:
        if raw.get("target") not in (None, "event"):
            continue
        ref = raw.get("payload", {}).get("event_id")
        if ref and str(ref) not in ja_tem and str(ref) not in faltando:
            faltando.append(str(ref))

    if not faltando:
        return {}

    from app.repositories.tasks import resolve_events

    achados: dict[str, Event] = {}
    for achado in await resolve_events(db, user_id, faltando):
        # Só evento local: `events_shadow` espelha calendário externo, e
        # MOVE/DELETE nele não é nosso para propor (§6.3).
        if not achado.found or achado.kind != "local_events":
            continue
        if achado.start is None or achado.end is None:
            continue
        # Inteiro, e não só título e horário: o MOVE regrava todas as
        # colunas. Montado aqui pela metade, o bloco flexível virava fixo
        # e, movido, perdia descrição, local e cor.
        perto = await read_events(
            db,
            user_id,
            achado.start - timedelta(minutes=1),
            achado.end + timedelta(minutes=1),
        )
        achados.update({e.id: e for e in perto if e.id == achado.ref_id})
    return achados


async def _resolver_blocos(
    db: AsyncSession, user_id: UUID, raw_items: list[dict]
) -> dict[str, tuple[str, datetime]]:
    """Resolve os blocos existentes citados nos rascunhos (§5.7.1).

    Devolve `{ref_id: (kind, fim)}`. O `kind` é o que diz em qual das
    duas tabelas de evento o vínculo vai apontar; o `fim` serve para
    recusar bloco que já terminou, mais abaixo.

    Só os NÃO encontrados ficam de fora, e o descarte é registrado onde
    acontece. Nada aqui levanta: a tarefa vale sem o vínculo.
    """
    desejados: list[str] = []
    for raw in raw_items:
        if raw.get("target") != "task":
            continue
        for ref in raw.get("payload", {}).get("event_refs") or []:
            if str(ref) not in desejados:
                desejados.append(str(ref))

    if not desejados:
        return {}

    from app.repositories.tasks import resolve_events

    agora = datetime.now(UTC)
    out: dict[str, tuple[str, datetime]] = {}
    for achado in await resolve_events(db, user_id, desejados):
        if not achado.found or achado.kind is None or achado.end is None:
            continue
        # Bloco encerrado não é tempo reservado: contaria minutos que
        # não existem mais e faria o Age dizer "3h reservadas" para três
        # horas que já passaram. Mais restrito que `PAST_GRACE` de
        # propósito, porque aqui nada está sendo agendado.
        if achado.end <= agora:
            log.info(
                "vínculo descartado: bloco %s terminou em %s",
                achado.ref_id,
                achado.end,
            )
            continue
        out[achado.ref_id] = (achado.kind, achado.end)
    return out


