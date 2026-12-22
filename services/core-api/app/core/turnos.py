"""Quantos turnos e quantos streams uma conta tem abertos ao mesmo tempo.

O limite por minuto (`core/rate_limit.py`) não cobre isto: trinta
mensagens de uma vez cabem nele e ocupam o worker inteiro por minutos,
com todas as outras contas na fila.
"""

from __future__ import annotations

import time
from collections import defaultdict
from uuid import UUID, uuid4

from fastapi import HTTPException
from sse_starlette.sse import EventSourceResponse

from app.core.redis import get_redis, turnos_abertos_key

# A vaga vence sozinha se o worker morrer sem devolvê-la. Folga sobre o
# tempo máximo de um turno (5 min) mais a espera na fila.
VAGA_VENCE_EM = 15 * 60
# Nenhum turno dura isto; o cliente reconecta pelo `last_event_id`.
STREAM_VENCE_EM = 15 * 60

# Num script só: entre contar e registrar, dois envios paralelos leriam
# a mesma contagem e os dois passariam.
_OCUPAR = """
redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', ARGV[1])
if redis.call('ZCARD', KEYS[1]) >= tonumber(ARGV[2]) then return 0 end
redis.call('ZADD', KEYS[1], ARGV[3], ARGV[4])
redis.call('EXPIRE', KEYS[1], ARGV[5])
return 1
"""


def _demais(codigo: str, mensagem: str) -> HTTPException:
    return HTTPException(
        status_code=429,
        detail={"error": {"code": codigo, "message": mensagem}},
        headers={"Retry-After": "5"},
    )


async def ocupar_vaga(user_id: UUID, turn_id: UUID, limite: int) -> None:
    """Reserva a vaga do turno, ou levanta 429."""
    agora = time.time()
    coube = await get_redis().eval(
        _OCUPAR,
        1,
        turnos_abertos_key(str(user_id)),
        agora - VAGA_VENCE_EM,
        limite,
        agora,
        str(turn_id),
        VAGA_VENCE_EM,
    )
    if not coube:
        raise _demais(
            "too_many_turns",
            "O Age ainda está respondendo suas outras mensagens. "
            "Espere uma terminar antes de enviar a próxima.",
        )


async def devolver_vaga(user_id: UUID, turn_id: UUID) -> None:
    """Para quando o turno nem chegou à fila. No fim normal, é o worker."""
    await get_redis().zrem(turnos_abertos_key(str(user_id)), str(turn_id))


# Por processo, e não no Redis: a conexão vive neste processo, então a
# conta não tem como sobrar de um processo que caiu.
_streams: dict[UUID, dict[UUID, float]] = defaultdict(dict)


class StreamContado(EventSourceResponse):
    """SSE que ocupa uma vaga da conta enquanto está aberto."""

    def __init__(self, content, *, user_id: UUID, limite: int, **kw) -> None:
        abertos = _streams[user_id]
        agora = time.monotonic()
        for chave, desde in list(abertos.items()):
            if agora - desde > STREAM_VENCE_EM + 60:
                del abertos[chave]
        if len(abertos) >= limite:
            raise _demais(
                "too_many_streams",
                "Há conexões demais abertas nesta conta. Feche algumas abas.",
            )
        super().__init__(content, **kw)
        self._user_id, self._chave = user_id, uuid4()
        abertos[self._chave] = agora

    async def __call__(self, scope, receive, send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            abertos = _streams.get(self._user_id)
            if abertos is not None:
                abertos.pop(self._chave, None)
                if not abertos:
                    _streams.pop(self._user_id, None)
