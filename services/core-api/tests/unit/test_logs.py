"""Nenhum log leva texto da pessoa: conversa, título, chave, token, e-mail.

Este arquivo existe IGUAL nos dois serviços.
"""

from __future__ import annotations

import ast
import json
import logging
import sys
from pathlib import Path

import pytest
from age_contracts.logs import apelido, descreve, limpar

from app.core.tracing import TraceFormatter

APP = Path(__file__).resolve().parents[2] / "app"

# O que não entra num log nem por acidente: a exceção crua, porque a
# mensagem cita o valor, e os campos que guardam texto da pessoa.
_NOMES = {"exc", "e", "err", "erro", "error", "url", "email", "token", "subject"}
_CAMPOS = {
    "title", "content", "body", "to", "email", "text", "summary", "name",
    "topic_name", "arguments", "api_key", "text_content",
}  # fmt: skip
_METODOS = {"debug", "info", "warning", "error", "exception", "critical"}
# `call.name` é o nome da ferramenta, do nosso catálogo.
_PERMITIDOS = {"call.name"}


def _suspeitos(no: ast.Call) -> list[str]:
    achados = []
    for arg in no.args[1:]:
        alvo = arg
        if isinstance(alvo, ast.Name) and alvo.id in _NOMES:
            achados.append(alvo.id)
        if (
            isinstance(alvo, ast.Attribute)
            and alvo.attr in _CAMPOS
            and ast.unparse(alvo) not in _PERMITIDOS
        ):
            achados.append(ast.unparse(alvo))
    if no.args and isinstance(no.args[0], ast.JoinedStr):
        achados.append("f-string")
    return achados


def test_nenhum_log_recebe_texto_da_pessoa() -> None:
    ruins = []
    for arquivo in APP.rglob("*.py"):
        for no in ast.walk(ast.parse(arquivo.read_text(encoding="utf-8"))):
            if (
                isinstance(no, ast.Call)
                and isinstance(no.func, ast.Attribute)
                and no.func.attr in _METODOS
                and ast.unparse(no.func.value) in {"log", "_log", "self._log"}
            ):
                ruins += [
                    f"{arquivo.name}:{no.lineno} {s}" for s in _suspeitos(no)
                ]
    assert ruins == [], "use descreve(exc), apelido(valor) ou o id"


@pytest.mark.parametrize(
    ("linha", "some"),
    [
        ('"GET /api/v1/conversations?q=terapia+hoje HTTP/1.1" 200', "terapia"),
        ("GET http://core-api:8000/internal/x?subject=C%C3%A1lculo 200", "subject"),
        ("conta ana.silva+x@exemplo.com.br existe", "ana.silva"),
        ("Authorization: Bearer abc.def-123", "abc.def"),
        ("token eyJhbGciOi.eyJzdWIi.c2ln fim", "eyJzdWIi"),
        ("chave sk-proj-abc123456 recusada", "abc123456"),
        ("x input_value='minha senha', input_type=str", "minha senha"),
        ("[SQL: insert]\n[parameters: ('Consulta', 1)]\n(fim)", "Consulta"),
        ("erro\nDETAIL:  Key (email)=(a) exists.\nfim", "Key (email)"),
    ],
)
def test_limpar_tira_o_que_e_sensivel(linha: str, some: str) -> None:
    assert some not in limpar(linha)


@pytest.mark.parametrize(
    "linha",
    [
        '10.0.0.1:0 - "GET /healthz HTTP/1.1" 200',
        "turno 5ee2adf6-8b76-4717-83ea-c8f0bdba6644 iniciado (trace=abc)",
        "rate limit estourado bucket=login:email subject=0a1b2c retry_after=5s",
        "o que houve? nada",
    ],
)
def test_limpar_nao_mexe_no_resto(linha: str) -> None:
    assert limpar(linha) == linha


def test_a_linha_de_log_sai_limpa_inclusive_o_traceback() -> None:
    try:
        raise ValueError("falhou para ana@exemplo.com")
    except ValueError:
        registro = logging.LogRecord(
            "x", logging.ERROR, __file__, 1, "de %s", ("bia@exemplo.com",),
            sys.exc_info(),
        )  # fmt: skip
    linha = json.loads(TraceFormatter().format(registro))
    assert "bia" not in linha["msg"]
    assert "ana@" not in linha["exc"]
    assert "Traceback" in linha["exc"]


def test_descreve_diz_onde_e_nao_o_que() -> None:
    try:
        raise KeyError("título secreto")
    except KeyError as exc:
        texto = descreve(exc)
    assert texto.startswith("KeyError em test_logs.py:")
    assert "secreto" not in texto


def test_apelido_junta_sem_revelar() -> None:
    assert apelido("ana@x.com") == apelido("ana@x.com") != apelido("bia@x.com")
    assert "ana" not in apelido("ana@x.com")


def test_o_email_no_caminho_da_agenda_do_google_nao_vai_para_o_log() -> None:
    linha = limpar(
        "HTTP Request: GET https://www.googleapis.com/calendar/v3/calendars/"
        "ana%2Bfaculdade%40gmail.com/events?syncToken=x"
    )
    assert "gmail" not in linha and "ana" not in linha
