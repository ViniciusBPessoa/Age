"""Listar, descartar e confirmar propostas por período, como o worker faz."""

from __future__ import annotations

from uuid import UUID

from app.core.db import user_session
from app.services.plan_store import build_plan_from_items
from tests.security.test_aprovacao_de_plano import _aplicar, _eventos, _plano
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

async def test_mover_para_longe_nao_perde_nada_do_evento() -> None:
    """O bloco fora da janela do plano era lido pela metade."""
    async with _cliente() as c:
        auth = await _conta(c)
        eu = (await c.get("/api/v1/auth/me", headers=auth)).json()["id"]
        uid = UUID(eu)
        ficha = {
            "description": "levar exames",
            "location": "Clínica",
            "color": "uva",
            "flexibility": "flexible",
        }
        criado = await c.post(
            "/api/v1/calendar/events",
            headers=auth,
            json={
                "title": "Dentista",
                "start": "2027-01-12T15:00:00-03:00",
                "end": "2027-01-12T16:00:00-03:00",
                **ficha,
            },
        )
        assert criado.status_code == 201, criado.text
        mover = {
            "id": "1",
            "op": "MOVE",
            "target": "event",
            "reason": "você pediu",
            "payload": {
                "event_id": criado.json()["id"],
                "new_start": "2027-01-26T15:00:00-03:00",
                "new_end": "2027-01-26T16:00:00-03:00",
            },
        }
        async with user_session(uid) as db:
            plano = await build_plan_from_items(
                db, uid, summary="x", raw_items=[mover]
            )
        r = await _aplicar(c, auth, str(plano))
        assert r.json()["applied_count"] == 1, r.text
        dia = {"start": "2027-01-26T00:00:00Z", "end": "2027-01-27T00:00:00Z"}
        lido = await c.get("/api/v1/calendar/events", headers=auth, params=dia)
        (movido,) = lido.json()["events"]
        assert {k: movido[k] for k in ficha} == ficha
