"""O dia, como o Pomodoro o lê, e quanto tempo de foco vale na conclusão.

Regra pura do contrato de ARQUITETURA.md §7.4.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from enum import StrEnum
from typing import Any
from zoneinfo import ZoneInfo

from app.domain.planner import PlannedSession, SessionKind
from app.ports.calendar import Event
from app.ports.tasks import Task

UM_DIA = 24 * 60 * 60


class TipoDeItem(StrEnum):
    SESSAO = "sessao_estudo"
    EVENTO = "evento"
    TAREFA = "tarefa"


@dataclass(frozen=True)
class Sessao:
    id: str
    assunto: str
    topico: str
    kind: str
    parte: int
    de_partes: int
    status: str
    inicio: datetime
    fim: datetime
    event_ref: str | None

    @property
    def titulo(self) -> str:
        return PlannedSession(
            topic_name=self.topico,
            kind=SessionKind(self.kind),
            start=self.inicio,
            end=self.fim,
            part=self.parte,
            of_parts=self.de_partes,
        ).title(self.assunto)


@dataclass(frozen=True)
class Item:
    """Um item do contrato. O que não se aplica ao tipo é `None`."""

    id: str
    tipo: TipoDeItem
    titulo: str
    inicio: datetime | None = None
    fim: datetime | None = None
    prazo: datetime | None = None
    duracao_prevista_min: int | None = None
    concluido: bool | None = None
    dia_inteiro: bool = False
    data_inicio: date | None = None
    data_fim: date | None = None
    prazo_data: date | None = None


def _e_a_mesma(sessao: Sessao, evento: Event) -> bool:
    """O evento é o bloco desta sessão?

    O vínculo gravado decide. Sem ele, vale o bloco que o Age criou no
    mesmo horário e com o tópico no título: só o horário esconderia um
    compromisso que coincidiu.
    """
    if sessao.event_ref is not None:
        return sessao.event_ref == evento.id
    return (
        evento.source == "age"
        and (evento.start, evento.end) == (sessao.inicio, sessao.fim)
        and sessao.topico.strip().casefold() in evento.title.casefold()
    )


def montar_itens(
    eventos: Iterable[Event],
    sessoes: Iterable[Sessao],
    tarefas: Iterable[Task],
    tz: ZoneInfo,
) -> list[Item]:
    """Cada compromisso uma vez só, em ordem de horário; tarefas no fim.

    A sessão com vínculo segue o evento dela: o horário é o da agenda, e
    se o bloco saiu da agenda ou do período, a sessão sai junto.
    """
    soltos = list(eventos)
    itens: list[Item] = []

    for sessao in sessoes:
        bloco = next((e for e in soltos if _e_a_mesma(sessao, e)), None)
        if bloco is None and sessao.event_ref is not None:
            continue
        if bloco is not None:
            soltos.remove(bloco)
        inicio = bloco.start if bloco else sessao.inicio
        fim = bloco.end if bloco else sessao.fim
        itens.append(
            Item(
                id=sessao.id,
                tipo=TipoDeItem.SESSAO,
                titulo=bloco.title if bloco else sessao.titulo,
                inicio=inicio.astimezone(tz),
                fim=fim.astimezone(tz),
                duracao_prevista_min=_minutos(inicio, fim),
                concluido=sessao.status == "done",
                **(_dias(bloco, tz) if bloco else {}),
            )
        )

    itens += [
        Item(
            id=e.id or "",
            tipo=TipoDeItem.EVENTO,
            titulo=e.title,
            inicio=e.start.astimezone(tz),
            fim=e.end.astimezone(tz),
            # "1440 minutos" para um feriado não é duração de nada.
            duracao_prevista_min=None if e.all_day else _minutos(e.start, e.end),
            **_dias(e, tz),
        )
        for e in soltos
    ]
    itens.sort(key=lambda i: (i.inicio is None, i.inicio, i.titulo))

    return itens + [
        Item(
            id=t.id or "",
            tipo=TipoDeItem.TAREFA,
            titulo=t.title,
            prazo=prazo_de(t, tz),
            duracao_prevista_min=t.estimated_min,
            concluido=t.is_done,
            prazo_data=None if t.has_due_time else t.due_date,
        )
        for t in tarefas
    ]


def _dias(evento: Event, tz: ZoneInfo) -> dict[str, Any]:
    """Os dias de um evento de dia inteiro, no fuso da conta.

    O último é inclusivo. O fim gravado costuma ser a meia-noite do dia
    seguinte, que não faz parte dele; 23:59 do próprio dia dá no mesmo.
    """
    if not evento.all_day:
        return {}
    ultimo = max(evento.start, evento.end - timedelta(microseconds=1))
    return {
        "dia_inteiro": True,
        "data_inicio": evento.start.astimezone(tz).date(),
        "data_fim": ultimo.astimezone(tz).date(),
    }


def dias_inteiros(
    inicio: datetime, fim: datetime, tz: ZoneInfo
) -> tuple[datetime, datetime]:
    """O período esticado até as bordas dos dias que ele toca.

    O foco é do dia em que começou: "últimos 7 dias" pedido às 15h não
    pode deixar de fora a manhã do primeiro.
    """
    primeiro = inicio.astimezone(tz).date()
    ultimo = (fim - timedelta(microseconds=1)).astimezone(tz).date()
    return (
        datetime.combine(primeiro, time(), tzinfo=tz),
        datetime.combine(ultimo + timedelta(days=1), time(), tzinfo=tz),
    )


def prazo_de(tarefa: Task, tz: ZoneInfo) -> datetime | None:
    """Prazo só com dia vale até o fim dele, no fuso da conta."""
    if tarefa.due_at is not None:
        return tarefa.due_at.astimezone(tz)
    if tarefa.due_date is not None:
        return datetime.combine(tarefa.due_date, time(23, 59, 59), tzinfo=tz)
    return None


def entra_no_dia(
    tarefa: Task, inicio: datetime, fim: datetime, agora: datetime, tz: ZoneInfo
) -> bool:
    """Vence no período. Se ele inclui hoje, também a atrasada em aberto.

    Ela continua esperando ser feita, e é hoje que dá para fazer. Olhar a
    semana passada ou a que vem não a repete.
    """
    prazo = prazo_de(tarefa, tz)
    if prazo is None:
        return False
    if inicio <= prazo < fim:
        return True
    hoje = datetime.combine(agora.astimezone(tz).date(), time(), tzinfo=tz)
    inclui_hoje = inicio < hoje + timedelta(days=1) and fim > hoje
    return inclui_hoje and prazo < agora and not tarefa.is_done


def _minutos(inicio: datetime, fim: datetime) -> int:
    return round((fim - inicio).total_seconds() / 60)


def minutos_reais(soma_dos_focos: int, segundos_reais: int | None) -> int | None:
    """O tempo que a conclusão registra: o MAIOR dos dois, nunca a soma.

    São duas medidas da mesma coisa. `None` se ninguém mediu nada.
    """
    segundos = min(max(soma_dos_focos, segundos_reais or 0), UM_DIA)
    return max(1, round(segundos / 60)) if segundos else None
