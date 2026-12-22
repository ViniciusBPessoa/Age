"""Tamanho máximo do que entra pela API.

Sem teto, uma conta qualquer mandava uma tarefa com vinte mil etiquetas
ou um evento no ano 9999, e o servidor aceitava. Os tipos daqui entram
nos modelos de entrada; `tests/unit/test_limites_da_api.py` lê o OpenAPI
e quebra se uma rota nova aceitar texto ou lista sem tamanho.

`LimiteDeCorpo` vem antes disso: o Pydantic só mede depois de o corpo
inteiro estar na memória.
"""

from __future__ import annotations

import json
from datetime import date, datetime
from typing import Annotated, Any

from pydantic import AfterValidator, Field
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

ANO_MINIMO, ANO_MAXIMO = 2000, 2100
CORPO_MAXIMO = 512 * 1024
_JSON_MAXIMO = 16 * 1024


def _ano_aceito[T: (date, datetime)](valor: T) -> T:
    if not ANO_MINIMO <= valor.year <= ANO_MAXIMO:
        raise ValueError(f"data fora do intervalo aceito ({ANO_MINIMO} a {ANO_MAXIMO})")
    return valor


def _json_pequeno(valor: Any) -> Any:
    if len(json.dumps(valor, default=str)) > _JSON_MAXIMO:
        raise ValueError("conteúdo grande demais")
    return valor


Instante = Annotated[datetime, AfterValidator(_ano_aceito)]
Dia = Annotated[date, AfterValidator(_ano_aceito)]
# Id nosso é UUID (36). O de provedor externo pode ser bem maior.
Id = Annotated[str, Field(max_length=255)]
Etiqueta = Annotated[str, Field(max_length=100)]
Cursor = Annotated[str, Field(max_length=64)]
# Preferência é JSON livre por desenho; o que se limita é o tamanho.
JsonPequeno = Annotated[
    Any,
    AfterValidator(_json_pequeno),
    Field(json_schema_extra={"x-tamanho-maximo": _JSON_MAXIMO}),
]
MapaPequeno = Annotated[
    dict,
    AfterValidator(_json_pequeno),
    Field(json_schema_extra={"x-tamanho-maximo": _JSON_MAXIMO}),
]


class _CorpoGrande(Exception):
    pass


class LimiteDeCorpo:
    """Recusa com 413 o corpo acima do teto, sem lê-lo inteiro.

    Confere o `Content-Length` e também conta o que chega: o cabeçalho é
    do cliente e pode faltar ou mentir. `excecoes` são os caminhos de
    upload, com teto próprio.
    """

    def __init__(
        self, app: ASGIApp, maximo: int = CORPO_MAXIMO, excecoes: dict | None = None
    ) -> None:
        self.app, self.maximo, self.excecoes = app, maximo, excecoes or {}

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        teto = self.excecoes.get(scope["path"].rstrip("/"), self.maximo)
        declarado = dict(scope["headers"]).get(b"content-length", b"")
        if declarado.isdigit() and int(declarado) > teto:
            await self._recusa(scope, receive, send)
            return

        lidos, comecou = 0, False

        async def receber() -> Message:
            nonlocal lidos
            mensagem = await receive()
            lidos += len(mensagem.get("body", b""))
            if lidos > teto:
                raise _CorpoGrande
            return mensagem

        async def enviar(mensagem: Message) -> None:
            nonlocal comecou
            # O FastAPI transforma qualquer erro de leitura do corpo num
            # 400 genérico; aqui a causa é conhecida.
            if lidos > teto and not comecou:
                raise _CorpoGrande
            comecou = True
            await send(mensagem)

        try:
            await self.app(scope, receber, enviar)
        except _CorpoGrande:
            if not comecou:
                await self._recusa(scope, receive, send)

    @staticmethod
    async def _recusa(scope: Scope, receive: Receive, send: Send) -> None:
        resposta = JSONResponse(
            status_code=413,
            content={
                "detail": {
                    "error": {
                        "code": "payload_too_large",
                        "message": "Conteúdo grande demais.",
                    }
                }
            },
        )
        await resposta(scope, receive, send)
