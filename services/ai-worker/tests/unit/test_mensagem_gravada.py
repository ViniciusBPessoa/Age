"""O turno só começa depois de a mensagem estar no banco.

O core-api enfileira dentro da transação do envio. Sem a espera, o
modelo recebia a conversa sem a última pergunta.
"""

from __future__ import annotations

import os
from contextlib import asynccontextmanager
from uuid import uuid4

os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://x@localhost/x")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
os.environ.setdefault("MASTER_KEY", "k" * 48)
os.environ.setdefault("SERVICE_JWT_SECRET", "s" * 48)

import pytest

from app.tasks import run_turn as modulo


def _banco_que_mostra_na(consulta_n: int, monkeypatch) -> list[int]:
    sessoes: list[int] = []

    class Resultado:
        def first(self):
            return (1,) if len(sessoes) >= consulta_n else None

    class Sessao:
        async def execute(self, *_a, **_k):
            return Resultado()

    @asynccontextmanager
    async def user_session(_uid):
        sessoes.append(1)
        yield Sessao()

    async def dorme(_s):
        return None

    monkeypatch.setattr(modulo, "user_session", user_session)
    monkeypatch.setattr(modulo.asyncio, "sleep", dorme)
    return sessoes


@pytest.mark.asyncio
async def test_espera_o_commit_em_sessoes_novas(monkeypatch) -> None:
    sessoes = _banco_que_mostra_na(4, monkeypatch)
    assert await modulo._mensagem_gravada(uuid4(), str(uuid4()))
    assert len(sessoes) == 4


@pytest.mark.asyncio
async def test_desiste_se_o_envio_foi_desfeito(monkeypatch) -> None:
    _banco_que_mostra_na(10_000, monkeypatch)
    assert not await modulo._mensagem_gravada(uuid4(), str(uuid4()))
