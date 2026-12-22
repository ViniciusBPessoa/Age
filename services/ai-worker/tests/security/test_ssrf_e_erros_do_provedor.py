"""O endereço do provedor é do operador, e o corpo do erro não sai daqui.

Rodada 3 de `SEGURANCA.md`. Os dois ataques foram reproduzidos contra o
sistema no ar antes de virar teste:

- uma conta salvava `base_url: http://core-api:9999/v1` e o worker
  chamava esse endereço, de dentro da rede;
- o texto do erro do provedor chegava à tela.
"""

from __future__ import annotations

import logging
from uuid import uuid4

import httpx
import pytest

from app.adapters.llm import deepseek, mock, openai, registry  # noqa: F401  (registra)
from app.adapters.llm.registry import available_providers, build_llm
from app.config import Settings
from app.domain.erros_llm import mensagem_amigavel
from app.ports.llm import (
    AuthenticationError,
    LLMError,
    Message,
    NotSupported,
    ProviderUnavailable,
)

SEGREDO = "sk-vazou-1234 SEGREDO-INTERNO-42"
OI = [Message(role="user", content="oi")]


def _settings(**over) -> Settings:
    base = {
        "database_url": "postgresql+asyncpg://x@localhost/x",
        "redis_url": "redis://localhost:6379/0",
        "master_key": "k" * 48,
        "service_jwt_secret": "s" * 48,
    }
    return Settings(**{**base, **over})  # type: ignore[arg-type]


def _provedor(responder):
    """DeepSeek de verdade, com a rede trocada por `responder`."""
    p = build_llm("deepseek", api_key="sk-teste")
    p._client = httpx.AsyncClient(
        base_url=p._base_url,
        transport=httpx.MockTransport(responder),
        follow_redirects=p._client.follow_redirects,
    )
    return p


# ---------------------------------------------------------------
# SSRF
# ---------------------------------------------------------------
async def test_base_url_salvo_na_credencial_e_ignorado(monkeypatch) -> None:
    """Linhas antigas do banco ainda podem ter um endereço de atacante."""
    from app import credential_resolver as cr

    class Db:
        async def execute(self, *_a, **_k):
            class R:
                def first(self):
                    return ("openai", b"x", None, "http://core-api:9999/v1")

            return R()

    class Box:
        def __init__(self, _k) -> None: ...

        def decrypt(self, _b, _c) -> str:
            return "sk"

    monkeypatch.setattr(cr, "get_settings", _settings)
    monkeypatch.setattr(cr, "SecretBox", Box)
    cred = await cr.resolve(Db(), uuid4(), uuid4())
    assert cred.source == "user"
    assert cred.base_url is None


def test_verificacao_nao_aceita_endereco() -> None:
    from app.main import VerifyRequest

    assert "base_url" not in VerifyRequest.model_fields


@pytest.mark.parametrize("status", [301, 302, 307, 308])
async def test_redirecionamento_nao_e_seguido(status) -> None:
    """Um 307 do provedor levaria a chave para outro endereço."""
    vistos: list[str] = []

    def responder(req: httpx.Request) -> httpx.Response:
        vistos.append(str(req.url.host))
        return httpx.Response(status, headers={"location": "http://redis:6379/"})

    p = _provedor(responder)
    with pytest.raises(ProviderUnavailable):
        await p.complete(OI)
    with pytest.raises(ProviderUnavailable):
        async for _ in p.stream(OI):
            pass
    assert vistos == ["api.deepseek.com", "api.deepseek.com"]
    await p.aclose()


def test_todo_cliente_http_declara_que_nao_segue_redirecionamento() -> None:
    """Cliente novo sem a declaração quebra aqui."""
    from pathlib import Path

    faltando = []
    for arquivo in (Path(__file__).parents[2] / "app").rglob("*.py"):
        texto = arquivo.read_text(encoding="utf-8")
        partes = texto.split("httpx.AsyncClient(")[1:]
        faltando += [
            arquivo.name for p in partes if "follow_redirects=False" not in p[:400]
        ]
    assert faltando == []


# ---------------------------------------------------------------
# Mock em produção
# ---------------------------------------------------------------
def test_mock_nao_existe_em_producao(monkeypatch) -> None:
    monkeypatch.setattr(
        registry, "get_settings", lambda: _settings(environment="production")
    )
    assert "mock" not in {p["key"] for p in available_providers()}
    assert "deepseek" in {p["key"] for p in available_providers()}
    with pytest.raises(NotSupported):
        build_llm("mock", api_key="x")


# ---------------------------------------------------------------
# Corpo do erro
# ---------------------------------------------------------------
@pytest.mark.parametrize("status", [400, 401, 403, 404, 418, 422, 429, 500, 503])
@pytest.mark.parametrize("formato", ["json", "texto", "lista"])
async def test_corpo_do_provedor_nao_sai(status, formato, caplog) -> None:
    def responder(_req: httpx.Request) -> httpx.Response:
        match formato:
            case "json":
                corpo = {"error": {"message": SEGREDO, "code": SEGREDO}}
                return httpx.Response(status, json=corpo)
            case "lista":
                return httpx.Response(status, json=[SEGREDO])
            case _:
                return httpx.Response(status, text=SEGREDO)

    p = _provedor(responder)
    with caplog.at_level(logging.DEBUG), pytest.raises(LLMError) as erro:
        await p.complete(OI)
    for texto in (str(erro.value), mensagem_amigavel(erro.value), caplog.text):
        assert "SEGREDO" not in texto
        assert "sk-vazou" not in texto
    await p.aclose()


async def test_codigo_do_provedor_vai_para_o_log(caplog) -> None:
    """O que sobra tem que servir para depurar."""
    p = _provedor(
        lambda _r: httpx.Response(
            401, json={"error": {"message": SEGREDO, "code": "invalid_api_key"}}
        )
    )
    with caplog.at_level(logging.WARNING), pytest.raises(AuthenticationError):
        await p.complete(OI)
    assert "invalid_api_key" in caplog.text
    await p.aclose()


async def test_200_fora_do_formato_vira_erro_tipado() -> None:
    p = _provedor(lambda _r: httpx.Response(200, text="<html>portal</html>"))
    with pytest.raises(ProviderUnavailable):
        await p.complete(OI)
    await p.aclose()


def test_mensagem_desconhecida_nao_repete_a_excecao() -> None:
    assert SEGREDO not in mensagem_amigavel(LLMError(SEGREDO, provider="deepseek"))
