"""Credencial de LLM: sem endereço livre e só de provedor do catálogo.

Contra o worker de verdade (`ai-worker-api`), como a rota roda.
"""

from __future__ import annotations

import os

import pytest
from sqlalchemy import text

from tests.security.test_seguranca_api import (  # noqa: F401  (fixture)
    _cliente,
    _conta,
    _recursos_limpos,
)

pytestmark = pytest.mark.skipif(
    not os.getenv("DATABASE_URL"), reason="precisa do Postgres e do worker (make up)"
)
CHAVE = "sk-teste-0001"


async def _me(cliente, auth) -> str:
    return (await cliente.get("/api/v1/auth/me", headers=auth)).json()["id"]


async def test_base_url_do_usuario_nao_e_salvo() -> None:
    from app.core.db import user_session

    async with _cliente() as c:
        auth = await _conta(c)
        r = await c.post(
            "/api/v1/llm/credentials",
            headers=auth,
            json={
                "provider_key": "openai",
                "api_key": CHAVE,
                "base_url": "http://core-api:9999/v1",
            },
        )
        assert r.status_code == 201, r.text
        assert "base_url" not in r.json()
        uid = await _me(c, auth)
    async with user_session(uid) as db:
        salvo = await db.execute(text("SELECT base_url FROM core.llm_credentials"))
        assert [linha[0] for linha in salvo] == [None]


@pytest.mark.parametrize("provedor", ["provedor-inventado", "../x", "OPENAI"])
async def test_provedor_fora_do_catalogo_e_recusado(provedor) -> None:
    async with _cliente() as c:
        auth = await _conta(c)
        r = await c.post(
            "/api/v1/llm/credentials",
            headers=auth,
            json={"provider_key": provedor, "api_key": CHAVE},
        )
        assert r.status_code == 422
        assert (await c.get("/api/v1/llm/credentials", headers=auth)).json() == []


async def test_chave_mock_antiga_nao_vale_em_producao(monkeypatch) -> None:
    """Salva no dev, some da conta quando o ambiente é produção."""
    from app.api import llm as rota

    async with _cliente() as c:
        auth = await _conta(c)
        r = await c.post(
            "/api/v1/llm/credentials",
            headers=auth,
            json={"provider_key": "mock", "api_key": CHAVE},
        )
        assert r.status_code == 201, r.text
        origem = await c.get("/api/v1/llm/key-source", headers=auth)
        assert origem.json()["source"] == "user"

        monkeypatch.setattr(rota, "_provedores_proibidos", lambda: ["mock"])
        lista = (await c.get("/api/v1/llm/credentials", headers=auth)).json()
        assert [x["is_active"] for x in lista] == [False]
        origem = await c.get("/api/v1/llm/key-source", headers=auth)
        assert origem.json()["source"] != "user"
