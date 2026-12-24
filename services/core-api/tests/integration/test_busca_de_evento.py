"""Busca de evento pelo título, contra o Postgres de verdade."""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta

import pytest

from tests.integration.test_cor_do_evento import (  # noqa: F401
    _cliente,
    _conta,
    _recursos_limpos,
)

pytestmark = pytest.mark.skipif(
    not os.getenv("MIGRATION_DATABASE_URL"),
    reason="precisa do Postgres e do Redis (make up)",
)


async def _marca(c, auth, titulo: str, dias: int) -> None:
    inicio = datetime.now(UTC) + timedelta(days=dias)
    r = await c.post(
        "/api/v1/calendar/events",
        json={
            "title": titulo,
            "start": inicio.isoformat(),
            "end": (inicio + timedelta(hours=1)).isoformat(),
        },
        headers=auth,
    )
    assert r.status_code == 201, r.text


async def _busca(c, auth, q: str, **extra) -> list[str]:
    r = await c.get(
        "/api/v1/calendar/events/search", params={"q": q, **extra}, headers=auth
    )
    assert r.status_code == 200, r.text
    return [e["title"] for e in r.json()["events"]]


async def test_acha_em_qualquer_data_e_o_proximo_vem_primeiro() -> None:
    async with _cliente() as c:
        auth = await _conta(c)
        await _marca(c, auth, "Cálculo II: revisão antiga", -200)
        await _marca(c, auth, "Prova de Cálculo II", 200)
        await _marca(c, auth, "Cálculo II: sessão", 3)
        await _marca(c, auth, "Dentista", 1)

        assert await _busca(c, auth, "calculo ii") == [
            "Cálculo II: sessão",
            "Prova de Cálculo II",
            "Cálculo II: revisão antiga",
        ]
        # A ordem das palavras não importa, e o limite vale.
        assert await _busca(c, auth, "II PROVA") == ["Prova de Cálculo II"]
        assert len(await _busca(c, auth, "calculo", limit=1)) == 1


async def test_curinga_do_sql_e_texto_e_nao_curinga() -> None:
    async with _cliente() as c:
        auth = await _conta(c)
        await _marca(c, auth, "Entregar 100% do trabalho", 2)
        await _marca(c, auth, "Academia", 2)

        assert await _busca(c, auth, "0%") == ["Entregar 100% do trabalho"]
        assert await _busca(c, auth, "__") == []


async def test_busca_so_a_propria_conta_e_ignora_o_apagado() -> None:
    async with _cliente() as c:
        dona, outra = await _conta(c), await _conta(c)
        await _marca(c, dona, "Terapia", 2)

        assert await _busca(c, outra, "terapia") == []

        r = await c.get(
            "/api/v1/calendar/events/search", params={"q": "terapia"}, headers=dona
        )
        evento = r.json()["events"][0]["id"]
        await c.delete(f"/api/v1/calendar/events/{evento}", headers=dona)
        assert await _busca(c, dona, "terapia") == []


async def test_uma_letra_so_nao_busca() -> None:
    async with _cliente() as c:
        auth = await _conta(c)
        r = await c.get(
            "/api/v1/calendar/events/search", params={"q": "a"}, headers=auth
        )
        assert r.status_code == 422
