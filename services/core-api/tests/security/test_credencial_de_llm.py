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
    not os.getenv("MIGRATION_DATABASE_URL"),
    reason="precisa do Postgres e do worker (make up)",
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
    from app.services import llm as rota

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


async def test_verificar_nao_manda_a_chave_pela_rede(monkeypatch) -> None:
    """Só o id sai do core-api, e o worker só acha a credencial do dono."""
    import httpx

    from app.core.config import get_settings
    from app.core.security import create_service_token
    from app.services import llm as rota

    enviados: list = []
    original = rota._worker_call

    async def espiao(path, payload=None, **kw):
        enviados.append((path, payload))
        return await original(path, payload, **kw)

    monkeypatch.setattr(rota, "_worker_call", espiao)

    async with _cliente() as c:
        a, b = await _conta(c), await _conta(c)
        cred = await c.post(
            "/api/v1/llm/credentials",
            headers=a,
            json={"provider_key": "mock", "api_key": CHAVE},
        )
        cid = cred.json()["id"]
        r = await c.post(f"/api/v1/llm/credentials/{cid}/verify", headers=a)
        assert r.json()["ok"] is True, r.text
        id_b = await _me(c, b)

    corpo = next(p for caminho, p in enviados if caminho.endswith("/verify"))
    assert corpo == {"credential_id": cid}

    url = f"{get_settings().ai_worker_internal_url}/internal/llm/verify"
    async with httpx.AsyncClient() as direto:

        async def pede(user_id, json) -> int:
            token = create_service_token("ai-worker", user_id=user_id)
            r = await direto.post(
                url, json=json, headers={"Authorization": f"Bearer {token}"}
            )
            return r.status_code

        assert await pede(id_b, {"credential_id": cid}) == 404
        assert await pede(None, {"credential_id": cid}) == 401
        # O formato antigo, com a chave no corpo, não é mais aceito.
        antigo = {"provider_key": "mock", "api_key": CHAVE}
        assert await pede(id_b, antigo) == 422
