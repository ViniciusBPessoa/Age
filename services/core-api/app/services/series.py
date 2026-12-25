"""Compromissos que se repetem: a proposta e a remoção (§5.5.1)."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import replace
from datetime import timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from age_contracts.logs import descreve
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.plan_diff import Conflict, ConflictKind, DiffItem, Op
from app.domain.series import abrir_serie, choques, resumo
from app.ports.calendar import BusyInterval, Event, Flexibility
from app.services.calendar_access import read_events_longo

log = logging.getLogger("core-api.series")


async def conferir(
    db: AsyncSession, user_id: UUID, items: Sequence[DiffItem], fuso: ZoneInfo
) -> tuple[list[DiffItem], dict[UUID, Conflict | None]]:
    """Abre as séries da proposta e procura choque em todas as datas.

    Devolve os itens com o resumo que o cartão mostra, e o choque de cada
    um. Série que não abre sai da proposta: aprovar daria erro.
    """
    prontos: list[DiffItem] = []
    abertas: dict[UUID, tuple[Event, list[BusyInterval]]] = {}
    for item in items:
        evento = item.event_after
        if item.op != Op.CREATE or evento is None or not evento.recurrence:
            prontos.append(item)
            continue
        try:
            vezes = abrir_serie(
                evento.recurrence,
                evento.start.astimezone(fuso),
                evento.end.astimezone(fuso),
            )
        except ValueError as exc:
            log.warning("série descartada: %s", descreve(exc))
            continue
        # O cartão mostra a primeira data que existe: a do modelo pode cair
        # num dia da semana que a regra não tem.
        evento = replace(
            evento, start=vezes[0].start, end=vezes[0].end, serie=resumo(vezes)
        )
        prontos.append(replace(item, after=evento))
        abertas[item.id] = (evento, vezes)

    if not abertas:
        return prontos, {}

    datas = [v for _, vezes in abertas.values() for v in vezes]
    agenda = await read_events_longo(
        db,
        user_id,
        min(v.start for v in datas) - timedelta(days=1),
        max(v.end for v in datas) + timedelta(days=1),
        para_modelo=True,
    )
    achados: dict[UUID, Conflict | None] = {}
    # Uma aula lida errado da foto costuma bater com outra da mesma foto.
    anteriores: list[Event] = []
    for item_id, (evento, vezes) in abertas.items():
        choque = choques(vezes, [*agenda, *anteriores])
        achados[item_id] = (
            Conflict(
                kind=ConflictKind.TOUCHES_FIXED_EVENT
                if choque[1]
                else ConflictKind.OVERLAP,
                message=choque[0],
                severity="blocking" if choque[1] else "warning",
            )
            if choque
            else None
        )
        anteriores.extend(
            replace(
                evento,
                start=v.start,
                end=v.end,
                flexibility=Flexibility.SEMI_FLEXIBLE,
            )
            for v in vezes
        )
    return prontos, achados
