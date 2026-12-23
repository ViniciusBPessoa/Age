"""`docs/pomodoro-contrato-v1.json` é o que este código faz (§7.4).

O outro lado foi escrito a partir daquele arquivo. Aqui, sem banco: os
esquemas, as rotas e o dia montado. Os erros são provocados de verdade em
`tests/security/test_pomodoro.py`, e os do BFF em `bff-pomodoro.test.ts`.
"""

from __future__ import annotations

import json
import os
import re
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://x@localhost/x")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
os.environ.setdefault("MASTER_KEY", "k" * 48)
os.environ.setdefault("JWT_SIGNING_KEY", "j" * 48)
os.environ.setdefault("SERVICE_JWT_SECRET", "s" * 48)

from app.api.pomodoro import (  # noqa: E402
    ConcluidoOut,
    ConcluirIn,
    FocoIn,
    FocoOut,
    ItensOut,
)
from app.domain.pomodoro import Sessao, entra_no_dia, montar_itens  # noqa: E402
from app.main import app  # noqa: E402
from app.ports.calendar import Event  # noqa: E402
from app.ports.tasks import Task  # noqa: E402
from app.services.pomodoro import Dia  # noqa: E402

NOME = "pomodoro-contrato-v1.json"
# Em `docs/` na raiz do repositório; no container de teste, em `/docs`.
CONTRATO = json.loads(
    next(
        arquivo
        for pasta in Path(__file__).parents
        if (arquivo := pasta / "docs" / NOME).exists()
    ).read_text(encoding="utf-8")
)
EXEMPLOS = CONTRATO["exemplos"]
SP = ZoneInfo("America/Sao_Paulo")

ESQUEMAS = {
    ("GET", "/itens"): (None, ItensOut),
    ("PUT", "/focos/{foco_id}"): (FocoIn, FocoOut),
    ("DELETE", "/focos/{foco_id}"): (None, None),
    ("POST", "/itens/{tipo}/{item_id}/concluir"): (ConcluirIn, ConcluidoOut),
}


def _rota(exemplo: dict) -> tuple[str, str]:
    metodo, caminho = exemplo["pedido"]["metodo"], exemplo["pedido"]["rota"]
    (achada,) = [
        r
        for r in ESQUEMAS
        if r[0] == metodo and re.fullmatch(re.sub(r"\{\w+\}", "[^/]+", r[1]), caminho)
    ]
    return achada


def test_o_contrato_cobre_todas_as_rotas_e_so_elas() -> None:
    base = CONTRATO["base"]
    na_api = {
        (metodo.upper(), caminho.removeprefix(base)): operacao
        for caminho, metodos in app.openapi()["paths"].items()
        if caminho.startswith(base)
        for metodo, operacao in metodos.items()
    }
    assert set(na_api) == set(ESQUEMAS) == {_rota(e) for e in EXEMPLOS.values()}
    for nome, exemplo in EXEMPLOS.items():
        operacao = na_api[_rota(exemplo)]
        assert str(exemplo["resposta"]["status"]) in operacao["responses"], nome
        obrigatorios = {
            p["name"] for p in operacao.get("parameters", []) if p["in"] == "query"
        }
        assert set(exemplo["pedido"].get("query", {})) == obrigatorios, nome


@pytest.mark.parametrize("nome", EXEMPLOS)
def test_exemplo_passa_inteiro_pelo_esquema(nome: str) -> None:
    """Ida e volta: campo a mais, a menos ou em outro formato aparece."""
    exemplo = EXEMPLOS[nome]
    pedido, resposta = ESQUEMAS[_rota(exemplo)]
    for esquema, corpo in (
        (pedido, exemplo["pedido"].get("corpo")),
        (resposta, exemplo["resposta"]["corpo"]),
    ):
        if esquema is None:
            assert corpo is None
        else:
            assert esquema.model_validate(corpo).model_dump(mode="json") == corpo


def test_o_dia_do_exemplo_sai_do_codigo() -> None:
    exemplo = EXEMPLOS["ler_o_dia"]
    esperado = exemplo["resposta"]["corpo"]
    ids = [i["id"] for i in esperado["itens"]]

    def as_(dia: int, hora: int = 0, minuto: int = 0) -> datetime:
        return datetime(2027, 1, dia, hora, minuto, tzinfo=SP)

    def evento(id_: str, titulo: str, de: datetime, ate: datetime, **kw) -> Event:
        return Event(id=id_, calendar_id="c", title=titulo, start=de, end=ate, **kw)

    def tarefa(id_: str, titulo: str, **kw) -> Task:
        return Task(id=id_, list_id="l", title=titulo, **kw)

    eventos = [
        evento(ids[0], "Semana acadêmica", as_(14), as_(17), all_day=True),
        evento(ids[1], "Aniversário da Bia", as_(15), as_(16), all_day=True),
        evento(ids[2], "Dentista", as_(15, 10), as_(15, 10, 30)),
        evento("bloco", "Cálculo II: Integrais", as_(15, 14), as_(15, 15)),
    ]
    sessao = Sessao(
        id=ids[3],
        assunto="Cálculo II",
        topico="Integrais",
        kind="study",
        parte=1,
        de_partes=1,
        status="planned",
        inicio=as_(15, 14),
        fim=as_(15, 15),
        event_ref="bloco",
    )
    tarefas = [
        tarefa(ids[4], "Renovar o livro (atrasada)", due_date=date(2027, 1, 12)),
        tarefa(
            ids[5],
            "Entregar a lista 3 (prazo só com o dia)",
            due_date=date(2027, 1, 15),
            estimated=as_(15, 1) - as_(15, 0, 20),
        ),
        tarefa(ids[6], "Enviar o relatório (prazo com hora)", due_at=as_(15, 18)),
    ]
    inicio, fim = (
        datetime.fromisoformat(v) for v in exemplo["pedido"]["query"].values()
    )
    assert all(entra_no_dia(t, inicio, fim, as_(15, 12), SP) for t in tarefas)

    dia = Dia(
        conta_id=esperado["conta_id"],
        usuario=esperado["usuario"],
        fuso=SP.key,
        itens=montar_itens(eventos, [sessao], tarefas, SP),
    )
    saida = ItensOut.model_validate(dia, from_attributes=True)
    assert saida.model_dump(mode="json") == esperado


def test_todo_erro_tem_uma_classe_com_a_acao() -> None:
    classes = CONTRATO["classes_de_erro"]
    assert {e["classe"] for e in CONTRATO["erros"].values()} == set(classes)
    por_status = {
        400: "definitivo",
        401: "token",
        409: "item",
        413: "definitivo",
        422: "definitivo",
        429: "limite",
        500: "temporario",
        503: "temporario",
    }
    for nome, erro in CONTRATO["erros"].items():
        codigo = erro["corpo"]["detail"]["error"]["code"]
        esperada = por_status.get(
            erro["status"], "item" if codigo == "item_not_found" else "definitivo"
        )
        assert erro["classe"] == esperada, nome
