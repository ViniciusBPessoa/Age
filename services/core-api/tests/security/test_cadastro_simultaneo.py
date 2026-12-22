"""Cadastros iguais ao mesmo tempo: um entra, os outros recebem 409."""

from __future__ import annotations

import asyncio
import uuid

from tests.security.test_seguranca_api import (  # noqa: F401
    SENHA,
    _cliente,
    _ip,
    _recursos_limpos,
    pytestmark,
)


async def test_mesmo_email_ao_mesmo_tempo_cria_uma_conta() -> None:
    corpo = {"email": f"dup-{uuid.uuid4().hex[:8]}@age.dev.br", "password": SENHA}
    ip = {"X-Forwarded-For": _ip()}
    async with _cliente() as c:
        rs = await asyncio.gather(
            *(c.post("/api/v1/auth/register", json=corpo, headers=ip) for _ in range(5))
        )
    assert sorted(r.status_code for r in rs) == [201, 409, 409, 409, 409]
