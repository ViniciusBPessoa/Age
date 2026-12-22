"""Eventos, locais e espelhados de um calendário externo."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import Row, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.ports.calendar import Event, Flexibility


async def definir_flexibilidade(
    db: AsyncSession, user_id: UUID, event_id: str, flexibilidade: str
) -> Row | None:
    """Grava a escolha do usuário. `None` se o evento não é dele.

    Procura primeiro no calendário nativo. No externo, a flexibilidade
    vive na sombra (§6.3).
    """
    parametros = {"eid": event_id, "uid": str(user_id), "flex": flexibilidade}
    local = (
        await db.execute(
            text(
                """
                UPDATE core.local_events
                SET flexibility = :flex,
                    flexibility_source = 'definido pelo usuário',
                    version = version + 1, updated_at = now()
                WHERE id = :eid AND user_id = :uid AND deleted_at IS NULL
                RETURNING id, local_calendar_id, title, start_at, end_at,
                          all_day, description, location, recurrence,
                          flexibility, created_by_age, version
                """
            ),
            parametros,
        )
    ).first()
    if local is not None:
        return local

    return (
        await db.execute(
            text(
                """
                UPDATE core.events_shadow
                SET flexibility = :flex,
                    flexibility_source = 'definido pelo usuário'
                WHERE external_event_id = :eid AND user_id = :uid
                RETURNING external_event_id, external_calendar_id, title,
                          start_at, end_at, all_day, NULL, location,
                          recurrence, flexibility, created_by_age, etag
                """
            ),
            parametros,
        )
    ).first()


async def preferencias_de_agenda(db: AsyncSession, user_id: UUID) -> Row | None:
    """O que monta a `SchedulingPolicy` (§6.1)."""
    return (
        await db.execute(
            text(
                """
                SELECT u.timezone, p.working_hours, p.blocked_windows,
                       p.preferred_study_times, p.session_min, p.session_max,
                       p.break_min, p.max_hours_per_day, p.buffer_min,
                       p.scoring_weights
                FROM core.users u
                LEFT JOIN core.user_preferences p ON p.user_id = u.id
                WHERE u.id = :uid
                """
            ),
            {"uid": str(user_id)},
        )
    ).first()


async def eventos_externos(
    db: AsyncSession, user_id: UUID, start: datetime, end: datetime
) -> list[Event]:
    rows = await db.execute(
        text(
            """
            SELECT s.external_event_id, s.external_calendar_id, s.title,
                   s.start_at, s.end_at, s.all_day, s.location,
                   s.recurrence, s.flexibility, s.created_by_age, s.etag,
                   sel.send_titles_to_llm
            FROM core.events_shadow s
            JOIN core.calendar_selections sel
              ON sel.connection_id = s.connection_id
             AND sel.external_calendar_id = s.external_calendar_id
            WHERE s.user_id = :uid
              AND s.deleted_at IS NULL
              AND sel.read_enabled = true
              AND s.start_at < :end AND s.end_at > :start
            ORDER BY s.start_at
            """
        ),
        {"uid": str(user_id), "start": start, "end": end},
    )

    out: list[Event] = []
    for r in rows.all():
        # Calendário marcado como "não enviar títulos" conta como
        # ocupado sem expor o que é (§9.3).
        title = r[2] if r[11] else "(ocupado)"
        out.append(
            Event(
                id=r[0],
                calendar_id=r[1],
                title=title or "(sem título)",
                start=r[3],
                end=r[4],
                all_day=r[5],
                location=r[6] if r[11] else None,
                recurrence=r[7],
                flexibility=Flexibility(r[8]),
                source="age" if r[9] else None,
                etag=r[10],
            )
        )
    return out


async def ocupacao_externa(
    db: AsyncSession, user_id: UUID, start: datetime, end: datetime
) -> Sequence[Row]:
    rows = await db.execute(
        text(
            """
            SELECT s.start_at, s.end_at
            FROM core.events_shadow s
            JOIN core.calendar_selections sel
              ON sel.connection_id = s.connection_id
             AND sel.external_calendar_id = s.external_calendar_id
            WHERE s.user_id = :uid
              AND s.deleted_at IS NULL
              AND s.all_day = false
              AND sel.read_enabled = true
              AND s.start_at < :end AND s.end_at > :start
            """
        ),
        {"uid": str(user_id), "start": start, "end": end},
    )
    return rows.all()
