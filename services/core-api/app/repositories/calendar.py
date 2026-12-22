"""Eventos, locais e espelhados de um calendário externo."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import Row, text
from sqlalchemy.ext.asyncio import AsyncSession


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
