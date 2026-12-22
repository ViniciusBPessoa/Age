"""O token do worker vale para uma pessoa, uma direção e um minuto.

Na auditoria, um token de serviço lia a conta de qualquer um trocando o
cabeçalho `X-Age-User-Id`, e token sem emissor ou com validade de um ano
era aceito.
"""

from __future__ import annotations

import time
import uuid

import jwt
import pytest
from age_contracts.servico import AI_WORKER, CORE_API, claims_de_servico

from app.core.config import Settings, get_settings
from app.core.security import (
    TokenError,
    create_service_token,
    decode_access_token,
    usuario_do_worker,
)
from tests.security.test_seguranca_api import (  # noqa: F401
    _cliente,
    _conta,
    _recursos_limpos,
    pytestmark,
)


def _token(user_id=None, chave=None, **troca) -> str:
    claims = claims_de_servico(emissor=AI_WORKER, destino=CORE_API, user_id=user_id)
    for campo, valor in troca.items():
        if valor is None:
            claims.pop(campo, None)
        else:
            claims[campo] = valor
    return jwt.encode(
        claims, chave or get_settings().chave_worker_para_core, algorithm="HS256"
    )


async def test_o_cabecalho_nao_escolhe_a_conta() -> None:
    async with _cliente() as c:
        a, b = await _conta(c), await _conta(c)
        ids = {}
        for nome, auth in (("a", a), ("b", b)):
            ids[nome] = (await c.get("/api/v1/auth/me", headers=auth)).json()["id"]
            await c.post(
                "/api/v1/tasks", json={"title": f"segredo de {nome}"}, headers=auth
            )
        r = await c.get(
            "/internal/tasks/list",
            headers={
                "Authorization": f"Bearer {_token(uuid.UUID(ids['a']))}",
                "X-Age-User-Id": ids["b"],
            },
        )
        assert r.status_code == 200
        assert [t["title"] for t in r.json()["tasks"]] == ["segredo de a"]


EU = uuid.uuid4()
AGORA = int(time.time())


@pytest.mark.parametrize(
    "token",
    [
        pytest.param(lambda: _token(), id="sem usuario"),
        pytest.param(lambda: _token(sub="nao-e-uuid"), id="usuario malformado"),
        pytest.param(lambda: _token(EU, iss=None), id="sem emissor"),
        pytest.param(lambda: _token(EU, iss="core-api"), id="emissor trocado"),
        pytest.param(lambda: _token(EU, aud="ai-worker"), id="destino trocado"),
        pytest.param(lambda: _token(EU, typ="access"), id="tipo trocado"),
        pytest.param(lambda: _token(EU, iat=None), id="sem emissao"),
        pytest.param(lambda: _token(EU, exp=AGORA - 60), id="vencido"),
        pytest.param(lambda: _token(EU, exp=AGORA + 10**7), id="validade longa"),
        pytest.param(
            lambda: _token(EU, chave=get_settings().service_jwt_secret), id="raiz"
        ),
        pytest.param(
            lambda: _token(EU, chave=get_settings().chave_core_para_worker),
            id="chave da outra direcao",
        ),
        pytest.param(lambda: create_service_token("ai-worker"), id="devolvido"),
        pytest.param(lambda: "", id="vazio"),
    ],
)
async def test_token_que_nao_serve_e_recusado(token) -> None:
    async with _cliente() as c:
        r = await c.get(
            "/internal/tasks/list", headers={"Authorization": f"Bearer {token()}"}
        )
        assert r.status_code == 401


def test_token_bom_diz_de_quem_e() -> None:
    assert usuario_do_worker(_token(EU)) == EU
    with pytest.raises(TokenError):
        decode_access_token(_token(EU))


def test_cada_direcao_tem_a_sua_chave() -> None:
    s = get_settings()
    chaves = {s.service_jwt_secret, s.chave_core_para_worker, s.chave_worker_para_core}
    assert len(chaves) == 3

    base = s.model_dump()
    propria = Settings(**{**base, "service_key_worker_to_core": "w" * 40})
    assert propria.chave_worker_para_core == "w" * 40
    assert propria.chave_core_para_worker == s.chave_core_para_worker
    with pytest.raises(ValueError, match="32 caracteres"):
        Settings(**{**base, "service_key_worker_to_core": "curta"})
