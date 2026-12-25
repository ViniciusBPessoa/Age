"""O que a conta tem, para contar, exportar e apagar (§9.6)."""

from __future__ import annotations

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import Row, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.resultado import linhas_afetadas


async def contagens(db: AsyncSession, user_id: UUID) -> Row:
    """Conversas, mensagens, eventos, tarefas, rotinas, assuntos, planos, focos."""
    row = (
        await db.execute(
            text(
                """
                SELECT
                  (SELECT count(*) FROM core.conversations
                     WHERE user_id = :uid AND deleted_at IS NULL),
                  (SELECT count(*) FROM core.messages m
                     JOIN core.conversations c ON c.id = m.conversation_id
                     WHERE c.user_id = :uid AND m.deleted_at IS NULL),
                  (SELECT count(*) FROM core.local_events
                     WHERE user_id = :uid AND deleted_at IS NULL),
                  (SELECT count(*) FROM core.local_tasks
                     WHERE user_id = :uid AND deleted_at IS NULL),
                  (SELECT count(*) FROM core.routines
                     WHERE user_id = :uid AND ended_at IS NULL),
                  (SELECT count(*) FROM core.study_subjects
                     WHERE user_id = :uid),
                  (SELECT count(*) FROM core.plans WHERE user_id = :uid),
                  (SELECT count(*) FROM core.focus_sessions
                     WHERE user_id = :uid)
                """
            ),
            {"uid": str(user_id)},
        )
    ).first()
    assert row is not None
    return row


async def eventos_criados_fora(db: AsyncSession, user_id: UUID) -> int:
    """Os que o Age criou em calendário externo: ficam, mesmo sem a conta."""
    return (
        await db.execute(
            text(
                """
                SELECT count(*) FROM core.calendar_mirrors WHERE user_id = :uid
                """
            ),
            {"uid": str(user_id)},
        )
    ).scalar_one()


async def conta(db: AsyncSession, user_id: UUID) -> Row | None:
    return (
        await db.execute(
            text(
                "SELECT email, name, timezone, locale, created_at "
                "FROM core.users WHERE id = :uid"
            ),
            {"uid": str(user_id)},
        )
    ).first()


async def conversas(db: AsyncSession, user_id: UUID) -> Sequence[Row]:
    rows = await db.execute(
        text(
            """
            SELECT id, title, created_at FROM core.conversations
            WHERE user_id = :uid AND deleted_at IS NULL
            ORDER BY created_at
            """
        ),
        {"uid": str(user_id)},
    )
    return rows.all()


async def mensagens(db: AsyncSession, user_id: UUID) -> Sequence[Row]:
    rows = await db.execute(
        text(
            """
            SELECT m.conversation_id, m.role, m.content_enc, m.created_at
            FROM core.messages m
            JOIN core.conversations c ON c.id = m.conversation_id
            WHERE m.user_id = :uid AND m.deleted_at IS NULL
              AND c.deleted_at IS NULL
            ORDER BY m.created_at
            """
        ),
        {"uid": str(user_id)},
    )
    return rows.all()


async def eventos(db: AsyncSession, user_id: UUID) -> Sequence[Row]:
    rows = await db.execute(
        text(
            """
            SELECT title, start_at, end_at, flexibility, created_by_age
            FROM core.local_events
            WHERE user_id = :uid AND deleted_at IS NULL
            ORDER BY start_at
            """
        ),
        {"uid": str(user_id)},
    )
    return rows.all()


async def tarefas(db: AsyncSession, user_id: UUID) -> Sequence[Row]:
    rows = await db.execute(
        text(
            """
            SELECT title, notes, due_date, due_at, status, completed_at,
                   priority, estimated_min
            FROM core.local_tasks
            WHERE user_id = :uid AND deleted_at IS NULL
            ORDER BY created_at
            """
        ),
        {"uid": str(user_id)},
    )
    return rows.all()


async def rotinas(db: AsyncSession, user_id: UUID) -> Sequence[Row]:
    rows = await db.execute(
        text(
            """
            SELECT r.title, r.rrule, r.duration_min, r.target_per_week,
                   r.started_at, r.paused_at, r.ended_at,
                   COALESCE(json_agg(
                     json_build_object(
                       'scheduled_start', o.scheduled_start,
                       'status', o.status,
                       'actual_min', o.actual_min
                     ) ORDER BY o.scheduled_start
                   ) FILTER (WHERE o.id IS NOT NULL), '[]'::json)
            FROM core.routines r
            LEFT JOIN core.routine_occurrences o ON o.routine_id = r.id
            WHERE r.user_id = :uid
            GROUP BY r.id, r.title, r.rrule, r.duration_min,
                     r.target_per_week, r.started_at, r.paused_at,
                     r.ended_at
            ORDER BY r.created_at
            """
        ),
        {"uid": str(user_id)},
    )
    return rows.all()


async def estudo(db: AsyncSession, user_id: UUID) -> Sequence[Row]:
    rows = await db.execute(
        text(
            """
            SELECT s.name, s.deadline, s.status,
                   COALESCE(json_agg(
                     json_build_object(
                       'name', t.name,
                       'estimated_min', t.estimated_min,
                       'status', t.status
                     ) ORDER BY t.order_index
                   ) FILTER (WHERE t.id IS NOT NULL), '[]'::json)
            FROM core.study_subjects s
            LEFT JOIN core.study_topics t ON t.subject_id = s.id
            WHERE s.user_id = :uid
            GROUP BY s.id, s.name, s.deadline, s.status
            ORDER BY s.created_at
            """
        ),
        {"uid": str(user_id)},
    )
    return rows.all()


async def focos(db: AsyncSession, user_id: UUID) -> Sequence[Row]:
    rows = await db.execute(
        text(
            """
            SELECT f.item_kind, COALESCE(tp.name, lt.title, le.title),
                   f.started_at, f.ended_at, f.seconds, f.completed
            FROM core.focus_sessions f
            LEFT JOIN core.study_sessions s
                   ON f.item_kind = 'sessao_estudo' AND s.id::text = f.item_id
                  AND s.user_id = f.user_id
            LEFT JOIN core.study_topics tp ON tp.id = s.topic_id
            LEFT JOIN core.local_tasks lt
                   ON f.item_kind = 'tarefa' AND lt.id::text = f.item_id
                  AND lt.user_id = f.user_id
            LEFT JOIN core.local_events le
                   ON f.item_kind = 'evento' AND le.id::text = f.item_id
                  AND le.user_id = f.user_id
            WHERE f.user_id = :uid
            ORDER BY f.started_at, f.id
            """
        ),
        {"uid": str(user_id)},
    )
    return rows.all()


async def apagar_conversas(db: AsyncSession, user_id: UUID) -> int:
    result = await db.execute(
        text(
            """
            UPDATE core.conversations
            SET deleted_at = now()
            WHERE user_id = :uid AND deleted_at IS NULL
            """
        ),
        {"uid": str(user_id)},
    )
    return linhas_afetadas(result)


async def encerrar_conta(db: AsyncSession, user_id: UUID) -> None:
    await db.execute(
        text("UPDATE core.users SET deleted_at = now() WHERE id = :uid"),
        {"uid": str(user_id)},
    )
    await db.execute(
        text("DELETE FROM core.pomodoro_tokens WHERE user_id = :uid"),
        {"uid": str(user_id)},
    )
    for tabela in ("reminder_settings", "push_devices"):
        await db.execute(
            text(f"DELETE FROM core.{tabela} WHERE user_id = :uid"),
            {"uid": str(user_id)},
        )
    # Revoga as sessões na hora: a conta está encerrada do ponto de
    # vista do usuário, mesmo que o expurgo só venha em 30 dias.
    await db.execute(
        text(
            """
            UPDATE core.sessions
            SET revoked_at = now(), revoked_reason = 'account_deleted'
            WHERE user_id = :uid AND revoked_at IS NULL
            """
        ),
        {"uid": str(user_id)},
    )
