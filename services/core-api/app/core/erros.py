"""Os erros que chegam a quem usa, num formato só.

    {"detail": {"error": {"code": "...", "message": "...", "details": {...}}}}

`code` é estável e em inglês, para o front decidir o que fazer; `message`
é a frase em português que a pessoa lê.

`services/` levanta `ErroDoAge` sem conhecer HTTP: cada classe diz o que
deu errado, e `api/erros.py` traduz para a resposta.
"""

from __future__ import annotations

from typing import Any


class ErroDoAge(Exception):
    """Algo que a pessoa precisa saber, com a frase já pronta."""

    status = 400

    def __init__(
        self, codigo: str, mensagem: str, *, detalhes: dict[str, Any] | None = None
    ) -> None:
        self.codigo, self.mensagem, self.detalhes = codigo, mensagem, detalhes
        super().__init__(mensagem)


class PedidoInvalido(ErroDoAge):
    """O pedido não faz sentido como veio."""


class NaoEncontrado(ErroDoAge):
    """Não existe, ou é de outra conta: a resposta é a mesma."""

    status = 404


class Conflito(ErroDoAge):
    """O estado mudou, ou já foi decidido."""

    status = 409


class ConteudoRecusado(ErroDoAge):
    """O pedido está bem formado, e o conteúdo não serve."""

    status = 422


def corpo_do_erro(
    codigo: str, mensagem: str, detalhes: dict[str, Any] | None = None
) -> dict[str, Any]:
    erro: dict[str, Any] = {"code": codigo, "message": mensagem}
    if detalhes:
        erro["details"] = detalhes
    return {"detail": {"error": erro}}
