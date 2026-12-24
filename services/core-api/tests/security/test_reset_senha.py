"""Reset de senha por e-mail, de ponta a ponta.

Contra o Postgres e o Redis de verdade. O único dublê é o envio de
e-mail, trocado por uma lista que guarda o que teria saído: é dela que
o teste tira o link, como a pessoa tiraria da caixa de entrada.

O que se prova:

- o fluxo inteiro funciona e derruba as sessões abertas;
- o link vale uma vez, expira, e um pedido novo mata o anterior;
- o link de uma conta não serve para outra;
- dois envios simultâneos do mesmo link: só um troca a senha;
- e-mail inexistente recebe a mesma resposta, e nenhum e-mail sai;
- o limite por e-mail segura a inundação da caixa de alguém.
"""

from __future__ import annotations

import asyncio
import os
import uuid
from collections.abc import AsyncIterator
from urllib.parse import parse_qs, urlparse

import pytest

pytestmark = pytest.mark.skipif(
    not os.getenv("MIGRATION_DATABASE_URL"),
    reason="precisa do Postgres e do Redis (make up)",
)

SENHA = "SenhaForte#2026"
NOVA = "OutraSenha#2027"


@pytest.fixture(autouse=True)
async def _recursos_limpos() -> AsyncIterator[None]:
    from app.core.db import dispose_engine
    from app.core.redis import close_redis

    await dispose_engine()
    await close_redis()
    yield
    await dispose_engine()
    await close_redis()


@pytest.fixture
def caixa(monkeypatch) -> list:
    """Os e-mails que teriam saído, na ordem."""
    enviados: list = []

    async def falso(email) -> bool:
        enviados.append(email)
        return True

    monkeypatch.setattr("app.api.auth.send_email", falso)
    return enviados


def _cliente():
    from httpx import ASGITransport, AsyncClient

    from app.main import app

    app.dependency_overrides.clear()
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://t")


def _ip() -> dict[str, str]:
    n = uuid.uuid4().int
    return {"X-Forwarded-For": f"10.{n % 250}.{(n >> 8) % 250}.{(n >> 16) % 250 + 1}"}


async def _conta(cliente) -> tuple[str, dict[str, str]]:
    email = f"reset-{uuid.uuid4().hex[:12]}@age.dev.br"
    r = await cliente.post(
        "/api/v1/auth/register",
        json={"email": email, "password": SENHA, "name": "Reset"},
        headers=_ip(),
    )
    assert r.status_code == 201, r.text
    return email, {"Authorization": f"Bearer {r.json()['access_token']}"}


async def _pedir(cliente, email: str):
    return await cliente.post(
        "/api/v1/auth/password/forgot", json={"email": email}, headers=_ip()
    )


def _token(email_enviado) -> str:
    link = next(
        linha for linha in email_enviado.body.splitlines() if "redefinir-senha" in linha
    )
    return parse_qs(urlparse(link.strip()).query)["token"][0]


async def _redefinir(cliente, token: str, senha: str = NOVA):
    return await cliente.post(
        "/api/v1/auth/password/reset",
        json={"token": token, "new_password": senha},
        headers=_ip(),
    )


async def _login(cliente, email: str, senha: str) -> int:
    r = await cliente.post(
        "/api/v1/auth/login", json={"email": email, "password": senha}, headers=_ip()
    )
    return r.status_code


async def test_fluxo_completo_troca_a_senha_e_derruba_as_sessoes(caixa) -> None:
    async with _cliente() as c:
        email, auth = await _conta(c)
        assert (await c.get("/api/v1/auth/me", headers=auth)).status_code == 200

        r = await _pedir(c, email)
        assert r.status_code == 202
        assert len(caixa) == 1 and caixa[0].to == email

        r = await _redefinir(c, _token(caixa[0]))
        assert r.status_code == 204, r.text

        # A sessão que estava aberta morre na hora, sem esperar o access
        # token expirar.
        assert (await c.get("/api/v1/auth/me", headers=auth)).status_code == 401
        assert await _login(c, email, SENHA) == 401
        assert await _login(c, email, NOVA) == 200


async def test_link_vale_uma_vez(caixa) -> None:
    async with _cliente() as c:
        email, _ = await _conta(c)
        await _pedir(c, email)
        token = _token(caixa[0])

        assert (await _redefinir(c, token)).status_code == 204
        r = await _redefinir(c, token, "TerceiraSenha#2028")
        assert r.status_code == 400
        assert r.json()["detail"]["error"]["code"] == "invalid_reset_token"
        assert await _login(c, email, NOVA) == 200


async def test_link_expirado_e_recusado(caixa) -> None:
    from app.core.config import get_settings

    settings = get_settings()
    original = settings.password_reset_ttl_seconds
    settings.password_reset_ttl_seconds = -1
    try:
        async with _cliente() as c:
            email, _ = await _conta(c)
            await _pedir(c, email)
            assert (await _redefinir(c, _token(caixa[0]))).status_code == 400
            assert await _login(c, email, SENHA) == 200
    finally:
        settings.password_reset_ttl_seconds = original


async def test_pedido_novo_invalida_o_link_anterior(caixa) -> None:
    async with _cliente() as c:
        email, _ = await _conta(c)
        await _pedir(c, email)
        await _pedir(c, email)
        primeiro, segundo = _token(caixa[0]), _token(caixa[1])

        assert (await _redefinir(c, primeiro)).status_code == 400
        assert (await _redefinir(c, segundo)).status_code == 204


async def test_link_de_uma_conta_nao_serve_para_outra(caixa) -> None:
    async with _cliente() as c:
        email_a, _ = await _conta(c)
        email_b, _ = await _conta(c)
        await _pedir(c, email_a)
        segredo_a = _token(caixa[0]).split(".", 1)[1]

        # Descobrir o id de B não basta: o segredo é de A.
        await _pedir(c, email_b)
        id_b = _token(caixa[1]).split(".", 1)[0]

        assert (await _redefinir(c, f"{id_b}.{segredo_a}")).status_code == 400
        assert await _login(c, email_b, SENHA) == 200


async def test_dois_envios_simultaneos_so_um_troca(caixa) -> None:
    """O teste sequencial passaria com ler-e-depois-gravar; este não."""
    async with _cliente() as c:
        email, _ = await _conta(c)
        await _pedir(c, email)
        token = _token(caixa[0])

        respostas = await asyncio.gather(
            _redefinir(c, token, "SenhaDaAbaUm#2027"),
            _redefinir(c, token, "SenhaDaAbaDois#2027"),
        )
        assert sorted(r.status_code for r in respostas) == [204, 400]


async def test_email_inexistente_recebe_a_mesma_resposta(caixa) -> None:
    async with _cliente() as c:
        email, _ = await _conta(c)
        real = await _pedir(c, email)
        falso = await _pedir(c, f"ninguem-{uuid.uuid4().hex[:8]}@age.dev.br")

        assert real.status_code == falso.status_code == 202
        assert real.json() == falso.json()
        assert [e.to for e in caixa] == [email]


async def test_limite_por_email_segura_a_inundacao(caixa) -> None:
    async with _cliente() as c:
        email, _ = await _conta(c)
        codigos = [(await _pedir(c, email)).status_code for _ in range(4)]

        assert codigos == [202, 202, 202, 429]
        assert len(caixa) == 3


async def test_senha_nova_curta_e_recusada(caixa) -> None:
    async with _cliente() as c:
        email, _ = await _conta(c)
        await _pedir(c, email)
        assert (await _redefinir(c, _token(caixa[0]), "curta")).status_code == 422
        assert await _login(c, email, SENHA) == 200


@pytest.mark.parametrize(
    "token",
    ["sem-ponto-nenhum-aqui", "nao-e-uuid.segredo-qualquer-com-mais-de-32-caracteres"],
)
async def test_token_malformado_e_recusado(caixa, token: str) -> None:
    async with _cliente() as c:
        assert (await _redefinir(c, token)).status_code == 400
