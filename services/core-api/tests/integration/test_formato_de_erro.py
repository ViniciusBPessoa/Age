"""Todo erro sai no mesmo formato, com frase para a pessoa."""

from __future__ import annotations

import uuid

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.api import erros
from app.core.erros import Conflito, NaoEncontrado
from tests.security.test_seguranca_api import (  # noqa: F401
    _cliente,
    _conta,
    _recursos_limpos,
    pytestmark,
)


def _erro(r) -> dict:
    assert set(r.json()) == {"detail"}, r.text
    assert set(r.json()["detail"]) == {"error"}, r.text
    erro = r.json()["detail"]["error"]
    assert erro["code"] and erro["message"]
    return erro


@pytest.mark.parametrize(
    ("exc", "status", "codigo"),
    [
        (NaoEncontrado("x_not_found", "Não achei."), 404, "x_not_found"),
        (Conflito("x_changed", "Mudou."), 409, "x_changed"),
        (HTTPException(404, "Essa tarefa não existe."), 404, "not_found"),
        (RuntimeError("senha=123"), 500, "internal_error"),
    ],
)
def test_cada_tipo_de_erro(exc: Exception, status: int, codigo: str) -> None:
    app = FastAPI()
    erros.instalar(app)

    @app.get("/")
    async def falha() -> None:
        raise exc

    r = TestClient(app, raise_server_exceptions=False).get("/")
    assert r.status_code == status
    assert _erro(r)["code"] == codigo
    assert "senha" not in r.text


async def test_na_api_de_verdade() -> None:
    async with _cliente() as c:
        auth = await _conta(c)
        nada = uuid.uuid4()
        for metodo, url, corpo in (
            ("PATCH", f"/tasks/{nada}", {"title": "x"}),
            ("GET", f"/conversations/{nada}", None),
            ("GET", f"/attachments/{nada}/content", None),
            ("POST", "/tasks", {}),
            ("GET", "/rota-que-nao-existe", None),
            ("DELETE", "/auth/login", None),
        ):
            r = await c.request(metodo, f"/api/v1{url}", headers=auth, json=corpo)
            assert r.status_code >= 400
            _erro(r)


async def test_a_validacao_nao_devolve_o_que_foi_digitado() -> None:
    async with _cliente() as c:
        r = await c.post(
            "/api/v1/auth/register", json={"email": "a@b.dev", "password": "curta1"}
        )
        assert r.status_code == 422
        assert "curta1" not in r.text
        assert _erro(r)["details"]["fields"][0]["field"] == "password"
