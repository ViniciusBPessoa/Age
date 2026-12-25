"""O que pode aparecer num log dos dois serviços.

Regra (ARQUITETURA.md §12): nenhum texto de conversa, título, chave,
token ou e-mail inteiro. Duas camadas:

- quem escreve o log usa `descreve(exc)` no lugar da exceção, porque a
  mensagem dela costuma citar o valor que deu errado;
- `limpar` roda em toda linha, inclusive nas de biblioteca, que não
  seguem regra nenhuma nossa.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import PurePath

_REGRAS: tuple[tuple[re.Pattern[str], str], ...] = (
    # O log de acesso traz a URL inteira, e a busca de conversas vai nela.
    (re.compile(r"(/[^\s\"'?]*)\?[^\s\"']+"), r"\1?…"),
    # Também com o arroba escapado: o id de uma agenda do Google é o e-mail
    # de alguém, e vai no caminho do pedido.
    (re.compile(r"\b[\w.+%-]+(?:@|%40)[\w-]+(\.[\w-]+)+"), "‹e-mail›"),
    (re.compile(r"\beyJ[\w-]+\.[\w-]+\.[\w-]+"), "‹token›"),
    (re.compile(r"(?i)\bbearer\s+[\w.~+/=-]+"), "Bearer ‹token›"),
    (re.compile(r"\bsk-[\w-]{4,}"), "‹chave›"),
    # Pydantic e SQLAlchemy citam o valor recusado.
    (re.compile(r"input_value=.*?, input_type", re.DOTALL), "input_value=…, input_type"),
    (re.compile(r"\[parameters: .*", re.DOTALL), "[parameters: …]"),
    (re.compile(r"(?m)^(DETAIL|Detail):.*$"), r"\1: …"),
)


def limpar(texto: str) -> str:
    for padrao, troca in _REGRAS:
        texto = padrao.sub(troca, texto)
    return texto


def descreve(exc: BaseException) -> str:
    """Que erro foi e onde nasceu, sem a mensagem.

    `ValueError em plan_store.py:530` basta para achar a causa, e não
    leva para o log o título que a mensagem citava.
    """
    tb = exc.__traceback__
    while tb is not None and tb.tb_next is not None:
        tb = tb.tb_next
    nome = type(exc).__name__
    if tb is None:
        return nome
    arquivo = PurePath(tb.tb_frame.f_code.co_filename).name
    return f"{nome} em {arquivo}:{tb.tb_lineno}"


def apelido(valor: str) -> str:
    """O mesmo valor dá sempre o mesmo apelido, e não se volta dele.

    Para juntar no log as linhas de um mesmo e-mail ou IP.
    """
    return hashlib.sha256(valor.encode()).hexdigest()[:10]
