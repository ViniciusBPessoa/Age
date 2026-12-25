"""A agenda: criar, editar, fixar, horários livres e carga (§7)."""

from __future__ import annotations

import unicodedata
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import Row
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.calendar.google import FUTURO, PASSADO
from app.adapters.calendar.local import LocalCalendar
from app.core.erros import NaoEncontrado, PedidoInvalido
from app.domain.scheduler import (
    DayLoad,
    SchedulingPolicy,
    Slot,
    find_free_slots,
    summarize_workload,
)
from app.ports.calendar import CalendarRef, Event, Flexibility
from app.repositories.calendar import (
    buscar_por_titulo,
    definir_flexibilidade,
    serie_do_evento,
)
from app.repositories.conexoes import periodo_lido
from app.repositories.tasks import resolve_events
from app.services import sessoes_do_plano
from app.services.calendar_access import (
    classify_flexibility,
    load_policy,
    read_busy,
    read_events,
)

__all__ = ["load_policy", "read_events", "resolve_events"]


def _janela_invalida(exc: ValueError) -> PedidoInvalido:
    return PedidoInvalido("invalid_window", str(exc))


def _de_fora() -> NaoEncontrado:
    return NaoEncontrado(
        "event_not_local",
        "Esse compromisso veio de um calendário externo. Mude no app de origem.",
    )


async def calendarios(db: AsyncSession, user_id: UUID) -> list[CalendarRef]:
    """Cria o nativo no primeiro acesso (§3.2.1).

    Criar aqui em vez de no registro evita que o cadastro falhe por algo
    secundário.
    """
    return await LocalCalendar(db=db, user_id=user_id).list_calendars()


async def eventos(
    db: AsyncSession,
    user_id: UUID,
    start: datetime,
    end: datetime,
    *,
    para_modelo: bool = False,
) -> list[Event]:
    try:
        return await read_events(db, user_id, start, end, para_modelo=para_modelo)
    except ValueError as exc:
        raise _janela_invalida(exc) from exc


async def periodo_externo_lido(
    db: AsyncSession, user_id: UUID, start: datetime, end: datetime
) -> bool:
    """Se tudo que há no Google, neste período, já está aqui.

    Sem isto a agenda mostraria como livre um horário que ninguém leu.
    """
    lido = await periodo_lido(db, user_id)
    if lido is None or not lido.ligadas:
        return True
    return (
        not lido.faltam
        and start >= lido.inteira_em - PASSADO
        and end <= lido.inteira_em + FUTURO
    )


async def procurar(
    db: AsyncSession, user_id: UUID, termo: str, limite: int
) -> list[Event]:
    """Eventos pelo título, sem ligar para acento, caixa ou ordem."""
    decomposto = unicodedata.normalize("NFD", termo.lower())
    palavras = "".join(
        c for c in decomposto if not unicodedata.combining(c)
    ).split()
    if not palavras:
        return []
    return await buscar_por_titulo(db, user_id, palavras, limite)


async def criar_evento(
    db: AsyncSession,
    user_id: UUID,
    *,
    title: str,
    start: datetime,
    end: datetime,
    calendar_id: str | None = None,
    description: str | None = None,
    location: str | None = None,
    all_day: bool = False,
    recurrence: str | None = None,
    flexibility: str | None = None,
    color: str | None = None,
) -> Event:
    local = LocalCalendar(db=db, user_id=user_id)

    if calendar_id is None:
        default = await local.ensure_default_calendar()
        calendar_id = default.id

    if flexibility is not None:
        flexibility = Flexibility(flexibility)
    else:
        # Classificação automática, com viés para rígido (§5.6).
        flexibility, _ = classify_flexibility(
            title, has_attendees=False, created_by_age=False
        )

    try:
        created = await local.create_event(
            Event(
                id=None,
                calendar_id=calendar_id,
                title=title,
                start=start,
                end=end,
                description=description,
                location=location,
                all_day=all_day,
                recurrence=recurrence,
                flexibility=flexibility,
                color=color,
            )
        )
    except ValueError as exc:
        raise PedidoInvalido("invalid_event", str(exc)) from exc
    return created


async def editar_evento(
    db: AsyncSession, user_id: UUID, event_id: str, mudancas: dict[str, Any]
) -> Event:
    """Edita um evento local, direto, sem passar por proposta.

    ## Por que isto NÃO fere §5.8

    "Nada entra na agenda sem aprovação" é sobre o que o **modelo**
    propõe: ele sugere, a pessoa decide. Uma edição que a própria
    pessoa fez, num evento que ela está olhando, já É a decisão —
    pedir que ela aprove o que acabou de digitar seria cerimônia sem
    conteúdo. É o mesmo princípio que já vale para `POST /events` e
    para `DELETE`, que existem desde antes e escrevem direto.

    ## Só evento local

    Evento vindo do Google vive em `events_shadow` e é espelho: editar
    ali seria escrever numa cópia que o próximo sync sobrescreve, sem
    aviso. Quem não é local recebe 404, com mensagem dizendo onde
    editar.

    ## Campos ausentes preservam o valor

    O adaptador faz `UPDATE` de todas as colunas, então esta função precisa
    carregar o evento atual e sobrepor só o que veio — sem isto, um
    PATCH de título apagaria a descrição.
    """
    local = LocalCalendar(db=db, user_id=user_id)

    # `resolve_events` acha por ID (sem janela) e diz em QUAL tabela o
    # evento vive, que e o que separa local de espelho externo.
    achado = next(iter(await resolve_events(db, user_id, [event_id])), None)
    if (
        achado is None
        or not achado.found
        or achado.start is None
        or achado.end is None
    ):
        raise NaoEncontrado(
            "event_not_found", "Esse compromisso não está na sua agenda."
        )
    if achado.kind != "local_events":
        raise _de_fora()

    atual = next(
        (
            e
            for e in await read_events(
                db,
                user_id,
                achado.start - timedelta(minutes=1),
                achado.end + timedelta(minutes=1),
            )
            if e.id == event_id
        ),
        None,
    )
    if atual is None:
        raise NaoEncontrado(
            "event_not_found", "Esse compromisso não está na sua agenda."
        )

    inicio = mudancas.get("start") or atual.start
    fim = mudancas.get("end") or atual.end
    if fim <= inicio:
        raise PedidoInvalido("invalid_event", "O fim precisa vir depois do começo.")

    try:
        atualizado = await local.update_event(
            replace(atual, **{**mudancas, "start": inicio, "end": fim})
        )
    except ValueError as exc:
        raise PedidoInvalido("invalid_event", str(exc)) from exc
    await sessoes_do_plano.seguir_evento(db, user_id, event_id)
    return atualizado


async def fixar_ou_soltar(
    db: AsyncSession, user_id: UUID, event_id: str, flexibilidade: str
) -> Row:
    row = await definir_flexibilidade(db, user_id, event_id, flexibilidade)
    if row is None:
        achado = next(iter(await resolve_events(db, user_id, [event_id])), None)
        if achado is not None and achado.found:
            raise _de_fora()
        raise NaoEncontrado("event_not_found", "Evento não encontrado.")

    return row


async def apagar_evento(
    db: AsyncSession, user_id: UUID, event_id: str, *, alcance: str = "este"
) -> None:
    """Só este, este e os seguintes, ou a série inteira (§5.5.1)."""
    achado = next(iter(await resolve_events(db, user_id, [event_id])), None)
    if achado is not None and achado.found and achado.kind != "local_events":
        raise _de_fora()
    local = LocalCalendar(db=db, user_id=user_id)
    if alcance != "este":
        serie = await serie_do_evento(db, user_id, event_id)
        if serie is not None:
            await local.delete_series(
                serie.id, serie.inicio if alcance == "seguintes" else None
            )
            return
    await local.delete_event("", event_id)


async def restaurar_evento(db: AsyncSession, user_id: UUID, event_id: str) -> None:
    """O "Desfazer" depois de apagar, com tudo que saiu junto."""
    if not await LocalCalendar(db=db, user_id=user_id).restore_deleted(event_id):
        raise NaoEncontrado("nothing_to_undo", "Não há nada para desfazer aqui.")


async def horarios_livres(
    db: AsyncSession,
    user_id: UUID,
    start: datetime,
    end: datetime,
    *,
    duration_min: int,
    deadline: datetime | None,
    count: int,
) -> list[Slot]:
    """Horários livres, calculados deterministicamente (§5.3)."""
    try:
        busy = await read_busy(db, user_id, start, end)
    except ValueError as exc:
        raise _janela_invalida(exc) from exc

    policy = await load_policy(db, user_id)
    slots = find_free_slots(
        busy=busy,
        window_start=start,
        window_end=end,
        duration=timedelta(minutes=duration_min),
        policy=policy,
        deadline=deadline,
        max_results=count,
    )
    return slots


async def carga(
    db: AsyncSession, user_id: UUID, start: datetime, end: datetime
) -> tuple[list[DayLoad], SchedulingPolicy]:
    """Carga por dia, e a política que diz o que é demais (§5.9.1)."""
    try:
        busy = await read_busy(db, user_id, start, end)
        events = await read_events(db, user_id, start, end)
    except ValueError as exc:
        raise _janela_invalida(exc) from exc

    policy = await load_policy(db, user_id)
    per_day: dict = {}
    for event in events:
        day = event.start.astimezone(policy.tz).date()
        per_day[day] = per_day.get(day, 0) + 1

    loads = summarize_workload(busy, per_day, start, end, policy)
    return loads, policy
