"""Regra pura das séries (§5.5.1) e da ordem das provas (§5.11)."""

from __future__ import annotations

from datetime import datetime, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest

from app.domain.provas import ProvaMarcada, em_ordem
from app.domain.series import SERIE_MAXIMA, abrir_serie, choques, resumo
from app.ports.calendar import Event, Flexibility

SP = ZoneInfo("America/Sao_Paulo")
SEGUNDA = datetime(2027, 3, 1, 8, tzinfo=SP)
FIM = SEGUNDA + timedelta(hours=2)


def _evento(inicio: datetime, titulo="Dentista", **mais) -> Event:
    return Event(
        id="e",
        calendar_id="c",
        title=titulo,
        start=inicio,
        end=inicio + timedelta(hours=1),
        **mais,
    )


def test_abre_uma_data_por_aula_ate_o_ultimo_dia_inclusive() -> None:
    vezes = abrir_serie("FREQ=WEEKLY;BYDAY=MO,WE;UNTIL=20270317", SEGUNDA, FIM)
    assert [f"{v.start:%d/%m %H:%M}" for v in vezes] == [
        "01/03 08:00",
        "03/03 08:00",
        "08/03 08:00",
        "10/03 08:00",
        "15/03 08:00",
        "17/03 08:00",
    ]
    assert all(v.end - v.start == timedelta(hours=2) for v in vezes)
    assert resumo(vezes).vezes == 6
    assert resumo(vezes).dias == (0, 2)


def test_oito_horas_continua_oito_horas_no_horario_de_verao() -> None:
    lisboa = ZoneInfo("Europe/Lisbon")
    inicio = datetime(2027, 3, 22, 8, tzinfo=lisboa)
    vezes = abrir_serie(
        "FREQ=WEEKLY;UNTIL=20270405", inicio, inicio + timedelta(hours=1)
    )
    assert [v.start.hour for v in vezes] == [8, 8, 8]
    assert vezes[0].start.utcoffset() != vezes[1].start.utcoffset()


def test_sem_fim_vale_um_ano() -> None:
    assert len(abrir_serie("FREQ=WEEKLY", SEGUNDA, FIM)) == 53


@pytest.mark.parametrize(
    "regra", ["FREQ=HOURLY", "FREQ=WEEKLY;UNTIL=20200101", "FREQ=SECONDLY", "lixo"]
)
def test_serie_que_nao_da_para_abrir_e_recusada(regra) -> None:
    with pytest.raises(ValueError):
        abrir_serie(regra, SEGUNDA, FIM)
    assert SERIE_MAXIMA < 24 * 366


def test_choque_olha_todas_as_datas_e_nao_so_a_primeira() -> None:
    vezes = abrir_serie("FREQ=WEEKLY;COUNT=10", SEGUNDA, FIM)
    livre = [_evento(SEGUNDA + timedelta(days=1))]
    assert choques(vezes, livre) is None

    quinta_semana = _evento(SEGUNDA + timedelta(weeks=4, hours=1))
    frase, intocavel = choques(vezes, [quinta_semana])
    assert "29/03 com 'Dentista'" in frase and intocavel

    solto = _evento(SEGUNDA, flexibility=Flexibility.FLEXIBLE)
    assert choques(vezes, [solto])[1] is False
    dia_inteiro = _evento(SEGUNDA, all_day=True)
    assert choques(vezes, [dia_inteiro]) is None


def _prova(assunto: str, dias: int, peso=None, estimado=0, estudado=0) -> ProvaMarcada:
    inicio = SEGUNDA + timedelta(days=dias)
    return ProvaMarcada(
        id=uuid4(),
        evento="e",
        assunto=assunto,
        titulo=assunto,
        inicio=inicio,
        fim=inicio + timedelta(hours=2),
        dia_inteiro=False,
        peso=peso,
        estimado_min=estimado,
        estudado_min=estudado,
    )


def _ordem(*provas: ProvaMarcada) -> list[str]:
    return [p.prova.assunto for p in em_ordem(provas, SEGUNDA)]


def test_na_mesma_semana_o_peso_decide() -> None:
    assert _ordem(_prova("Física", 4, 2), _prova("Cálculo", 5, 6)) == [
        "Cálculo",
        "Física",
    ]


def test_prova_de_amanha_vem_antes_da_mais_pesada_distante() -> None:
    assert _ordem(_prova("Cálculo", 20, 6), _prova("Física", 1, 2))[0] == "Física"


def test_a_menos_estudada_vem_antes() -> None:
    pronta = _prova("Física", 5, estimado=600, estudado=540)
    crua = _prova("Cálculo", 5, estimado=600, estudado=60)
    assert _ordem(pronta, crua) == ["Cálculo", "Física"]


def test_sem_peso_vale_a_media_e_prova_passada_sai() -> None:
    assert _ordem(_prova("A", 3), _prova("B", 5, 4), _prova("Velha", -2)) == ["A", "B"]


def test_motivo_diz_so_o_que_se_sabe() -> None:
    (uma,) = em_ordem([_prova("A", 1, 2.5, 90, 30)], SEGUNDA)
    assert uma.motivo == "peso 2.5, 30min estudadas de 1h30"
    (outra,) = em_ordem([_prova("A", 0)], SEGUNDA)
    assert outra.motivo == "sem plano de estudo"
