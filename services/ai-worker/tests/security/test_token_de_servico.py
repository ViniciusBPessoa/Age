"""A superfície interna do worker só aceita o core-api, por um minuto."""

from __future__ import annotations

import os
import time
from uuid import uuid4

os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://x@localhost/x")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
os.environ.setdefault("MASTER_KEY", "k" * 48)
os.environ.setdefault("SERVICE_JWT_SECRET", "s" * 48)

import jwt
import pytest
from age_contracts.servico import AI_WORKER, CORE_API, claims_de_servico
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.calendar_client import CalendarClient, _service_token
from app.config import get_settings
from app.main import app, require_service_token

EU = uuid4()


def _token(chave: str | None = None, **troca) -> str:
    claims = claims_de_servico(emissor=CORE_API, destino=AI_WORKER, user_id=EU)
    return jwt.encode(
        {**claims, **troca},
        chave or get_settings().chave_core_para_worker,
        algorithm="HS256",
    )


@pytest.mark.asyncio
async def test_token_do_core_e_aceito_e_diz_de_quem_e() -> None:
    assert await require_service_token(f"Bearer {_token()}") == EU


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "token",
    [
        lambda: "",
        lambda: _token(iss="outro"),
        lambda: _token(aud="core-api"),
        lambda: _token(typ="access"),
        lambda: _token(exp=int(time.time()) + 10**7),
        lambda: _token(chave=get_settings().service_jwt_secret),
        lambda: _token(chave=get_settings().chave_worker_para_core),
        lambda: _service_token(EU),
    ],
)
async def test_token_que_nao_serve_e_recusado(token) -> None:
    with pytest.raises(HTTPException) as erro:
        await require_service_token(f"Bearer {token()}")
    assert erro.value.status_code == 401


def test_o_usuario_vai_dentro_do_token() -> None:
    headers = CalendarClient(EU)._headers()
    assert not [h for h in headers if "user" in h.lower()]
    claims = jwt.decode(
        headers["Authorization"].removeprefix("Bearer "),
        get_settings().chave_worker_para_core,
        algorithms=["HS256"],
        audience=CORE_API,
        issuer=AI_WORKER,
    )
    assert claims["sub"] == str(EU)


def test_toda_rota_interna_exige_o_token() -> None:
    """Pelo OpenAPI, para a rota nova entrar sozinha."""
    cliente = TestClient(app)
    abertas = set()
    for caminho, metodos in app.openapi()["paths"].items():
        for metodo in metodos:
            r = cliente.request(metodo, caminho.replace("{turn_id}", str(EU)), json={})
            if r.status_code != 401:
                abertas.add(caminho)
    assert abertas == {"/internal/healthz", "/internal/readyz"}
