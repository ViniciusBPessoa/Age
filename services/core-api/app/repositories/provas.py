"""Provas. A data vem sempre do compromisso ligado (§5.11)."""

from __future__ import annotations

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import Row, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.resultado import linhas_afetadas

_PROVA = """
    SELECT x.id, x.event_id::text AS evento, x.subject, x.weight, e.title,
           e.start_at, e.end_at, e.all_day, e.location
    FROM core.exams x
    JOIN core.local_events e ON e.id = x.event_id AND e.user_id = x.user_id
    WHERE x.user_id = :uid AND e.deleted_at IS NULL
"""


async def listar(db: AsyncSession, user_id: UUID) -> Sequence[Row]:
    rows = await db.execute(
        text(f"{_PROVA} ORDER BY e.start_at"), {"uid": str(user_id)}
    )
    return rows.all()


async def uma(db: AsyncSession, user_id: UUID, prova: UUID) -> Row | None:
    rows = await db.execute(
        text(f"{_PROVA} AND x.id = :id"), {"uid": str(user_id), "id": str(prova)}
    )
    return rows.first()


async def criar(
    db: AsyncSession, user_id: UUID, evento: str, assunto: str, peso: float | None
) -> UUID:
    """O evento acabou de ser criado nesta conta; o SELECT confere o dono.

    Chave estrangeira ignora RLS: sem ele, o id de outra pessoa passaria.
    """
    criado = await db.scalar(
        text(
            """
            INSERT INTO core.exams (user_id, event_id, subject, weight)
            SELECT :uid, e.id, :assunto, CAST(:peso AS numeric)
            FROM core.local_events e
            WHERE e.id = CAST(:evento AS uuid) AND e.user_id = :uid
            RETURNING id
            """
        ),
        {"uid": str(user_id), "evento": evento, "assunto": assunto, "peso": peso},
    )
    if criado is None:
        raise LookupError("o compromisso da prova não existe nesta conta")
    return criado


async def editar(
    db: AsyncSession, user_id: UUID, prova: UUID, assunto: str, peso: float | None
) -> bool:
    mudou = await db.execute(
        text(
            """
            UPDATE core.exams
            SET subject = :assunto, weight = CAST(:peso AS numeric)
            WHERE id = :id AND user_id = :uid
            """
        ),
        {"uid": str(user_id), "id": str(prova), "assunto": assunto, "peso": peso},
    )
    return linhas_afetadas(mudou) > 0


async def estudo_por_materia(db: AsyncSession, user_id: UUID) -> Sequence[Row]:
    """Nome, minutos previstos e minutos feitos de cada assunto."""
    rows = await db.execute(
        text(
            """
            SELECT s.name, COALESCE(s.total_estimated_min, 0) AS estimado,
                   COALESCE((
                     SELECT sum(ss.actual_min) FROM core.study_sessions ss
                     JOIN core.study_topics t ON t.id = ss.topic_id
                     WHERE t.subject_id = s.id AND ss.status = 'done'
                   ), 0) AS feito
            FROM core.study_subjects s
            WHERE s.user_id = :uid
            """
        ),
        {"uid": str(user_id)},
    )
    return rows.all()
