"""Acompanhar e cancelar um turno (§7.1)."""

from __future__ import annotations

import json
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import httpx
from age_contracts.events import TurnStatus
from redis.exceptions import RedisError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.erros import NaoEncontrado
from app.core.redis import get_redis, turn_cancel_key, turn_stream_key
from app.core.security import create_service_token
from app.core.turnos import STREAM_VENCE_EM, VAGA_VENCE_EM
from app.models import Message
from app.repositories import conversations as repo

log = logging.getLogger("core-api.turnos")

_TERMINADOS = {TurnStatus.DONE, TurnStatus.FAILED, TurnStatus.CANCELLED}


def _desconhecido() -> NaoEncontrado:
    return NaoEncontrado("turn_not_found", "Turno não encontrado.")


async def exigir_dono(db: AsyncSession, user_id: UUID, turn_id: UUID) -> None:
    """404 se o turno não existe ou é de outra pessoa.

    O stream vive no Redis, fora do RLS: sem isto, quem tivesse o id lia
    a resposta de outra conta enquanto ela era escrita, e a cancelava.
    """
    if not await repo.turno_e_do_usuario(db, user_id, turn_id):
        raise _desconhecido()


async def eventos(
    turn_id: UUID,
    desde: str | None,
    desconectou: Callable[[], Awaitable[bool]],
) -> AsyncIterator[dict[str, Any]]:
    """O que o worker publica, até o fim do turno."""
    redis = get_redis()
    key = turn_stream_key(str(turn_id))
    cursor = desde or "0-0"
    idle_ms = 15_000  # heartbeat: proxies derrubam conexão ociosa
    ate = time.monotonic() + STREAM_VENCE_EM

    while time.monotonic() < ate:
        if await desconectou():
            break

        entries = await redis.xread({key: cursor}, count=50, block=idle_ms)
        if not entries:
            yield {"event": "ping", "data": ""}
            continue

        for _stream, messages in entries:
            for msg_id, fields in messages:
                cursor = msg_id
                payload = fields.get("data")
                if payload is None:
                    continue
                event = json.loads(payload)
                yield {
                    "id": msg_id,
                    "event": event.get("type", "message"),
                    "data": payload,
                }
                if event.get("type") in {"done", "error"}:
                    return


async def sem_resposta(
    db: AsyncSession, user_id: UUID, ultima: Message | None
) -> UUID | None:
    """O turno que a tela deve acompanhar ao abrir a conversa (§7.1).

    Quem sai da conversa fecha o stream, e o turno continua. Sem isto, ao
    voltar a tela mostrava a pergunta sozinha: nem os passos, nem o texto,
    nem o erro.

    Só conta quando a última mensagem é da pessoa. Turno que terminou ainda
    vale enquanto o stream existir: reler entrega o erro que ela não viu.
    """
    if ultima is None or ultima.role != "user" or ultima.client_turn_id is None:
        return None
    turn_id = ultima.client_turn_id
    linha = await repo.estado_do_turno(db, user_id, turn_id)
    if linha is None or linha[0] not in _TERMINADOS:
        # Sem linha: ainda na fila. Passado o prazo, o worker morreu no meio
        # e ninguém vai publicar o fim.
        idade = (datetime.now(UTC) - ultima.created_at).total_seconds()
        return turn_id if idade < VAGA_VENCE_EM else None
    try:
        existe = await get_redis().exists(turn_stream_key(str(turn_id)))
    except RedisError:
        # O histórico não depende do Redis.
        return None
    return turn_id if existe else None


async def estado(db: AsyncSession, user_id: UUID, turn_id: UUID) -> dict[str, Any]:
    row = await repo.estado_do_turno(db, user_id, turn_id)
    if row is None:
        raise _desconhecido()
    return {
        "turn_id": str(turn_id),
        "status": row[0],
        "provider_key": row[1],
        "model": row[2],
        "prompt_tokens": row[3],
        "completion_tokens": row[4],
        "error_code": row[5],
        "event_count": await get_redis().xlen(turn_stream_key(str(turn_id))),
    }


async def cancelar(db: AsyncSession, user_id: UUID, turn_id: UUID) -> None:
    await exigir_dono(db, user_id, turn_id)
    settings = get_settings()
    await get_redis().setex(
        turn_cancel_key(str(turn_id)), settings.turn_stream_ttl_seconds, "1"
    )

    # Avisa o worker também, para ele não esperar a próxima iteração.
    token = create_service_token("ai-worker")
    async with httpx.AsyncClient(timeout=5.0, follow_redirects=False) as client:
        try:
            await client.post(
                f"{settings.ai_worker_internal_url}/internal/turns/{turn_id}/cancel",
                headers={"Authorization": f"Bearer {token}"},
            )
        except httpx.HTTPError:
            # A flag no Redis já basta; o worker a checa entre iterações.
            log.info("worker não respondeu ao cancelamento de %s", turn_id)
