"""Quem está do outro lado de uma rota interna: o worker, em nome de alguém."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import Depends, Header, HTTPException, status

from app.core.security import TokenError, usuario_do_worker


async def require_worker_token(authorization: str = Header(default="")) -> UUID:
    """O usuário do turno, tirado do token assinado pelo worker.

    Quem garante que o worker só pede o usuário certo é o payload da
    fila, que o core-api produziu depois de validar o JWT do usuário
    (§4.1.1). Nenhum cabeçalho participa: o que não está assinado não
    decide de quem é a agenda.
    """
    try:
        return usuario_do_worker(authorization.removeprefix("Bearer ").strip())
    except TokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"error": {"code": "unauthorized", "message": "Token inválido."}},
        ) from exc


WorkerUser = Annotated[UUID, Depends(require_worker_token)]
