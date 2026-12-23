"""Relatório do período e texto das mudanças externas (§5.9.9 e §5.10)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.erros import ConteudoRecusado, NaoEncontrado
from app.domain.pomodoro import dias_inteiros
from app.domain.routines import (
    Adherence,
    Occurrence,
    OccurrenceConflict,
    OccurrenceStatus,
    Routine,
    expand,
    find_conflicts,
    find_skip_patterns,
    format_moment,
    validar_recorrencia,
)
from app.ports.calendar import Flexibility
from app.repositories import routines as repo
from app.repositories.pomodoro import segundos_no_periodo
from app.repositories.routines import (
    ExternalChange,
    acknowledge_external_changes,
    adherence_for,
    create_routine,
    load_occurrences,
    load_routine,
    load_routines,
    mark_occurrence,
    materialize,
    pending_external_changes,
    record_external_change,
    set_routine_state,
)
from app.services.calendar_access import read_events

# Leituras e registros sem regra própria: a rota os usa como estão.
__all__ = [
    "acknowledge_external_changes",
    "adherence_for",
    "load_occurrences",
    "load_routine",
    "load_routines",
    "mark_occurrence",
    "materialize",
    "pending_external_changes",
    "record_external_change",
    "set_routine_state",
]


# ---------------------------------------------------------------
# Relatório do período (§5.9.9)
# ---------------------------------------------------------------
@dataclass(frozen=True)
class StudyTotals:
    planned: int
    done: int
    skipped: int
    planned_minutes: int
    done_minutes: int

    @property
    def completion(self) -> float:
        if self.planned_minutes == 0:
            return 0.0
        return self.done_minutes / self.planned_minutes


@dataclass(frozen=True)
class PeriodReport:
    """Planejado vs. realizado, com o padrão quando houver.

    §5.9.9: dado antes de interpretação, e interpretação só quando o
    dado sustenta. Este tipo carrega só números e padrões verificados —
    a redação é do assistente, e o system prompt proíbe elogio que o
    dado não sustenta.
    """

    period_start: datetime
    period_end: datetime
    study: StudyTotals
    routines: tuple[Adherence, ...]
    events_total: int
    patterns: tuple[str, ...]
    # O fuso viaja com o relatório para `describe_report` não precisar
    # recebê-lo de novo em cada chamador — e para ninguém esquecer de
    # passar e voltar a imprimir UTC.
    timezone_name: str = "America/Sao_Paulo"
    # Medido pelo Pomodoro, em qualquer item ou em nenhum. Não entra na
    # conta do estudo: a sessão concluída já traz o tempo dela.
    focus_minutes: int = 0

    @property
    def has_anything(self) -> bool:
        return (
            self.study.planned > 0
            or any(a.planned > 0 for a in self.routines)
            or self.events_total > 0
            or self.focus_minutes > 0
        )


async def period_report(
    db: AsyncSession,
    user_id: UUID,
    *,
    period_start: datetime,
    period_end: datetime,
    timezone_name: str = "America/Sao_Paulo",
) -> PeriodReport:
    study_row = await repo.totais_de_estudo(db, user_id, period_start, period_end)
    study = StudyTotals(
        planned=study_row[0] or 0,
        done=study_row[1] or 0,
        skipped=study_row[2] or 0,
        planned_minutes=study_row[3] or 0,
        done_minutes=study_row[4] or 0,
    )

    routines = await load_routines(db, user_id, include_ended=True)
    adherences = []
    for routine in routines:
        entry = await adherence_for(
            db,
            user_id,
            routine,
            period_start=period_start,
            period_end=period_end,
        )
        # Rotina sem nenhuma ocorrência no período não entra: linha com
        # zeros no relatório é ruído, não informação.
        if entry.planned > 0:
            adherences.append(entry)

    events_total = await repo.total_de_eventos(db, user_id, period_start, period_end)

    patterns = await _patterns_for_period(
        db,
        user_id,
        period_start=period_start,
        period_end=period_end,
        timezone_name=timezone_name,
    )

    # O foco é do dia em que começou: conta o dia inteiro, não a partir da
    # hora em que a pessoa abriu o relatório (§7.4).
    focado = await segundos_no_periodo(
        db,
        user_id,
        *dias_inteiros(period_start, period_end, ZoneInfo(timezone_name)),
    )

    return PeriodReport(
        period_start=period_start,
        period_end=period_end,
        study=study,
        routines=tuple(adherences),
        events_total=events_total,
        patterns=tuple(patterns),
        focus_minutes=round(focado / 60),
        timezone_name=timezone_name,
    )


async def _patterns_for_period(
    db: AsyncSession,
    user_id: UUID,
    *,
    period_start: datetime,
    period_end: datetime,
    timezone_name: str,
) -> list[str]:
    """Procura padrão no que foi pulado, cruzando estudo e rotina.

    Cruzar as duas fontes importa: "você pula o que é de manhã" é uma
    observação sobre a pessoa, não sobre o estudo. Olhar só as sessões
    de estudo acharia metade do padrão, ou nenhum, por falta de
    amostras.
    """
    # Sessões de estudo, como ocorrências — o detector de padrão
    # trabalha sobre a mesma forma, e assim há uma regra só.
    rows = await repo.sessoes_encerradas(db, user_id, period_start, period_end)
    pseudo = [
        Occurrence(
            routine_id=None,
            routine_title="estudo",
            start=r[0],
            end=r[1],
            status=OccurrenceStatus(r[2]),
            actual_min=r[3],
        )
        for r in rows
    ]

    occurrences = await load_occurrences(
        db, user_id, window_start=period_start, window_end=period_end
    )

    from app.domain.routines import describe_pattern

    found = find_skip_patterns([*pseudo, *occurrences], timezone_name=timezone_name)
    # No máximo dois: §5.9.12 pede resposta curta, e três observações
    # numa resposta fazem o usuário parar de ler.
    return [describe_pattern(p) for p in found[:2]]


def describe_report(report: PeriodReport) -> str:
    """Texto do relatório, em bloco monoespaçado (§5.9.12).

    Formato pensado para o modelo citar sem recalcular. Note o que NÃO
    está aqui: nenhuma frase de elogio, nenhum "parabéns". §5.9.9 é
    explícito — elogio que não corresponde ao dado destrói a confiança
    no resto.
    """
    if not report.has_anything:
        start = _local(report.period_start, report.timezone_name)
        end = _local(report.period_end, report.timezone_name)
        return f"Semana de {start:%d/%m} a {end:%d/%m}: nada planejado nem registrado."

    start = _local(report.period_start, report.timezone_name)
    end = _local(report.period_end, report.timezone_name)
    lines = [
        f"Período de {start:%d/%m} a {end:%d/%m}:",
        "",
    ]

    if report.study.planned:
        hours_done = report.study.done_minutes / 60
        hours_planned = report.study.planned_minutes / 60
        pct = round(report.study.completion * 100)
        lines.append(
            f"Estudo      {report.study.planned} sessões planejadas · "
            f"{report.study.done} feitas · {report.study.skipped} puladas"
        )
        lines.append(f"            {hours_done:.1f}h de {hours_planned:.1f}h  ({pct}%)")

    for entry in report.routines:
        label = entry.routine_title[:11].ljust(11)
        detail = f"{entry.planned} planejadas · {entry.done} feitas"
        if entry.skipped:
            detail += f" · {entry.skipped} puladas"
        if entry.moved:
            detail += f" · {entry.moved} movidas"
        lines.append(f"{label} {detail}")

    if report.events_total:
        lines.append(f"Agenda      {report.events_total} compromissos")

    if report.focus_minutes:
        lines.append(f"Foco        {report.focus_minutes / 60:.1f}h no Pomodoro")

    if report.patterns:
        lines.append("")
        for pattern in report.patterns:
            lines.append(pattern.capitalize() + ".")

    return "\n".join(lines)


def describe_changes(
    changes: list[ExternalChange],
    *,
    timezone_name: str = "America/Sao_Paulo",
) -> str:
    """O texto que abre a conversa (§5.10).

    Conflito primeiro e com o que colide nomeado — é a diferença entre
    informação e ruído.

    O fuso é parâmetro porque os horários vêm do banco em UTC, e dizer
    "terça 22:00" para um evento das 19:00 faria o usuário achar que o
    sistema está errado sobre a própria agenda dele.
    """
    if not changes:
        return ""

    lines: list[str] = []
    for change in changes:
        when = (
            format_moment(change.starts_at, timezone_name=timezone_name)
            if change.starts_at
            else "sem horário"
        )
        verb = {
            "created": "apareceu",
            "moved": "mudou de horário",
            "deleted": "foi removido",
            "updated": "foi alterado",
        }.get(change.change_kind, "mudou")

        entry = f"{verb}: '{change.title or 'sem título'}' ({when})"
        if change.conflicts_with_title:
            entry += f" — bate com '{change.conflicts_with_title}', que a gente marcou"
        lines.append(entry)

    return "\n".join(lines)


def _local(moment: datetime, timezone_name: str) -> datetime:
    from zoneinfo import ZoneInfo

    try:
        return moment.astimezone(ZoneInfo(timezone_name))
    except Exception:  # noqa: BLE001
        return moment.astimezone(ZoneInfo("America/Sao_Paulo"))


# ---------------------------------------------------------------
# A série
# ---------------------------------------------------------------
async def exigir(db: AsyncSession, user_id: UUID, routine_id: UUID) -> Routine:
    routine = await load_routine(db, user_id, routine_id)
    if routine is None:
        raise NaoEncontrado("not_found", "Essa rotina não existe.")
    return routine


async def prever(
    db: AsyncSession,
    user_id: UUID,
    *,
    title: str,
    rrule: str,
    duration_min: int,
    started_at: datetime,
    flexibility: str,
    target_per_week: int | None,
) -> tuple[list[Occurrence], list[OccurrenceConflict]]:
    """Mostra o que a série geraria, sem criar nada.

    É o passo de §5.9.4 em que o assistente diz "seg/qua/sex às 19h é o
    que colide menos — só 2 conflitos no mês". O número vem daqui, não
    do modelo.
    """
    try:
        probe = Routine(
            id=None,
            title=title,
            rrule=rrule,
            duration=timedelta(minutes=duration_min),
            started_at=started_at,
            flexibility=Flexibility(flexibility),
            target_per_week=target_per_week,
        )
        validar_recorrencia(rrule, started_at)
        window_end = started_at + timedelta(days=28)
        occurrences = expand(
            probe,
            window_start=started_at,
            window_end=window_end,
        )
    except ValueError as exc:
        raise ConteudoRecusado("invalid_input", str(exc)) from exc

    events = await read_events(db, user_id, started_at, window_end)
    clashes = find_conflicts(occurrences, events)
    return occurrences, clashes


async def criar(
    db: AsyncSession,
    user_id: UUID,
    *,
    title: str,
    rrule: str,
    duration_min: int,
    started_at: datetime,
    flexibility: str,
    target_per_week: int | None,
    category: str | None,
    materialize_days: int,
) -> Routine:
    try:
        routine_id = await create_routine(
            db,
            user_id,
            title=title,
            rrule=rrule,
            duration_min=duration_min,
            started_at=started_at,
            flexibility=flexibility,
            target_per_week=target_per_week,
            category=category,
        )
    except ValueError as exc:
        raise ConteudoRecusado("invalid_input", str(exc)) from exc

    routine = await load_routine(db, user_id, routine_id)
    assert routine is not None

    if materialize_days:
        await materialize(
            db,
            user_id,
            routine,
            window_start=started_at,
            window_end=started_at + timedelta(days=materialize_days),
        )
    return routine
