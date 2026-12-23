"""O dia que o Pomodoro lê e o tempo que a conclusão registra (§7.4)."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from app.domain.pomodoro import (
    Sessao,
    TipoDeItem,
    dias_inteiros,
    entra_no_dia,
    minutos_reais,
    montar_itens,
)
from app.ports.calendar import Event
from app.ports.tasks import Task, TaskStatus

SP = ZoneInfo("America/Sao_Paulo")
DUAS = datetime(2027, 1, 15, 17, tzinfo=UTC)  # 14h em São Paulo
UMA_HORA = timedelta(hours=1)


def _evento(id_="e1", inicio=DUAS, title="Cálculo II: Integrais", **kw) -> Event:
    kw.setdefault("source", "age")
    return Event(
        id=id_, calendar_id="c", title=title, start=inicio, end=inicio + UMA_HORA, **kw
    )


SESSAO = Sessao(
    id="s1",
    assunto="Cálculo II",
    topico="Integrais",
    kind="study",
    parte=1,
    de_partes=1,
    status="planned",
    inicio=DUAS,
    fim=DUAS + UMA_HORA,
    event_ref="e1",
)


def _tipos(eventos, sessoes) -> list[tuple[str, str]]:
    return [(i.tipo.value, i.id) for i in montar_itens(eventos, sessoes, [], SP)]


@pytest.mark.parametrize("ref", ["e1", None])
def test_sessao_e_o_evento_dela_aparecem_uma_vez_so(ref) -> None:
    assert _tipos([_evento()], [replace(SESSAO, event_ref=ref)]) == [
        ("sessao_estudo", "s1")
    ]


@pytest.mark.parametrize(
    "outro",
    [
        _evento(title="Dentista"),
        _evento(source=None),
        _evento(inicio=DUAS + timedelta(minutes=30)),
    ],
    ids=["outro título", "não é do Age", "outro horário"],
)
def test_compromisso_que_so_coincide_nao_some(outro) -> None:
    tipos = _tipos([outro], [replace(SESSAO, event_ref=None)])
    assert sorted(tipos) == [("evento", "e1"), ("sessao_estudo", "s1")]


def test_sessao_segue_o_evento_que_foi_movido() -> None:
    movido = _evento(inicio=DUAS + timedelta(days=1), title="Integrais na biblioteca")
    (item,) = montar_itens([movido], [SESSAO], [], SP)
    assert item.titulo == "Integrais na biblioteca"
    assert item.inicio is not None
    assert item.inicio.isoformat() == "2027-01-16T14:00:00-03:00"


def test_sessao_sai_junto_com_o_evento_que_saiu_da_agenda() -> None:
    assert _tipos([], [SESSAO]) == []


def test_o_que_nao_se_aplica_vem_vazio() -> None:
    feriado = _evento("dia", all_day=True, title="Feriado")
    tarefa = Task(id="t1", list_id="l", title="Lista 3", due_date=date(2027, 1, 15))
    evento, item = montar_itens([feriado], [], [tarefa], SP)
    assert (evento.prazo, evento.concluido, evento.duracao_prevista_min) == (None,) * 3
    assert (item.inicio, item.fim, item.duracao_prevista_min) == (None,) * 3
    assert item.tipo is TipoDeItem.TAREFA
    # Prazo só com dia vale até o fim dele, no fuso da conta.
    assert item.prazo is not None
    assert item.prazo.isoformat() == "2027-01-15T23:59:59-03:00"


def _dia(dia: int, hora: int = 0, minuto: int = 0) -> datetime:
    return datetime(2027, 1, dia, hora, minuto, tzinfo=SP)


@pytest.mark.parametrize(
    ("inicio", "fim", "dias"),
    [
        (_dia(15), _dia(16), (15, 15)),
        (_dia(15), _dia(18), (15, 17)),
        # O mesmo, gravado até o último minuto em vez da meia-noite.
        (_dia(15), _dia(15, 23, 59), (15, 15)),
        (_dia(15), _dia(17, 23, 59), (15, 17)),
        (_dia(15), _dia(15), (15, 15)),
        # Meia-noite em São Paulo é 3h em UTC: o dia é o da conta.
        (_dia(15).astimezone(UTC), _dia(16).astimezone(UTC), (15, 15)),
    ],
)
def test_dia_inteiro_traz_as_datas_com_a_ultima_inclusa(inicio, fim, dias) -> None:
    dia = Event(
        id="d", calendar_id="c", title="Viagem", start=inicio, end=fim, all_day=True
    )
    (item,) = montar_itens([dia], [], [], SP)
    assert item.dia_inteiro is True
    assert (item.data_inicio, item.data_fim) == tuple(date(2027, 1, d) for d in dias)
    # O que já existia continua igual.
    assert (item.inicio, item.fim) == (inicio, fim)


def test_as_datas_sao_do_fuso_da_conta() -> None:
    """Em Tóquio, a meia-noite do dia 15 ainda é dia 14 em UTC."""
    toquio = ZoneInfo("Asia/Tokyo")
    zero = datetime(2027, 1, 15, tzinfo=toquio)
    dia = Event(
        id="d",
        calendar_id="c",
        title="Viagem",
        start=zero.astimezone(UTC),
        end=(zero + timedelta(days=1)).astimezone(UTC),
        all_day=True,
    )
    (item,) = montar_itens([dia], [], [], toquio)
    assert item.data_inicio == item.data_fim == date(2027, 1, 15)


def test_quem_tem_hora_nao_tem_data() -> None:
    (sessao,) = montar_itens([_evento()], [SESSAO], [], SP)
    (evento,) = montar_itens([_evento()], [], [], SP)
    for item in (sessao, evento):
        assert item.dia_inteiro is False
        assert (item.data_inicio, item.data_fim, item.prazo_data) == (None,) * 3


def test_sessao_num_bloco_de_dia_inteiro() -> None:
    bloco = replace(_evento(), start=_dia(15), end=_dia(16), all_day=True)
    (item,) = montar_itens([bloco], [SESSAO], [], SP)
    assert (item.tipo, item.dia_inteiro) == (TipoDeItem.SESSAO, True)
    assert item.data_inicio == item.data_fim == date(2027, 1, 15)


def test_prazo_data_so_quando_a_pessoa_nao_deu_hora() -> None:
    so_dia = Task(id="t", list_id="l", title="x", due_date=date(2027, 1, 15))
    # 23:59 escolhido por ela é hora, não é falta de hora.
    com_hora = Task(id="u", list_id="l", title="x", due_at=_dia(15, 23, 59))
    sem_prazo = Task(id="v", list_id="l", title="x")
    itens = montar_itens([], [], [so_dia, com_hora, sem_prazo], SP)
    assert [i.prazo_data for i in itens] == [date(2027, 1, 15), None, None]


def test_o_periodo_do_relatorio_vai_ate_a_borda_dos_dias() -> None:
    assert dias_inteiros(_dia(8, 15), _dia(15, 15), SP) == (_dia(8), _dia(16))
    # Já nas bordas, não cresce.
    assert dias_inteiros(_dia(15), _dia(16), SP) == (_dia(15), _dia(16))
    # Quem abre às 22h em São Paulo já está no dia seguinte em UTC.
    noite = _dia(15, 22).astimezone(UTC)
    assert dias_inteiros(noite - timedelta(days=1), noite, SP) == (_dia(14), _dia(16))


@pytest.mark.parametrize(
    ("focos", "informado", "minutos"),
    [
        (1500, 1500, 25),  # as duas medidas da mesma coisa: nunca 50
        (3000, 1500, 50),
        (1500, 3000, 50),
        (1500, None, 25),
        (0, 1500, 25),
        (0, 20, 1),
        (0, 0, None),
        (0, None, None),
        (10**9, None, 1440),
    ],
)
def test_vale_o_maior_e_nunca_a_soma(focos, informado, minutos) -> None:
    assert minutos_reais(focos, informado) == minutos


# Agora é 15/01 às 14h em São Paulo.
@pytest.mark.parametrize(
    ("prazo", "dias", "entra"),
    [
        ("ontem", (0, 1), True),
        ("mês passado", (0, 1), True),
        ("ontem", (-3, 4), True),  # a semana em volta também tem o hoje
        ("ontem", (1, 2), False),  # só amanhã
        ("mês passado", (-3, 0), False),  # só dias que já foram
        ("hoje", (0, 1), True),
        ("hoje", (1, 2), False),
        ("nenhum", (0, 1), False),
    ],
)
def test_atrasada_entra_quando_o_periodo_tem_hoje(prazo, dias, entra) -> None:
    hoje = date(2027, 1, 15)
    quando = {
        "ontem": hoje - timedelta(days=1),
        "mês passado": date(2026, 12, 10),
        "hoje": hoje,
        "nenhum": None,
    }[prazo]
    tarefa = Task(id="t", list_id="l", title="Lista 3", due_date=quando)
    zero = datetime(2027, 1, 15, tzinfo=SP)
    de, ate = (zero + timedelta(days=d) for d in dias)
    assert entra_no_dia(tarefa, de, ate, DUAS, SP) is entra


def test_atrasada_concluida_nao_volta() -> None:
    zero = datetime(2027, 1, 15, tzinfo=SP)
    feita = Task(
        id="t",
        list_id="l",
        title="Lista 3",
        due_date=date(2027, 1, 14),
        status=TaskStatus.DONE,
        completed_at=DUAS,
    )
    assert not entra_no_dia(feita, zero, zero + timedelta(days=1), DUAS, SP)


def test_venceu_hoje_antes_do_periodo_pedido() -> None:
    """O aplicativo pede de agora em diante, e ela venceu de manhã."""
    manha = Task(id="t", list_id="l", title="Lista 3", due_at=DUAS - timedelta(hours=4))
    assert entra_no_dia(manha, DUAS, DUAS + timedelta(hours=6), DUAS, SP)
