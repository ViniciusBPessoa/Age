"""O que os registros aprovados leem e gravam (ver `services/registros.py`)."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Row, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.registro import Registro


async def sessao_de_estudo(db: AsyncSession, user_id: UUID, sessao: UUID) -> Row | None:
    """`(tópico, início)`."""
    return (
        await db.execute(
            text(
                """
                SELECT t.name, s.scheduled_start
                FROM core.study_sessions s
                JOIN core.study_topics t ON t.id = s.topic_id
                WHERE s.id = :sid AND s.user_id = :uid
                """
            ),
            {"sid": str(sessao), "uid": str(user_id)},
        )
    ).first()


async def titulo_da_ocorrencia(
    db: AsyncSession, user_id: UUID, rotina: UUID, inicio: datetime
) -> str | None:
    return (
        await db.execute(
            text(
                """
                SELECT r.title FROM core.routines r
                JOIN core.routine_occurrences o ON o.routine_id = r.id
                WHERE r.id = :rid AND r.user_id = :uid
                  AND o.scheduled_start = :inicio
                """
            ),
            {"rid": str(rotina), "uid": str(user_id), "inicio": inicio},
        )
    ).scalar_one_or_none()


async def restaurar(db: AsyncSession, user_id: UUID, registro: Registro) -> None:
    """Volta ao que estava. A calibração de estimativa não é refeita."""
    a, antes = registro.args, registro.anterior or {}
    params: dict[str, Any] = {"uid": str(user_id)}
    match registro.tool:
        case "save_preference" if antes:
            sql = (
                "UPDATE core.learned_preferences SET value = CAST(:v AS json), "
                "confirmed = :c WHERE user_id = :uid AND key = :k"
            )
            params |= {
                "k": a["key"],
                "v": json.dumps(antes["value"], ensure_ascii=False),
                "c": antes["confirmed"],
            }
        case "save_preference":
            sql = (
                "DELETE FROM core.learned_preferences WHERE user_id = :uid AND key = :k"
            )
            params["k"] = a["key"]
        case "mark_study_session":
            sql = (
                "UPDATE core.study_sessions SET status = :s, actual_min = :m, "
                "difficulty_rating = :d WHERE id = :id AND user_id = :uid"
            )
            params |= {
                "id": a["session_id"],
                "s": antes["status"],
                "m": antes["actual_min"],
                "d": antes["difficulty_rating"],
            }
        case "mark_routine_occurrence":
            sql = (
                "UPDATE core.routine_occurrences SET status = :s, "
                "actual_min = :m, moved_to = CAST(:mv AS timestamptz) "
                "WHERE routine_id = :id AND scheduled_start = :ini "
                "AND user_id = :uid"
            )
            movida = antes["moved_to"]
            params |= {
                "id": a["routine_id"],
                "ini": datetime.fromisoformat(a["scheduled_start"]),
                "s": antes["status"],
                "m": antes["actual_min"],
                "mv": datetime.fromisoformat(movida) if movida else None,
            }
        case _:
            raise NotImplementedError(registro.tool)
    await db.execute(text(sql), params)


async def estado(
    db: AsyncSession, user_id: UUID, registro: Registro
) -> dict[str, Any] | None:
    """O que está gravado agora, para o desfazer."""
    a, uid = registro.args, str(user_id)
    match registro.tool:
        case "save_preference":
            sql = (
                "SELECT value, confirmed FROM core.learned_preferences "
                "WHERE user_id = :uid AND key = :k"
            )
            params: dict[str, Any] = {"uid": uid, "k": a["key"]}
        case "mark_study_session":
            sql = (
                "SELECT status, actual_min, difficulty_rating "
                "FROM core.study_sessions WHERE id = :id AND user_id = :uid"
            )
            params = {"uid": uid, "id": a["session_id"]}
        case _:
            sql = (
                "SELECT status, actual_min, moved_to "
                "FROM core.routine_occurrences WHERE routine_id = :id "
                "AND scheduled_start = :ini AND user_id = :uid"
            )
            params = {
                "uid": uid,
                "id": a["routine_id"],
                "ini": datetime.fromisoformat(a["scheduled_start"]),
            }
    linha = (await db.execute(text(sql), params)).mappings().first()
    if linha is None:
        return None
    return {
        k: v.isoformat() if isinstance(v, datetime) else v for k, v in linha.items()
    }
