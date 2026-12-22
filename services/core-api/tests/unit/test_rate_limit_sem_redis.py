"""Com o Redis fora, o limite passa para a memória em vez de sumir.

Na auditoria, com o Redis parado, qualquer número de senhas erradas era
aceito, e cada tentativa levava segundos esperando a conexão.
"""

from __future__ import annotations

import asyncio
import os

os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://x@localhost/x")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
os.environ.setdefault("MASTER_KEY", "k" * 48)
os.environ.setdefault("JWT_SIGNING_KEY", "j" * 48)
os.environ.setdefault("SERVICE_JWT_SECRET", "s" * 48)

import pytest

from app.core import rate_limit
from app.core.rate_limit import Limit, allow, reset

CINCO = Limit(times=5, seconds=900)


class RedisMorto:
    def __init__(self, pendura: bool = False) -> None:
        self.tentativas, self.pendura = 0, pendura

    def pipeline(self, transaction: bool = True):
        self.tentativas += 1
        if not self.pendura:
            raise ConnectionError("fora do ar")
        return self

    def __getattr__(self, _nome):
        return lambda *a, **k: self

    async def execute(self):
        await asyncio.sleep(60)

    async def delete(self, _key):
        self.tentativas += 1
        raise ConnectionError("fora do ar")


@pytest.fixture
def morto(monkeypatch) -> RedisMorto:
    r = RedisMorto()
    monkeypatch.setattr(rate_limit, "get_redis", lambda: r)
    monkeypatch.setattr(rate_limit, "_local", type(rate_limit._local)())
    return r


async def test_sexta_senha_errada_e_barrada(morto) -> None:
    vereditos = [await allow("login:email", "ana@x.com", CINCO) for _ in range(7)]
    assert [v.allowed for v in vereditos] == [True] * 5 + [False] * 2
    assert 0 < vereditos[-1].retry_after <= 900
    assert (await allow("login:email", "bia@x.com", CINCO)).allowed


async def test_a_janela_anda_e_o_acerto_zera(morto, monkeypatch) -> None:
    agora = [1_000_000.0]
    monkeypatch.setattr(rate_limit.time, "time", lambda: agora[0])
    for _ in range(6):
        ultimo = await allow("b", "s", CINCO)
    assert not ultimo.allowed
    agora[0] += 901
    assert (await allow("b", "s", CINCO)).allowed
    for _ in range(6):
        ultimo = await allow("b", "s", CINCO)
    assert not ultimo.allowed
    await reset("b", "s")
    assert (await allow("b", "s", CINCO)).allowed


async def test_redis_morto_nao_e_consultado_a_cada_pedido(morto) -> None:
    for _ in range(20):
        await allow("b", "s", CINCO)
        await reset("b", "s")
    assert morto.tentativas == 1


async def test_redis_pendurado_nao_segura_o_login(monkeypatch) -> None:
    r = RedisMorto(pendura=True)
    monkeypatch.setattr(rate_limit, "get_redis", lambda: r)
    monkeypatch.setattr(rate_limit, "_ESPERA_PELO_REDIS", 0.05)
    async with asyncio.timeout(1):
        assert (await allow("b", "pendurado", CINCO)).allowed


async def test_a_memoria_tem_teto(morto, monkeypatch) -> None:
    monkeypatch.setattr(rate_limit, "_MAXIMO_LOCAL", 100)
    for i in range(500):
        await allow("b", f"s{i}", CINCO)
    assert len(rate_limit._local) == 100
    for _ in range(1000):
        await allow("b", "insistente", CINCO)
    assert len(rate_limit._local["rl:b:insistente"]) <= CINCO.times + 1
