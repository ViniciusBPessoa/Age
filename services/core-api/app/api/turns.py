"""Rotas de turno: o stream vive aqui (§7.1).

O desenho de `POST` para criar o turno e `GET` separado para o stream não
é contorno: com o orquestrador em outro processo, o turno existe como
recurso antes de o stream abrir — e aí `EventSource` nativo volta a
servir, porque ele só faz GET.
"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Query, Request
from sse_starlette.sse import EventSourceResponse

from app.core.config import get_settings
from app.core.deps import CurrentUser, DbSession
from app.core.limites import Cursor
from app.core.turnos import StreamContado
from app.services.conversations import turnos

router = APIRouter(prefix="/turns", tags=["turns"])


@router.get("/{turn_id}/stream")
async def stream_turn(
    turn_id: UUID,
    user: CurrentUser,
    db: DbSession,
    request: Request,
    last_event_id: Cursor | None = Query(default=None),
) -> EventSourceResponse:
    """Relay do Redis Stream como SSE.

    O browser nunca fala com o worker: o worker publica, este endpoint
    assina e repassa. É o que permite reiniciar o worker sem derrubar
    conexão de usuário (§2.3.1).
    """
    await turnos.exigir_dono(db, user.id, turn_id)
    return StreamContado(
        turnos.eventos(turn_id, last_event_id, request.is_disconnected),
        user_id=user.id,
        limite=get_settings().max_concurrent_streams,
        ping=None,
    )


@router.get("/{turn_id}")
async def get_turn(turn_id: UUID, user: CurrentUser, db: DbSession) -> dict:
    """Estado do turno, para reload de página não perder o contexto."""
    return await turnos.estado(db, user.id, turn_id)


@router.post("/{turn_id}/cancel", status_code=202)
async def cancel_turn(turn_id: UUID, user: CurrentUser, db: DbSession) -> dict:
    """Cancelamento explícito.

    Fechar a aba NÃO cancela (§7.1): os tokens já foram pagos quando a
    chamada saiu, então jogar o resultado fora seria desperdício.
    """
    await turnos.cancelar(db, user.id, turn_id)
    return {"turn_id": str(turn_id), "status": "cancel_requested"}
