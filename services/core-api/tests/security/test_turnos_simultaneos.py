"""Uma conta não ocupa o worker nem as conexões das outras.

O limite por minuto deixava passar 30 mensagens de uma vez, e o stream
não tinha limite nenhum: 40 conexões da mesma conta foram aceitas na
auditoria.
"""

from __future__ import annotations

import asyncio
import uuid

import pytest

from tests.security.test_seguranca_api import (  # noqa: F401
    _cliente,
    _conta,
    _recursos_limpos,
    pytestmark,
)


class _FilaParada:
    """Aceita o job e nunca roda: o turno fica em andamento."""

    async def enqueue_job(self, *_a, **_k) -> None:
        return None


@pytest.fixture
def fila_parada(monkeypatch):
    async def _arq():
        return _FilaParada()

    monkeypatch.setattr("app.services.conversations.mensagens.get_arq", _arq)


async def _conversa(c, auth) -> str:
    r = await c.post("/api/v1/conversations", json={}, headers=auth)
    return r.json()["id"]


async def test_o_quarto_turno_simultaneo_e_recusado(fila_parada) -> None:
    async with _cliente() as c:
        a, b = await _conta(c), await _conta(c)
        conv = await _conversa(c, a)
        url = f"/api/v1/conversations/{conv}/messages"

        rs = await asyncio.gather(
            *(c.post(url, json={"content": f"m{i}"}, headers=a) for i in range(8))
        )
        assert sorted(r.status_code for r in rs) == [202] * 3 + [429] * 5
        recusada = next(r for r in rs if r.status_code == 429)
        assert recusada.json()["detail"]["error"]["code"] == "too_many_turns"
        assert recusada.headers["Retry-After"]

        # A recusada não deixou mensagem órfã na conversa.
        lista = await c.get(url, headers=a)
        assert len(lista.json()["items"]) == 3

        # E a outra conta nem percebe.
        conv_b = await _conversa(c, b)
        r = await c.post(
            f"/api/v1/conversations/{conv_b}/messages",
            json={"content": "oi"},
            headers=b,
        )
        assert r.status_code == 202


async def test_turno_que_termina_devolve_a_vaga(fila_parada) -> None:
    from app.core.redis import get_redis, turnos_abertos_key

    async with _cliente() as c:
        a = await _conta(c)
        eu = (await c.get("/api/v1/auth/me", headers=a)).json()["id"]
        url = f"/api/v1/conversations/{await _conversa(c, a)}/messages"
        turnos = [
            (await c.post(url, json={"content": "m"}, headers=a)).json()["turn_id"]
            for _ in range(3)
        ]
        assert (
            await c.post(url, json={"content": "m"}, headers=a)
        ).status_code == 429
        # O que o worker faz em `TurnPublisher.liberar_vaga`.
        assert await get_redis().zrem(turnos_abertos_key(eu), turnos[0]) == 1
        assert (
            await c.post(url, json={"content": "m"}, headers=a)
        ).status_code == 202


async def test_reenvio_da_mesma_mensagem_nao_ocupa_outra_vaga(fila_parada) -> None:
    async with _cliente() as c:
        a = await _conta(c)
        url = f"/api/v1/conversations/{await _conversa(c, a)}/messages"
        corpo = {"content": "m", "client_turn_id": str(uuid.uuid4())}
        for _ in range(6):
            assert (await c.post(url, json=corpo, headers=a)).status_code == 202


async def test_streams_abertos_por_conta_tem_teto() -> None:
    from fastapi import HTTPException

    from app.core import turnos

    dono, outro = uuid.uuid4(), uuid.uuid4()

    async def vazio():
        yield {"data": "x"}

    abertos = [
        turnos.StreamContado(vazio(), user_id=dono, limite=3) for _ in range(3)
    ]
    with pytest.raises(HTTPException) as erro:
        turnos.StreamContado(vazio(), user_id=dono, limite=3)
    assert erro.value.status_code == 429
    turnos.StreamContado(vazio(), user_id=outro, limite=3)

    # Fechar devolve a vaga, mesmo se a conexão cair no meio.
    async def receber():
        return {"type": "http.disconnect"}

    async def cai(_mensagem):
        raise OSError("conexão caiu")

    with pytest.raises(BaseException):  # noqa: B017, PT011
        await abertos[0]({"type": "http"}, receber, cai)
    turnos.StreamContado(vazio(), user_id=dono, limite=3)


async def test_clique_duplo_ao_mesmo_tempo_vira_uma_mensagem(fila_parada) -> None:
    """Os dois passam da primeira guarda e o índice único decide.

    O perdedor respondia 500: o `rollback()` encerrava a transação da
    sessão, que é quem carrega o usuário do RLS.
    """
    async with _cliente() as c:
        a = await _conta(c)
        url = f"/api/v1/conversations/{await _conversa(c, a)}/messages"
        corpo = {"content": "m", "client_turn_id": str(uuid.uuid4())}
        rs = await asyncio.gather(
            *(c.post(url, json=corpo, headers=a) for _ in range(6))
        )
        assert {r.status_code for r in rs} == {202}
        assert len({r.json()["message_id"] for r in rs}) == 1
        assert len((await c.get(url, headers=a)).json()["items"]) == 1
