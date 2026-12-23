"""Token do Pomodoro, focos e o que ele lê do estudo (§7.4)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import Row, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.pomodoro import Sessao, TipoDeItem
from app.repositories.resultado import linhas_afetadas
from app.repositories.study import a_valer


# ---------------------------------------------------------------
# Token
# ---------------------------------------------------------------
async def gravar_token(db: AsyncSession, user_id: UUID, token_hash: str) -> bool:
    """`False` se a conta já tem um: a chave primária decide a corrida."""
    gravado = await db.execute(
        text(
            "INSERT INTO core.pomodoro_tokens (user_id, token_hash) "
            "VALUES (:uid, :hash) ON CONFLICT (user_id) DO NOTHING"
        ),
        {"uid": str(user_id), "hash": token_hash},
    )
    return linhas_afetadas(gravado) > 0


async def conexao(db: AsyncSession, user_id: UUID) -> Row | None:
    return (
        await db.execute(
            text(
                "SELECT created_at, last_used_at FROM core.pomodoro_tokens "
                "WHERE user_id = :uid"
            ),
            {"uid": str(user_id)},
        )
    ).first()


async def revogar(db: AsyncSession, user_id: UUID) -> None:
    await db.execute(
        text("DELETE FROM core.pomodoro_tokens WHERE user_id = :uid"),
        {"uid": str(user_id)},
    )


async def token_vale(db: AsyncSession, user_id: UUID, token_hash: str) -> bool:
    return (
        await db.execute(
            text(
                """
                SELECT 1 FROM core.pomodoro_tokens t
                JOIN core.users u ON u.id = t.user_id
                WHERE t.user_id = :uid AND t.token_hash = :hash
                  AND u.deleted_at IS NULL
                """
            ),
            {"uid": str(user_id), "hash": token_hash},
        )
    ).first() is not None


async def anotar_uso(db: AsyncSession, user_id: UUID) -> None:
    """No máximo uma escrita por minuto: a tela não mostra segundos."""
    await db.execute(
        text(
            """
            UPDATE core.pomodoro_tokens SET last_used_at = now()
            WHERE user_id = :uid
              AND (last_used_at IS NULL
                   OR last_used_at < now() - interval '1 minute')
            """
        ),
        {"uid": str(user_id)},
    )


# ---------------------------------------------------------------
# Leitura
# ---------------------------------------------------------------
async def titular(db: AsyncSession, user_id: UUID) -> str:
    return (
        await db.execute(
            text(
                "SELECT COALESCE(NULLIF(trim(name), ''), email::text) "
                "FROM core.users WHERE id = :uid"
            ),
            {"uid": str(user_id)},
        )
    ).scalar_one()


async def sessoes(
    db: AsyncSession,
    user_id: UUID,
    inicio: datetime,
    fim: datetime,
    ids_de_evento: Sequence[str],
) -> list[Sessao]:
    """As do período, e as de um evento do período, onde quer que estejam.

    Mover o bloco na agenda não muda `scheduled_start`, daí a segunda
    condição. Pulada e remarcada não são algo a fazer.
    """
    rows = await db.execute(
        text(
            """
            SELECT s.id::text, a.name, t.name, s.kind, s.part, s.of_parts,
                   s.status, s.scheduled_start, s.scheduled_end, s.event_ref
            FROM core.study_sessions s
            JOIN core.study_topics t ON t.id = s.topic_id
            JOIN core.study_subjects a ON a.id = t.subject_id
            WHERE s.user_id = :uid AND s.status IN ('planned', 'done')
              AND ((s.scheduled_start < :fim AND s.scheduled_end > :inicio)
                   OR s.event_ref = ANY(CAST(:eventos AS text[])))
            ORDER BY s.scheduled_start
            """
        ),
        {
            "uid": str(user_id),
            "inicio": inicio,
            "fim": fim,
            "eventos": list(ids_de_evento),
        },
    )
    return [Sessao(*r) for r in rows.all()]


async def status_da_sessao(
    db: AsyncSession, user_id: UUID, session_id: str, *, travar: bool = False
) -> str | None:
    """`travar` põe em fila duas conclusões simultâneas da mesma sessão.

    A que perdeu o bloco na agenda não está mais a fazer.
    """
    return (
        await db.execute(
            text(
                f"SELECT CASE WHEN {a_valer('s')} THEN s.status ELSE 'fora' END "
                "FROM core.study_sessions s WHERE s.id = :sid AND s.user_id = :uid"
                + (" FOR UPDATE" if travar else "")
            ),
            {"sid": session_id, "uid": str(user_id)},
        )
    ).scalar_one_or_none()


async def status_da_tarefa(
    db: AsyncSession, user_id: UUID, task_id: str, *, travar: bool = False
) -> str | None:
    return (
        await db.execute(
            text(
                "SELECT status FROM core.local_tasks "
                "WHERE id = :tid AND user_id = :uid AND deleted_at IS NULL"
                + (" FOR UPDATE" if travar else "")
            ),
            {"tid": task_id, "uid": str(user_id)},
        )
    ).scalar_one_or_none()


# ---------------------------------------------------------------
# Focos
# ---------------------------------------------------------------
async def item_do_foco(db: AsyncSession, user_id: UUID, foco_id: UUID) -> Row | None:
    return (
        await db.execute(
            text(
                "SELECT item_kind, item_id FROM core.focus_sessions "
                "WHERE user_id = :uid AND id = :id"
            ),
            {"uid": str(user_id), "id": str(foco_id)},
        )
    ).first()


async def gravar_foco(
    db: AsyncSession,
    user_id: UUID,
    foco_id: UUID,
    *,
    item_tipo: TipoDeItem | None,
    item_id: str | None,
    inicio: datetime,
    fim: datetime,
    segundos: int,
    completo: bool,
) -> None:
    """O mesmo uuid é o mesmo foco: a última versão vale."""
    await db.execute(
        text(
            """
            INSERT INTO core.focus_sessions
              (user_id, id, item_kind, item_id, started_at, ended_at,
               seconds, completed)
            VALUES (:uid, :id, :tipo, :item, :inicio, :fim, :segundos, :completo)
            ON CONFLICT (user_id, id) DO UPDATE
              SET item_kind = EXCLUDED.item_kind,
                  item_id = EXCLUDED.item_id,
                  started_at = EXCLUDED.started_at,
                  ended_at = EXCLUDED.ended_at,
                  seconds = EXCLUDED.seconds,
                  completed = EXCLUDED.completed
            """
        ),
        {
            "uid": str(user_id),
            "id": str(foco_id),
            "tipo": item_tipo.value if item_tipo else None,
            "item": item_id,
            "inicio": inicio,
            "fim": fim,
            "segundos": segundos,
            "completo": completo,
        },
    )


async def apagar_foco(db: AsyncSession, user_id: UUID, foco_id: UUID) -> None:
    await db.execute(
        text("DELETE FROM core.focus_sessions WHERE user_id = :uid AND id = :id"),
        {"uid": str(user_id), "id": str(foco_id)},
    )


async def segundos_no_item(
    db: AsyncSession, user_id: UUID, tipo: TipoDeItem, item_id: str
) -> int:
    return (
        await db.execute(
            text(
                """
                SELECT COALESCE(sum(seconds), 0)::bigint
                FROM core.focus_sessions
                WHERE user_id = :uid AND item_kind = :tipo AND item_id = :item
                """
            ),
            {"uid": str(user_id), "tipo": tipo.value, "item": item_id},
        )
    ).scalar_one()


async def segundos_no_periodo(
    db: AsyncSession, user_id: UUID, inicio: datetime, fim: datetime
) -> int:
    return (
        await db.execute(
            text(
                """
                SELECT COALESCE(sum(seconds), 0)::bigint
                FROM core.focus_sessions
                WHERE user_id = :uid
                  AND started_at >= :inicio AND started_at < :fim
                """
            ),
            {"uid": str(user_id), "inicio": inicio, "fim": fim},
        )
    ).scalar_one()
