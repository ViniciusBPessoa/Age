"""Refresh roubado: usar um token já trocado encerra a cadeia inteira (§4.1.2)."""

from __future__ import annotations

import os
from uuid import uuid4

import httpx
import pytest

from app.main import app
from app.services import auth as servico

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.skipif(
        not os.getenv("MIGRATION_DATABASE_URL"),
        reason="precisa do Postgres e do Redis (make up)",
    ),
]


@pytest.fixture(autouse=True)
async def _conexoes_deste_teste():
    """O pool é global e cada teste roda no seu laço de eventos."""
    from app.core.db import dispose_engine
    from app.core.redis import close_redis

    await dispose_engine()
    await close_redis()
    yield
    await dispose_engine()
    await close_redis()


def _cliente() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://core.teste"
    )


async def _trocar(c: httpx.AsyncClient, token: str) -> httpx.Response:
    c.cookies.clear()
    return await c.post(
        "/api/v1/auth/refresh", headers={"Cookie": f"age_refresh={token}"}
    )


async def test_reuso_derruba_as_sessoes_da_familia(monkeypatch) -> None:
    async with _cliente() as c:
        r = await c.post(
            "/api/v1/auth/register",
            json={
                "email": f"{uuid4().hex}@example.com",
                "password": "senha-de-teste-123",
                "name": "Teste",
                "timezone": "America/Sao_Paulo",
            },
        )
        assert r.status_code in (200, 201), r.text
        roubado = r.cookies["age_refresh"]

        r = await _trocar(c, roubado)
        assert r.status_code == 200, r.text
        vigente = r.cookies["age_refresh"]

        # Fora da janela de tolerância das requisições paralelas.
        monkeypatch.setattr(servico, "_GRACE_SECONDS", -1)
        r = await _trocar(c, roubado)
        assert r.status_code == 401
        assert r.json()["detail"]["error"]["code"] == "refresh_reused"

        # Quem tem a cópia não pode continuar com o token da cadeia.
        assert (await _trocar(c, vigente)).status_code == 401
