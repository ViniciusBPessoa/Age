"""Só é sessão o que o planejador comprovadamente escreveu (§5.5)."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.domain.estudo_antigo import ItemAntigo, analisar

INICIO = datetime(2026, 11, 10, 17, tzinfo=UTC)
LIVRE = "horário livre antes do prazo"


def _item(titulo: str, motivo: str = LIVRE, minutos: int = 60, **kw) -> ItemAntigo:
    return ItemAntigo(
        item=uuid4(),
        evento="e",
        titulo=titulo,
        titulo_atual=kw.pop("titulo_atual", titulo),
        motivo=motivo,
        inicio=INICIO,
        fim=INICIO + timedelta(minutes=minutos),
        minutos=minutos,
        **kw,
    )


P1 = _item("Cálculo II: Integrais (1/2)", "parte 1 de 2, perto do prazo")
P2 = _item("Cálculo II: Integrais (2/2)", "parte 2 de 2", 45)
REVISAO = _item("Cálculo II: Integrais (revisão)", "revisão D+3 para fixar", 25)


def test_partes_e_revisao_viram_sessao_com_a_estimativa_do_topico() -> None:
    certos, duvidas = analisar([P1, P2, REVISAO])
    assert duvidas == []
    assert [(c.bloco.tipo, c.bloco.parte, c.bloco.de_partes) for c in certos] == [
        ("study", 1, 2),
        ("study", 2, 2),
        ("review", 1, 1),
    ]
    assert {c.bloco.estimado_min for c in certos} == {105}
    assert {(c.bloco.assunto, c.bloco.topico) for c in certos} == {
        ("Cálculo II", "Integrais")
    }


def test_parte_recusada_conta_na_estimativa_mas_nao_vira_sessao() -> None:
    (so,), duvidas = analisar([P1, replace(P2, vale=False)])
    assert (so.item, so.bloco.estimado_min, duvidas) == (P1, 105, [])


@pytest.mark.parametrize(
    ("itens", "porque"),
    [
        ([_item("Dentista", "você pediu")], "motivo"),
        # O modelo também escreve "(1/2)": o motivo é que não é do planejador.
        ([_item("Cálculo: Integrais (1/2)", "para dar tempo")], "motivo"),
        ([_item("Cálculo: Integrais", "no seu horário preferido")], "prova"),
        ([replace(P1, titulo_atual="Outra coisa"), P2], "editado"),
        ([P1], "faltam partes"),
        ([REVISAO], "faltam partes"),
        ([P1, P1, P2], "repete"),
        ([_item("Cálculo II: Integrais (2/2)", "parte 1 de 2")], "não bate"),
        ([_item("Integrais")], "não separa"),
        ([_item("Cálculo: Integrais: por partes")], "não separa"),
    ],
)
def test_na_duvida_fica_como_evento(itens, porque) -> None:
    certos, duvidas = analisar(itens)
    assert certos == []
    assert porque in " ".join(d.porque for d in duvidas)


def test_motivo_fraco_vale_junto_de_um_forte_do_mesmo_assunto() -> None:
    fraco = _item("Cálculo II: Séries", "no seu horário preferido, perto do prazo")
    alheio = _item("Consulta: retorno", "perto do prazo")
    certos, duvidas = analisar([P1, P2, fraco, alheio])
    assert fraco in [c.item for c in certos]
    assert [d.item for d in duvidas] == [alheio]
