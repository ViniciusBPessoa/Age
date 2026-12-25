"""O que a conversa diz de uma pergunta ainda sem resposta (§7.1).

Relato: pedir algo, ir para outra tela e, ao voltar, achar só a própria
pergunta. O turno seguia no servidor, e a tela não tinha como saber dele.
"""

from __future__ import annotations

import json
import uuid

from sqlalchemy import text

from tests.security.test_autorizacao import (  # noqa: F401
    Banco,
    banco,
    fila_parada,
    pytestmark,
)
from tests.security.test_seguranca_api import (  # noqa: F401
    _cliente,
    _conta,
    _recursos_limpos,
)


async def _pergunta(c, auth) -> tuple[str, str]:
    r = await c.post("/api/v1/conversations", json={}, headers=auth)
    url = f"/api/v1/conversations/{r.json()['id']}/messages"
    r = await c.post(url, json={"content": "organiza minha semana"}, headers=auth)
    assert r.status_code == 202, r.text
    return url, r.json()["turn_id"]


async def _pendente(c, auth, url: str, **params) -> str | None:
    r = await c.get(url, headers=auth, params=params)
    assert r.status_code == 200, r.text
    return r.json()["pending_turn_id"]


async def _executa(banco: Banco, uid: str, sql: str, **p) -> None:  # noqa: F811
    """Como o dono das tabelas: no produto, quem grava em `ai` é o worker."""
    async with banco._engine.begin() as conn:
        await conn.execute(
            text("SELECT set_config('app.user_id', :u, true)"), {"u": uid}
        )
        await conn.execute(text(sql), {"uid": uid, **p})


async def _turno(banco, uid: str, url: str, turno: str, status: str) -> None:  # noqa: F811
    await _executa(
        banco,
        uid,
        "INSERT INTO ai.turns (id, user_id, conversation_id, status) "
        "VALUES (:t, :uid, :c, :s) ON CONFLICT (id) DO UPDATE SET status = :s",
        t=turno,
        c=url.split("/")[4],
        s=status,
    )


async def test_aponta_o_turno_do_envio_ate_a_resposta(fila_parada, banco) -> None:  # noqa: F811
    async with _cliente() as c:
        a = await _conta(c)
        uid = (await c.get("/api/v1/auth/me", headers=a)).json()["id"]
        url, turno = await _pergunta(c, a)

        # Na fila: o worker ainda nem criou a linha dele.
        assert await _pendente(c, a, url) == turno
        await _turno(banco, uid, url, turno, "running")
        assert await _pendente(c, a, url) == turno

        # Respondida: não há mais o que acompanhar.
        await _executa(
            banco,
            uid,
            "INSERT INTO core.messages (user_id, conversation_id, role) "
            "VALUES (:uid, :c, 'assistant')",
            c=url.split("/")[4],
        )
        assert await _pendente(c, a, url) is None


async def test_turno_que_falhou_vale_enquanto_da_para_reler(fila_parada, banco) -> None:  # noqa: F811
    from app.core.redis import get_redis, turn_stream_key

    async with _cliente() as c:
        a = await _conta(c)
        uid = (await c.get("/api/v1/auth/me", headers=a)).json()["id"]
        url, turno = await _pergunta(c, a)
        await _turno(banco, uid, url, turno, "failed")

        # Sem stream não há fim para ler: religar esperaria para sempre.
        assert await _pendente(c, a, url) is None

        chave = turn_stream_key(turno)
        await get_redis().xadd(chave, {"data": json.dumps({"type": "error"})})
        await get_redis().expire(chave, 60)
        assert await _pendente(c, a, url) == turno


async def test_turno_abandonado_deixa_de_ser_esperado(fila_parada, banco) -> None:  # noqa: F811
    async with _cliente() as c:
        a = await _conta(c)
        uid = (await c.get("/api/v1/auth/me", headers=a)).json()["id"]
        url, turno = await _pergunta(c, a)
        await _turno(banco, uid, url, turno, "running")
        await _executa(
            banco,
            uid,
            "UPDATE core.messages SET created_at = now() - interval '16 minutes' "
            "WHERE client_turn_id = :t",
            t=turno,
        )
        assert await _pendente(c, a, url) is None


async def test_pagina_do_meio_e_conversa_vazia_nao_apontam_turno(fila_parada) -> None:  # noqa: F811
    async with _cliente() as c:
        a = await _conta(c)
        url, _ = await _pergunta(c, a)
        await c.post(
            url,
            json={"content": "e no sábado?", "client_turn_id": str(uuid.uuid4())},
            headers=a,
        )
        assert await _pendente(c, a, url, limit=1) is None

        r = await c.post("/api/v1/conversations", json={}, headers=a)
        vazia = f"/api/v1/conversations/{r.json()['id']}/messages"
        assert await _pendente(c, a, vazia) is None
