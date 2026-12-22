"""Superfície HTTP mínima do ai-worker.

ARQUITETURA.md §7.3: este serviço NÃO é exposto no ingress. Só o mínimo,
na rede interna, protegido por JWT de serviço. Todo o resto do trabalho
chega por fila.

Roda em processo separado do consumidor (`app.worker`): o Compose sobe os
dois com comandos diferentes a partir da mesma imagem.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated
from uuid import UUID

import jwt
from age_contracts.servico import (
    AI_WORKER,
    CLAIMS_OBRIGATORIAS,
    CORE_API,
    TOLERANCIA_SEGUNDOS,
    TokenDeServicoInvalido,
    conferir_claims,
)
from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, status
from pydantic import BaseModel, ConfigDict
from redis.asyncio import Redis
from sqlalchemy import text

# Importar registra os adaptadores no registry (§3.1).
from app import tracing
from app.adapters.llm import deepseek, mock, openai  # noqa: F401
from app.adapters.llm.registry import available_providers, build_llm
from app.config import get_settings
from app.crypto import DecryptionError, SecretBox, llm_context
from app.db import get_engine, user_session
from app.domain.erros_llm import NAO_CONFIRMADA, mensagem_amigavel
from app.ports.llm import AuthenticationError, LLMError
from app.publishers import turn_cancel_key

# Formato e filtro juntos: separados, o formato entrou sem o filtro
# chegar aos handlers e todo log do `arq` morreu com `ValueError`.
tracing.configure_logging(logging.INFO)
log = logging.getLogger("ai-worker.api")

@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    # De novo aqui: o uvicorn aplica o LOGGING_CONFIG dele DEPOIS de
    # importar a app, desconfigurando `uvicorn.access`. O `lifespan`
    # roda depois disso, então é o último a falar.
    tracing.configure_logging(logging.INFO)
    yield


app = FastAPI(
    title="Age — ai-worker (interno)", version="0.1.0", lifespan=lifespan
)
app.add_middleware(tracing.TraceMiddleware)


async def require_service_token(
    authorization: str = Header(default=""),
) -> UUID | None:
    """Autenticação entre serviços (§2.3.1). Devolve o usuário, se houver.

    JWT de 60 s emitido pelo core-api, com a chave desta direção. Não é
    o segredo em claro: um JWT expira, o segredo não. `iss` e `aud` são
    conferidos para que um token feito para outra coisa não sirva aqui.
    """
    try:
        return conferir_claims(
            jwt.decode(
                authorization.removeprefix("Bearer ").strip(),
                get_settings().chave_core_para_worker,
                algorithms=["HS256"],
                issuer=CORE_API,
                audience=AI_WORKER,
                leeway=TOLERANCIA_SEGUNDOS,
                options={"require": list(CLAIMS_OBRIGATORIAS)},
            )
        )
    except (jwt.InvalidTokenError, TokenDeServicoInvalido) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={
                "error": {
                    "code": "unauthorized",
                    "message": "Token de serviço inválido.",
                }
            },
        ) from exc


internal = APIRouter(
    prefix="/internal", dependencies=[Depends(require_service_token)]
)


@internal.post("/turns/{turn_id}/cancel", status_code=status.HTTP_202_ACCEPTED)
async def cancel_turn(turn_id: str) -> dict[str, str]:
    """Marca o turno para abortar na próxima iteração do laço.

    Não mata o job: deixa o laço sair limpo, publicando o evento de
    cancelamento para o usuário ver.
    """
    settings = get_settings()
    redis = Redis.from_url(str(settings.redis_url), decode_responses=True)
    try:
        await redis.setex(turn_cancel_key(turn_id), settings.turn_timeout_seconds, "1")
    finally:
        await redis.aclose()
    return {"turn_id": turn_id, "status": "cancel_requested"}


class VerifyRequest(BaseModel):
    """Qual credencial verificar. A chave nunca vem no pedido.

    O core-api já mandou a chave decifrada por aqui, em HTTP dentro da
    rede do Compose. `extra="forbid"` é para esse campo não voltar.
    """

    model_config = ConfigDict(extra="forbid")

    credential_id: UUID


class VerifyResponse(BaseModel):
    ok: bool
    error_code: str | None = None
    message: str | None = None
    capabilities: dict | None = None


@internal.post("/llm/verify")
async def verify_credential(
    body: VerifyRequest,
    user_id: Annotated[UUID | None, Depends(require_service_token)],
) -> VerifyResponse:
    """Valida a credencial gastando o mínimo de tokens possível.

    O usuário vem do token, e a leitura passa pela RLS dele: o id de uma
    credencial de outra pessoa não é encontrado.
    """
    if user_id is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"error": {"code": "unauthorized", "message": "Token sem usuário."}},
        )
    async with user_session(user_id) as db:
        linha = (
            await db.execute(
                text(
                    "SELECT provider_key, encrypted_api_key, default_model "
                    "FROM core.llm_credentials WHERE id = :cid AND user_id = :uid"
                ),
                {"cid": str(body.credential_id), "uid": str(user_id)},
            )
        ).first()
    if linha is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "error": {
                    "code": "credential_not_found",
                    "message": "Credencial não encontrada.",
                }
            },
        )

    provider_key, blob, model = linha
    try:
        api_key = SecretBox(get_settings().master_key).decrypt(
            bytes(blob), llm_context(user_id)
        )
    except DecryptionError:
        return VerifyResponse(
            ok=False,
            error_code="credential_unreadable",
            message="Não consegui ler a chave salva. Cole a chave de novo.",
        )

    try:
        provider = build_llm(provider_key, api_key=api_key, model=model)
    except LLMError as exc:
        return VerifyResponse(
            ok=False, error_code=exc.code, message=mensagem_amigavel(exc)
        )

    try:
        ok = await provider.health_check()
        caps = provider.capabilities
        return VerifyResponse(
            ok=ok,
            message=None if ok else NAO_CONFIRMADA,
            capabilities={
                "supports_tools": caps.supports_tools,
                "context_window": caps.context_window,
                "cost_per_1m_input": caps.cost_per_1m_input,
                "cost_per_1m_output": caps.cost_per_1m_output,
            },
        )
    except AuthenticationError as exc:
        return VerifyResponse(
            ok=False,
            error_code=exc.code,
            message="A chave foi rejeitada pelo provedor.",
        )
    except LLMError as exc:
        return VerifyResponse(
            ok=False, error_code=exc.code, message=mensagem_amigavel(exc)
        )
    finally:
        await provider.aclose()


@internal.get("/llm/providers")
async def list_providers() -> list[dict]:
    """Catálogo do registry, para o onboarding e o seletor (§8.1)."""
    return available_providers()


@internal.get("/llm/instance-key")
async def instance_key_status() -> dict:
    """Se o operador configurou uma chave de instância (§3451).

    Perguntado pelo core-api, e não lido de uma variável de ambiente
    dele: a chave vive só aqui, porque só o worker fala com provedor de
    LLM (§3.4). Duplicar a variável nos dois serviços criaria dois
    lugares para desalinhar — o core-api diria "tem chave" e o turno
    falharia com `no_credential`.

    **Nunca devolve a chave**, nem os últimos dígitos: o front não tem o
    que fazer com eles, e credencial do operador não é informação de
    usuário. Só se existe, de qual provedor e qual modelo — que é o que
    a tela precisa para dizer "usando o modelo X, por conta da casa".
    """
    settings = get_settings()
    if not settings.has_instance_key:
        return {"available": False}
    return {
        "available": True,
        "provider_key": settings.instance_llm_provider,
        "model": settings.instance_llm_model.strip() or None,
    }


app.include_router(internal)


@app.get("/internal/healthz")
async def healthz() -> dict[str, str]:
    return {"status": "ok", "service": "ai-worker"}


@app.get("/internal/readyz")
async def readyz() -> dict[str, object]:
    """Checa o que o worker precisa para trabalhar.

    No M1 isto passa a checar também os provedores de LLM configurados.
    """
    checks: dict[str, str] = {}

    try:
        async with get_engine().connect() as conn:
            await conn.execute(text("SELECT 1"))
        checks["postgres"] = "ok"
    except Exception as exc:  # noqa: BLE001
        checks["postgres"] = f"error: {type(exc).__name__}"

    redis = Redis.from_url(str(get_settings().redis_url), decode_responses=True)
    try:
        await redis.ping()
        checks["redis"] = "ok"
    except Exception as exc:  # noqa: BLE001
        checks["redis"] = f"error: {type(exc).__name__}"
    finally:
        await redis.aclose()

    return {"ready": all(v == "ok" for v in checks.values()), "checks": checks}
