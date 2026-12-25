"""O que o modelo leu da grade vira proposta, ou volta com o motivo (§5.5.1)."""

from __future__ import annotations

from datetime import datetime, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest

from app.domain.tools.faculdade_tools import (
    _hora,
    propose_class_schedule,
    propose_exam,
)
from app.domain.tools.registry import ToolContext, execute_tool
from app.staging import StagingBuilder

TZ = "America/Sao_Paulo"
HOJE = datetime.now(ZoneInfo(TZ)).date()
FIM = HOJE + timedelta(days=120)
PERIODO = {"first_day": HOJE.isoformat(), "last_day": FIM.isoformat()}


@pytest.fixture
def ctx() -> ToolContext:
    ids = {"user_id": uuid4(), "conversation_id": uuid4()}
    return ToolContext(**ids, timezone=TZ, plan_builder=StagingBuilder(**ids))


def _aula(**mais) -> dict:
    return {
        "title": "Cálculo I",
        "weekdays": ["MO", "WE"],
        "start": "8h",
        "end": "10:00",
        **mais,
    }


@pytest.mark.parametrize(
    ("texto", "certo"),
    [("8", "08:00"), ("8h", "08:00"), ("8h30", "08:30"), ("19:20", "19:20")],
)
def test_hora_como_vem_escrita_na_grade(texto, certo) -> None:
    assert f"{_hora(texto):%H:%M}" == certo


async def test_cada_materia_vira_um_item_fixo_que_se_repete(ctx) -> None:
    r = await propose_class_schedule(
        ctx, {**PERIODO, "classes": [_aula(location="Sala 3"), _aula(title="Física")]}
    )
    assert r["staged_classes"] == ["Cálculo I", "Física"]
    primeira = ctx.plan_builder.items[0].payload
    comeca = datetime.fromisoformat(primeira["start"])
    assert comeca.weekday() in (0, 2) and comeca.hour == 8 and comeca.date() >= HOJE
    assert (primeira["duration_min"], primeira["flexibility"]) == (120, "fixed")
    assert primeira["location"] == "Sala 3"
    assert primeira["rrule"].startswith("FREQ=WEEKLY;BYDAY=MO,WE;UNTIL=")


async def test_aula_ilegivel_volta_pelo_nome_e_nao_some(ctx) -> None:
    ruins = [
        _aula(title="Sem dia", weekdays=[]),
        _aula(title="Borrada", start="??"),
        _aula(title="Ao contrário", start="10:00", end="08:00"),
        _aula(title="25 horas", start="25:00", end="26:00"),
    ]
    r = await propose_class_schedule(ctx, {**PERIODO, "classes": [_aula(), *ruins]})
    assert r["staged_classes"] == ["Cálculo I"]
    assert [x["title"] for x in r["refused"]] == [a["title"] for a in ruins]
    assert all(x["why"] for x in r["refused"])


@pytest.mark.parametrize(
    "datas",
    [
        {},
        {"first_day": "2020-02-01", "last_day": "2020-06-30"},
        {"first_day": HOJE.isoformat(), "last_day": "2099-01-01"},
        {"first_day": HOJE.isoformat(), "last_day": "junho"},
    ],
)
async def test_periodo_sem_sentido_nao_propoe_nada(ctx, datas) -> None:
    r = await propose_class_schedule(ctx, {**datas, "classes": [_aula()]})
    assert "error" in r and ctx.plan_builder.is_empty


async def test_prova_com_e_sem_hora(ctx) -> None:
    dia = (HOJE + timedelta(days=20)).isoformat()
    base = {"subject": "Cálculo I", "date": dia, "reason": "você disse"}
    assert (await propose_exam(ctx, {**base, "start": "14h", "weight": 4}))["staged"]
    assert (await propose_exam(ctx, base))["all_day"] is True
    com, sem = (i.payload for i in ctx.plan_builder.items)
    assert com["exam"] == {"assunto": "Cálculo I", "peso": 4.0}
    assert datetime.fromisoformat(com["end"]) - datetime.fromisoformat(
        com["start"]
    ) == timedelta(hours=2)
    assert sem["all_day"] and sem["exam"]["peso"] is None


@pytest.mark.parametrize(
    "ruim",
    [
        {"date": "2020-01-01"},
        {"date": "dia 20"},
        {"weight": 0},
        {"subject": " "},
        {"start": "16:00", "end": "14:00"},
    ],
)
async def test_prova_errada_volta_com_o_motivo(ctx, ruim) -> None:
    dia = (HOJE + timedelta(days=20)).isoformat()
    r = await propose_exam(ctx, {"subject": "A", "date": dia, "reason": "x", **ruim})
    assert "error" in r and ctx.plan_builder.is_empty


async def test_depois_de_ler_a_foto_continua_so_propondo(ctx) -> None:
    """A foto da grade é conteúdo de fora: nada pode gravar direto."""
    ctx.leu_conteudo_externo = True
    await execute_tool(
        "propose_class_schedule", {**PERIODO, "classes": [_aula()]}, ctx
    )
    assert [i.target for i in ctx.plan_builder.items] == ["event"]
    assert "aprovacao_so_pelo_cartao" in await execute_tool("apply_proposals", {}, ctx)
