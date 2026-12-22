"""Prova daqui a cinco meses também se planeja.

A leitura da agenda aceita no máximo 90 dias, e o prazo era passado
direto para ela: a pessoa recebia um erro 500.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from tests.security.test_seguranca_api import (  # noqa: F401
    _cliente,
    _conta,
    _recursos_limpos,
    pytestmark,
)


async def test_prazo_alem_de_90_dias_devolve_plano() -> None:
    async with _cliente() as c:
        auth = await _conta(c)
        prazo = datetime.now(UTC) + timedelta(days=150)
        r = await c.post(
            "/api/v1/study/plan/preview",
            json={
                "subject": "Cálculo II",
                "topics": [{"name": "Integrais", "estimated_min": 120}],
                "deadline": prazo.isoformat(),
            },
            headers=auth,
        )
        assert r.status_code == 200, r.text
        assert r.json()["fits"] is True
        assert r.json()["sessions"]
