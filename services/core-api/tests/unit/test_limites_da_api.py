"""Nada entra pela API sem tamanho máximo.

A primeira parte lê o OpenAPI: rota nova que aceite texto ou lista sem
teto quebra aqui, sem ninguém precisar lembrar de escrever um teste.
"""

from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from pydantic import TypeAdapter, ValidationError

from app.core.limites import Dia, Instante, JsonPequeno, LimiteDeCorpo
from app.domain.routines import Routine, expand, validar_recorrencia
from app.main import app

_TEXTO_COM_TETO = ("maxLength", "enum", "format", "const", "pattern")


def _sem_teto() -> list[str]:
    esquema = app.openapi()
    defs = esquema["components"]["schemas"]
    vistos: set[str] = set()
    achados: list[str] = []

    def anda(no: dict, onde: str) -> None:
        if "$ref" in no:
            nome = no["$ref"].split("/")[-1]
            if nome not in vistos:
                vistos.add(nome)
                anda(defs[nome], nome)
            return
        for chave in ("anyOf", "allOf", "oneOf"):
            for ramo in no.get(chave, []):
                anda(ramo, onde)
        if "x-tamanho-maximo" in no:
            return
        tipo = no.get("type")
        if tipo == "array":
            if "maxItems" not in no:
                achados.append(f"lista {onde}")
            anda(no.get("items", {}), onde + "[]")
        elif tipo == "string" and not any(c in no for c in _TEXTO_COM_TETO):
            achados.append(f"texto {onde}")
        elif tipo == "object":
            if not no.get("properties") and "maxProperties" not in no:
                achados.append(f"objeto {onde}")
            for campo, valor in no.get("properties", {}).items():
                anda(valor, f"{onde}.{campo}")

    for caminho, metodos in esquema["paths"].items():
        for metodo, op in metodos.items():
            onde = f"{metodo} {caminho}"
            for conteudo in op.get("requestBody", {}).get("content", {}).values():
                anda(conteudo["schema"], onde)
            for p in op.get("parameters", []):
                # Cabeçalho já tem teto no uvicorn, para todos juntos.
                if p["in"] != "header":
                    anda(p["schema"], f"{onde} ?{p['name']}")
    return achados


def test_toda_entrada_tem_tamanho_maximo() -> None:
    assert _sem_teto() == []


@pytest.mark.parametrize("ano", [1, 1999, 2101, 9999])
def test_data_fora_do_intervalo_e_recusada(ano: int) -> None:
    with pytest.raises(ValidationError):
        TypeAdapter(Instante).validate_python(f"{ano:04}-06-01T00:00:00Z")
    with pytest.raises(ValidationError):
        TypeAdapter(Dia).validate_python(f"{ano:04}-06-01")


def test_json_livre_tem_teto() -> None:
    adaptador = TypeAdapter(JsonPequeno)
    assert adaptador.validate_python({"a": [1, 2]}) == {"a": [1, 2]}
    with pytest.raises(ValidationError):
        adaptador.validate_python({"a": "x" * 20_000})


def _app_de_corpo() -> TestClient:
    alvo = FastAPI()
    alvo.add_middleware(LimiteDeCorpo, maximo=100, excecoes={"/grande": 1000})

    @alvo.post("/{caminho}")
    async def eco(caminho: str, request: Request) -> int:
        return len(await request.body())

    return TestClient(alvo)


def test_corpo_grande_e_recusado_pelo_cabecalho_e_pela_contagem() -> None:
    c = _app_de_corpo()
    assert c.post("/x", content=b"a" * 100).json() == 100
    assert c.post("/x", content=b"a" * 101).status_code == 413

    def pedacos():
        for _ in range(20):
            yield b"a" * 10

    # Sem Content-Length: só a contagem pega.
    assert c.post("/x", content=pedacos()).status_code == 413
    assert c.post("/grande", content=b"a" * 500).json() == 500
    assert c.post("/grande", content=b"a" * 1001).status_code == 413


# ---------------------------------------------------------------
# Recorrência
# ---------------------------------------------------------------
AGORA = datetime(2026, 12, 1, 12, tzinfo=UTC)


def _expande(rrule: str, inicio: datetime = AGORA):
    rotina = Routine(
        id=None,
        title="x",
        rrule=rrule,
        duration=timedelta(minutes=30),
        started_at=inicio,
    )
    return expand(rotina, window_start=AGORA, window_end=AGORA + timedelta(days=28))


@pytest.mark.parametrize(
    "rrule",
    [
        "FREQ=SECONDLY",
        "FREQ=MINUTELY",
        "FREQ=HOURLY;BYMONTH=2;BYMONTHDAY=30",
        "FREQ=DAILY;INTERVAL=0",
        "FREQ=DAILY;INTERVAL=100000",
        "FREQ=DAILY;BYMONTH=2;BYMONTHDAY=30",
        "FREQ=WEEKLY;BYDAY=MO;BYSETPOS=5",
        "FREQ=DAILY;BYHOUR=1,2,3;BYMINUTE=1,2,3",
        "FREQ=DAILY;BYSECOND=1,2",
        "FREQ=DAILY\nRRULE:FREQ=SECONDLY",
        "FREQ=DAILY;FREQ=SECONDLY",
        "FREQ=WEEKLY;BYEASTER=1",
        "qualquer coisa",
    ],
)
def test_recorrencia_que_nao_termina_e_recusada_na_hora(rrule: str) -> None:
    antes = time.monotonic()
    with pytest.raises(ValueError):
        _expande(rrule, datetime(2020, 1, 1, tzinfo=UTC))
    assert time.monotonic() - antes < 1


@pytest.mark.parametrize(
    ("rrule", "quantas"),
    [
        ("FREQ=DAILY", 28),
        ("RRULE:FREQ=WEEKLY;BYDAY=MO,WE,FR", 12),
        ("FREQ=WEEKLY;INTERVAL=2;BYDAY=TU", 2),
        ("FREQ=MONTHLY;BYDAY=FR;BYSETPOS=-1", 1),
        ("FREQ=DAILY;COUNT=3", 3),
        ("FREQ=WEEKLY;BYDAY=TU;UNTIL=20261215T235959Z", 3),
        ("FREQ=DAILY;BYHOUR=19;BYMINUTE=0", 28),
        ("FREQ=YEARLY;BYMONTH=2;BYMONTHDAY=29", 0),
    ],
)
def test_recorrencia_comum_continua_igual(rrule: str, quantas: int) -> None:
    assert len(_expande(rrule)) == quantas


@pytest.mark.parametrize("rrule", ["FREQ=HOURLY", "RRULE:freq=hourly;INTERVAL=2"])
def test_rotina_nova_e_no_minimo_diaria(rrule: str) -> None:
    with pytest.raises(ValueError, match="diária"):
        validar_recorrencia(rrule, AGORA)
    validar_recorrencia("FREQ=DAILY", AGORA)


@pytest.mark.parametrize("ano", range(2000, 2101))
def test_todo_ano_de_inicio_tem_equivalente(ano: int) -> None:
    assert _expande("FREQ=DAILY", datetime(ano, 3, 1, tzinfo=UTC)) is not None
