"""Listar, descartar e confirmar propostas por período, como o worker faz."""

from __future__ import annotations

from uuid import UUID

from tests.security.test_aprovacao_de_plano import _eventos, _plano
from tests.security.test_autorizacao import _interno, pytestmark  # noqa: F401
from tests.security.test_seguranca_api import (  # noqa: F401
    _cliente,
    _conta,
    _recursos_limpos,
)

RAIZ = "/internal/calendar"
MANHA = {"start": "2027-01-12T08:00:00-03:00", "end": "2027-01-12T12:00:00-03:00"}
DIA = {"start": "2027-01-12T00:00:00-03:00", "end": "2027-01-12T23:00:00-03:00"}


async def test_a_janela_escolhe_o_que_entra_e_o_que_sai() -> None:
    async with _cliente() as c:
        auth = await _conta(c)
        eu = (await c.get("/api/v1/auth/me", headers=auth)).json()["id"]
        w = _interno(str(UUID(eu)))
        await _plano(c, auth, 9, 14, 16)

        async def pendentes(janela) -> int:
            url = f"{RAIZ}/pending-proposals"
            return (await c.get(url, params=janela, headers=w)).json()["count"]

        assert (await pendentes(DIA), await pendentes(MANHA)) == (3, 1)

        nada = {**DIA, "title_contains": "dentista"}
        for acao, chave in (("discard", "discarded"), ("apply", "applied")):
            r = await c.post(f"{RAIZ}/{acao}-proposals", json=nada, headers=w)
            assert r.json()[chave] == 0

        r = await c.post(f"{RAIZ}/discard-proposals", json=MANHA, headers=w)
        assert r.json() == {"discarded": 1, "items": ["Estudar"]}
        assert await pendentes(DIA) == 2

        r = await c.post(f"{RAIZ}/apply-proposals", json={}, headers=w)
        assert r.json()["applied"] == 2
        assert r.json()["message"] == "2 item(ns) entraram na agenda."
        assert await _eventos(c, auth) == 2
        assert await pendentes(DIA) == 0
