"""Traduz qualquer erro para o formato de `core/erros.py`."""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from app.core.erros import ErroDoAge, corpo_do_erro

# Para o `HTTPException` que traz só a frase.
_CODIGO_POR_STATUS = {
    400: "bad_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    413: "payload_too_large",
    422: "invalid_input",
    429: "rate_limited",
    503: "unavailable",
}


async def _do_age(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, ErroDoAge)
    return JSONResponse(
        status_code=exc.status,
        content=corpo_do_erro(exc.codigo, exc.mensagem, exc.detalhes),
    )


async def _http(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, HTTPException)
    detalhe: object = exc.detail
    if isinstance(detalhe, dict) and "error" in detalhe:
        corpo: dict = {"detail": detalhe}
    else:
        corpo = corpo_do_erro(
            _CODIGO_POR_STATUS.get(exc.status_code, "error"), str(detalhe)
        )
    return JSONResponse(
        status_code=exc.status_code, content=corpo, headers=exc.headers
    )


async def _entrada(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)
    # Só onde e por quê. O Pydantic também devolve o valor recusado, que
    # pode ser uma senha.
    campos = [
        {"field": ".".join(str(p) for p in e["loc"][1:]), "reason": e["msg"]}
        for e in exc.errors()
    ]
    return JSONResponse(
        status_code=422,
        content=corpo_do_erro(
            "invalid_input",
            "Alguma informação não foi aceita. Confira e tente de novo.",
            {"fields": campos},
        ),
    )


async def _inesperado(_: Request, exc: Exception) -> JSONResponse:
    # O traceback já sai no log do servidor; aqui fica só a frase.
    return JSONResponse(
        status_code=500,
        content=corpo_do_erro(
            "internal_error", "Algo falhou do nosso lado. Tente de novo."
        ),
    )


def instalar(app: FastAPI) -> None:
    app.add_exception_handler(ErroDoAge, _do_age)
    app.add_exception_handler(HTTPException, _http)
    app.add_exception_handler(RequestValidationError, _entrada)
    app.add_exception_handler(Exception, _inesperado)
