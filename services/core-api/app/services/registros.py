"""Registros que passam por aprovação: montar, gravar e desfazer.

As três ferramentas que gravam direto (`save_preference`,
`mark_study_session`, `mark_routine_occurrence`) chegam aqui quando o
turno leu conteúdo de fora. O que chega veio do modelo e pode ter sido
ditado por um PDF: tudo é validado, e o texto do cartão diz o que será
gravado de verdade.
"""

from __future__ import annotations

import json
import re
from dataclasses import replace
from datetime import datetime
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.registro import Registro
from app.services.routine_store import mark_occurrence
from app.services.study_store import mark_session, save_learned_preference

_CHAVE = re.compile(r"[a-z][a-z0-9_]{0,49}")
_STATUS = {"done": "feita", "skipped": "pulada", "moved": "movida"}


def _minutos(valor: Any) -> int | None:
    if valor is None:
        return None
    minutos = int(valor)
    if not 0 < minutos <= 24 * 60:
        raise ValueError("duração fora do possível")
    return minutos


async def montar(
    db: AsyncSession, user_id: UUID, payload: dict, *, timezone: str
) -> Registro:
    """Valida o pedido e escreve o cartão. `ValueError` descarta o item."""
    tool, args = payload.get("tool"), payload.get("args") or {}
    tz = ZoneInfo(timezone)

    if tool == "save_preference":
        chave, valor = str(args.get("key", "")), args.get("value")
        if not _CHAVE.fullmatch(chave):
            raise ValueError("chave de preferência inválida")
        if not isinstance(valor, bool | int | float | str) or len(str(valor)) > 120:
            raise ValueError("valor de preferência inválido")
        return Registro(
            tool=tool,
            title=f"Guardar a preferência {chave}: {valor}",
            args={
                "key": chave,
                "value": valor,
                "confirmed": bool(args.get("confirmed", False)),
            },
        )

    if tool == "mark_study_session":
        sessao, status = UUID(str(args.get("session_id"))), args.get("status")
        if status not in ("done", "skipped"):
            raise ValueError("status de sessão inválido")
        dificuldade = args.get("difficulty")
        if dificuldade is not None and int(dificuldade) not in range(1, 6):
            raise ValueError("dificuldade fora de 1 a 5")
        linha = (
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
        if linha is None:
            raise ValueError("sessão de estudo não existe")
        minutos = _minutos(args.get("actual_min"))
        return Registro(
            tool=tool,
            title=(
                f"Marcar como {_STATUS[status]}: {linha[0]}, "
                f"{linha[1].astimezone(tz):%d/%m às %H:%M}"
                + (f" ({minutos}min)" if minutos else "")
            ),
            args={
                "session_id": str(sessao),
                "status": status,
                "actual_min": minutos,
                "difficulty": int(dificuldade) if dificuldade is not None else None,
            },
        )

    if tool == "mark_routine_occurrence":
        rotina, status = UUID(str(args.get("routine_id"))), args.get("status")
        if status not in _STATUS:
            raise ValueError("status de rotina inválido")
        inicio = _momento(args.get("scheduled_start"), tz)
        movida = _momento(args["moved_to"], tz) if args.get("moved_to") else None
        if status == "moved" and movida is None:
            raise ValueError("ocorrência movida sem o novo horário")
        titulo = (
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
        if titulo is None:
            raise ValueError("ocorrência de rotina não existe")
        minutos = _minutos(args.get("actual_min"))
        return Registro(
            tool=tool,
            title=(
                f"Marcar como {_STATUS[status]}: {titulo}, "
                f"{inicio.astimezone(tz):%d/%m às %H:%M}"
                + (f", para {movida.astimezone(tz):%d/%m às %H:%M}" if movida else "")
            ),
            args={
                "routine_id": str(rotina),
                "scheduled_start": inicio.isoformat(),
                "status": status,
                "actual_min": minutos,
                "moved_to": movida.isoformat() if movida else None,
            },
        )

    raise ValueError("registro desconhecido")


def _momento(valor: Any, tz: ZoneInfo) -> datetime:
    momento = datetime.fromisoformat(str(valor))
    return momento if momento.tzinfo else momento.replace(tzinfo=tz)


class Registros:
    """`Registrador` de verdade, na mesma transação da aprovação."""

    def __init__(self, db: AsyncSession, user_id: UUID) -> None:
        self._db = db
        self._uid = user_id

    async def aplicar(self, registro: Registro) -> Registro:
        a = registro.args
        antes = await self._estado(registro)
        match registro.tool:
            case "save_preference":
                await save_learned_preference(
                    self._db,
                    self._uid,
                    a["key"],
                    a["value"],
                    source="chat",
                    confirmed=a["confirmed"],
                )
            case "mark_study_session":
                await mark_session(
                    self._db,
                    self._uid,
                    UUID(a["session_id"]),
                    status=a["status"],
                    actual_min=a["actual_min"],
                    difficulty=a["difficulty"],
                )
            case "mark_routine_occurrence":
                achou = await mark_occurrence(
                    self._db,
                    self._uid,
                    routine_id=UUID(a["routine_id"]),
                    scheduled_start=datetime.fromisoformat(a["scheduled_start"]),
                    status=a["status"],
                    actual_min=a["actual_min"],
                    moved_to=(
                        datetime.fromisoformat(a["moved_to"]) if a["moved_to"] else None
                    ),
                )
                if not achou:
                    raise LookupError("not_found: a ocorrência não existe mais")
            case _:
                raise NotImplementedError(registro.tool)
        return replace(registro, anterior=antes or {})

    async def desfazer(self, registro: Registro) -> None:
        """Volta ao que estava. A calibração de estimativa não é refeita."""
        a, antes = registro.args, registro.anterior or {}
        params: dict[str, Any] = {"uid": str(self._uid)}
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
                    "DELETE FROM core.learned_preferences "
                    "WHERE user_id = :uid AND key = :k"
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
        await self._db.execute(text(sql), params)

    async def _estado(self, registro: Registro) -> dict[str, Any] | None:
        a, uid = registro.args, str(self._uid)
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
        linha = (await self._db.execute(text(sql), params)).mappings().first()
        if linha is None:
            return None
        return {
            k: v.isoformat() if isinstance(v, datetime) else v for k, v in linha.items()
        }
