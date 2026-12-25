"""Eventos, locais e espelhados de um calendário externo."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import Row, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.ports.calendar import Event, Externo, Flexibility


async def definir_flexibilidade(
    db: AsyncSession, user_id: UUID, event_id: str, flexibilidade: str
) -> Row | None:
    """Grava a escolha do usuário. `None` se o evento não é dele, ou é de fora.

    O de fora é sempre fixo: o Age não mexe nele (§3.2.5).
    """
    return (
        await db.execute(
            text(
                """
                UPDATE core.local_events
                SET flexibility = :flex,
                    flexibility_source = 'definido pelo usuário',
                    version = version + 1, updated_at = now()
                WHERE id::text = :eid AND user_id = :uid AND deleted_at IS NULL
                RETURNING id, local_calendar_id, title, start_at, end_at,
                          all_day, description, location, recurrence,
                          flexibility, created_by_age, version
                """
            ),
            {"eid": event_id, "uid": str(user_id), "flex": flexibilidade},
        )
    ).first()


@dataclass(frozen=True)
class SerieDoEvento:
    id: str
    inicio: datetime


async def serie_do_evento(
    db: AsyncSession, user_id: UUID, event_id: str
) -> SerieDoEvento | None:
    """A série de um compromisso, e quando este começa."""
    row = (
        await db.execute(
            text(
                """
                SELECT recurrence_parent_id::text AS serie, start_at
                FROM core.local_events
                WHERE id::text = :eid AND user_id = :uid
                  AND deleted_at IS NULL
                """
            ),
            {"eid": event_id, "uid": str(user_id)},
        )
    ).first()
    if row is None or row.serie is None:
        return None
    return SerieDoEvento(id=row.serie, inicio=row.start_at)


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


# O que aparece no lugar do título que a pessoa não liberou.
SEM_TITULO = "Compromisso do Google Agenda"


async def eventos_externos(
    db: AsyncSession,
    user_id: UUID,
    start: datetime,
    end: datetime,
    *,
    para_modelo: bool = False,
) -> list[Event]:
    """Os de fora. `para_modelo` esconde o que a pessoa não liberou (§9.3).

    Esconder vale para o assistente, não para ela: na própria tela, o
    compromisso tem o nome que tem.
    """
    rows = await db.execute(
        text(
            """
            SELECT s.id::text AS id, s.external_calendar_id, s.title,
                   s.start_at, s.end_at, s.all_day, s.location, s.etag,
                   s.busy, s.link, sel.name AS agenda, c.provider_key,
                   s.by_someone_else OR sel.shared AS de_outra_pessoa,
                   sel.send_titles_to_llm AS liberado
            FROM core.events_shadow s
            JOIN core.calendar_selections sel
              ON sel.connection_id = s.connection_id
             AND sel.external_calendar_id = s.external_calendar_id
            JOIN core.calendar_connections c ON c.id = s.connection_id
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
        escondido = para_modelo and not r.liberado
        out.append(
            Event(
                id=r.id,
                calendar_id=r.external_calendar_id,
                title=SEM_TITULO if escondido else r.title or "(sem título)",
                start=r.start_at,
                end=r.end_at,
                all_day=r.all_day,
                location=None if escondido else r.location,
                # O Age não mexe em compromisso de fora, em caso nenhum.
                flexibility=Flexibility.FIXED,
                etag=r.etag,
                externo=Externo(
                    provedor=r.provider_key,
                    agenda=r.agenda or "",
                    ocupa=r.busy,
                    # Sem o título, não há texto de ninguém para desconfiar.
                    de_outra_pessoa=r.de_outra_pessoa and not escondido,
                    link=r.link,
                ),
            )
        )
    return out


async def buscar_por_titulo(
    db: AsyncSession, user_id: UUID, palavras: Sequence[str], limite: int
) -> list[Event]:
    """Eventos cujo título tem todas as palavras, do mais perto de agora.

    Primeiro o que ainda vem, depois o que já passou. As palavras chegam
    minúsculas e sem acento, e o título é comparado do mesmo jeito:
    "calculo" acha "Cálculo". `strpos` e não `LIKE`, para `%` e `_`
    digitados valerem por si.
    """
    rows = await db.execute(
        text(
            """
            WITH meus AS (
                SELECT id::text AS id, local_calendar_id::text AS cal, title,
                       start_at, end_at, all_day, flexibility, created_by_age,
                       color, NULL AS agenda, true AS ocupa, NULL AS link
                FROM core.local_events
                WHERE user_id = :uid AND deleted_at IS NULL
                UNION ALL
                SELECT s.id::text, s.external_calendar_id, s.title,
                       s.start_at, s.end_at, s.all_day, 'fixed',
                       false, NULL, COALESCE(sel.name, ''), s.busy, s.link
                FROM core.events_shadow s
                JOIN core.calendar_selections sel
                  ON sel.connection_id = s.connection_id
                 AND sel.external_calendar_id = s.external_calendar_id
                WHERE s.user_id = :uid AND s.deleted_at IS NULL
                  AND sel.read_enabled
            )
            SELECT * FROM meus
            WHERE (
                SELECT bool_and(strpos(
                    translate(lower(title), 'áàâãäéèêëíìîïóòôõöúùûüç',
                                            'aaaaaeeeeiiiiooooouuuuc'), p) > 0)
                FROM unnest(CAST(:palavras AS text[])) AS p
            )
            ORDER BY end_at < now(), abs(extract(epoch FROM start_at - now()))
            LIMIT :limite
            """
        ),
        {"uid": str(user_id), "palavras": list(palavras), "limite": limite},
    )
    return [
        Event(
            id=r.id,
            calendar_id=r.cal,
            title=r.title,
            start=r.start_at,
            end=r.end_at,
            all_day=r.all_day,
            flexibility=Flexibility(r.flexibility),
            source="age" if r.created_by_age else None,
            color=r.color,
            externo=Externo("google", r.agenda, ocupa=r.ocupa, link=r.link)
            if r.agenda is not None
            else None,
        )
        for r in rows.all()
    ]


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
              AND s.busy
              AND sel.read_enabled = true
              AND s.start_at < :end AND s.end_at > :start
            """
        ),
        {"uid": str(user_id), "start": start, "end": end},
    )
    return rows.all()
