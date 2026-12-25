"""Compromisso que se repete, aberto em um por dia (§5.5.1).

A regra guardada sozinha não aparece na agenda, não bloqueia horário e não
chega ao aplicativo de foco: todos leem compromissos. Por isso a série é
aberta ao entrar, e cada aula pode ser movida ou cancelada sem mexer nas
outras.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import datetime, timedelta

from app.domain.routines import Routine, expand
from app.ports.calendar import BusyInterval, Event, Flexibility, Serie

# Uma aula por dia útil durante um ano letivo dá perto de 200.
SERIE_MAXIMA = 400
# Regra sem fim vai até aqui: ninguém sabe a própria grade daqui a dois anos.
HORIZONTE = timedelta(days=366)
# Quantos choques cabem na mensagem antes de virar "e mais N".
_CITADOS = 3


def abrir_serie(regra: str, inicio: datetime, fim: datetime) -> list[BusyInterval]:
    """Cada ocorrência. `inicio` no fuso da pessoa, para "8h" ser sempre 8h."""
    achadas = expand(
        Routine(
            id=None,
            title="série",
            rrule=regra,
            duration=fim - inicio,
            started_at=inicio,
        ),
        window_start=inicio,
        window_end=inicio + HORIZONTE,
        limit=SERIE_MAXIMA + 1,
    )
    if not achadas:
        raise ValueError("a repetição não tem nenhuma data")
    if len(achadas) > SERIE_MAXIMA:
        raise ValueError(f"a repetição passa de {SERIE_MAXIMA} compromissos")
    return [BusyInterval(start=o.start, end=o.end) for o in achadas]


def resumo(vezes: Sequence[BusyInterval]) -> Serie:
    """O que o cartão mostra: quantas, em que dias, até quando."""
    return Serie(
        vezes=len(vezes),
        ate=vezes[-1].start,
        dias=tuple(sorted({v.start.weekday() for v in vezes})),
    )


def choques(
    vezes: Iterable[BusyInterval], eventos: Sequence[Event]
) -> tuple[str, bool] | None:
    """Com o que a série bate: a frase, e se algo ali é intocável.

    Um aviso só, com as primeiras datas. Trinta linhas iguais, uma por
    semana, ninguém lê.
    """
    achados: list[tuple[BusyInterval, Event]] = []
    for vez in vezes:
        bate = next(
            (
                e
                for e in eventos
                if e.ocupa and e.start < vez.end and vez.start < e.end
            ),
            None,
        )
        if bate is not None:
            achados.append((vez, bate))
    if not achados:
        return None

    citados = ", ".join(
        f"{vez.start:%d/%m} com '{e.title}'" for vez, e in achados[:_CITADOS]
    )
    resto = len(achados) - _CITADOS
    if resto > 0:
        citados += f" e mais {resto}"
    return (
        f"Choca em {len(achados)} data(s): {citados}.",
        any(e.flexibility == Flexibility.FIXED for _, e in achados),
    )
