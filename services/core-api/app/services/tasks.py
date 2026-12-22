"""Tarefas: panorama, criar, mudar e reservar tempo (§5.7 e §5.9.5)."""

from __future__ import annotations

import logging
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from age_contracts.logs import descreve
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.tasks.local import LocalTasks
from app.core.erros import Conflito, ConteudoRecusado, NaoEncontrado
from app.ports.tasks import Task, TaskError, TaskListRef, TaskNotFound, TaskProvider
from app.repositories.tasks import (
    LOCAL_TASKS,
    ReservedBlock,
    TaskWithContext,
    counterpart_of_task,
    read_tasks,
)
from app.services.calendar_access import load_policy
from app.services.plan_store import build_plan_from_items

__all__ = ["read_tasks"]

log = logging.getLogger("core-api.tasks")


def _lista(db: AsyncSession, user_id: UUID) -> TaskProvider:
    return LocalTasks(db=db, user_id=user_id)


def mensagem_para_a_tela(exc: Exception) -> str:
    """Mensagem acionável, sem detalhe técnico (§5.9.13).

    Mesma decisão do M2, tomada depois de um erro cru do SQLAlchemy
    vazar para a resposta da API: detalhe técnico vai para o log, o
    usuário recebe linguagem que permite agir.
    """
    if isinstance(exc, TaskError):
        return exc.message
    log.warning("erro de tarefa não mapeado: %s", descreve(exc))
    return "Não consegui concluir essa operação na lista. Tente de novo."


async def _exigir(provider: TaskProvider, task_id: str) -> Task:
    try:
        return await provider.get_task(task_id)
    except TaskNotFound as exc:
        raise NaoEncontrado("not_found", "Essa tarefa não existe.") from exc


async def _reler(db: AsyncSession, user_id: UUID, task_id: str | None):
    """A tarefa com o que só o Age sabe dela: os blocos reservados."""
    entries = await read_tasks(db, user_id, include_done=True)
    entry = next((e for e in entries if e.task.id == task_id), None)
    if entry is None:
        raise NaoEncontrado("not_found", "Essa tarefa não existe.")
    return entry


# ---------------------------------------------------------------
# Listas
# ---------------------------------------------------------------
async def listas(db: AsyncSession, user_id: UUID) -> list[TaskListRef]:
    provider = LocalTasks(db=db, user_id=user_id)
    # Garante a lista nativa na primeira visita, não no registro: o
    # cadastro não deve falhar por causa de algo secundário.
    await provider.ensure_default_list()
    return await provider.list_task_lists()


async def criar_lista(
    db: AsyncSession, user_id: UUID, name: str, *, color: str | None
) -> TaskListRef:
    if not name:
        raise ConteudoRecusado("invalid_input", "Dê um nome à lista.")
    return await LocalTasks(db=db, user_id=user_id).create_task_list(name, color=color)


# ---------------------------------------------------------------
# Tarefas
# ---------------------------------------------------------------
async def criar(db: AsyncSession, user_id: UUID, tarefa: Task) -> TaskWithContext:
    """Sem `list_id`, vai para a lista padrão."""
    provider = LocalTasks(db=db, user_id=user_id)
    list_id = tarefa.list_id or (await provider.ensure_default_list()).id

    try:
        created = await provider.create_task(replace(tarefa, list_id=list_id))
    except TaskError as exc:
        raise ConteudoRecusado("invalid_input", mensagem_para_a_tela(exc)) from exc

    return await _reler(db, user_id, created.id)


async def mudar(
    db: AsyncSession, user_id: UUID, task_id: str, mudancas: dict[str, Any]
) -> TaskWithContext:
    provider = _lista(db, user_id)
    current = await _exigir(provider, task_id)
    try:
        updated = await provider.update_task(
            replace(current, **mudancas), expected_etag=current.etag
        )
    except TaskError as exc:
        raise Conflito("conflict", mensagem_para_a_tela(exc)) from exc

    return await _reler(db, user_id, updated.id)


async def concluir(
    db: AsyncSession, user_id: UUID, task_id: str
) -> tuple[Task, list[tuple[str, str]]]:
    """A tarefa feita e os eventos do par ligado, que não são tocados."""
    provider = _lista(db, user_id)
    current = await _exigir(provider, task_id)
    done = await provider.complete_task(current.list_id, task_id)
    return done, await counterpart_of_task(db, user_id, LOCAL_TASKS, task_id)


async def reabrir(db: AsyncSession, user_id: UUID, task_id: str) -> Task:
    provider = _lista(db, user_id)
    current = await _exigir(provider, task_id)
    return await provider.reopen_task(current.list_id, task_id)


async def apagar(db: AsyncSession, user_id: UUID, task_id: str) -> None:
    provider = _lista(db, user_id)
    try:
        current = await provider.get_task(task_id)
    except TaskNotFound:
        # Idempotente: apagar o que não existe não é erro (§3.3).
        return
    await provider.delete_task(current.list_id, task_id)


async def reordenar(
    db: AsyncSession, user_id: UUID, list_id: str, ordered_ids: list[str]
) -> None:
    try:
        await _lista(db, user_id).reorder(list_id, ordered_ids)
    except TaskError as exc:
        raise ConteudoRecusado("invalid_input", mensagem_para_a_tela(exc)) from exc


async def blocos_reservados(
    db: AsyncSession, user_id: UUID, task_id: str
) -> tuple[ReservedBlock, ...]:
    return (await _reler(db, user_id, task_id)).reserved


async def reservar_tempo(
    db: AsyncSession,
    user_id: UUID,
    task_id: str,
    *,
    start: datetime,
    end: datetime,
    title: str | None,
) -> UUID:
    """Reserva tempo para uma tarefa, gerando o par ligado (§5.7.1).

    É o botão **reservar tempo** de §8.1: "chama
    `POST /api/tasks/{id}/schedule`, que gera o par ligado — mesmo
    resultado de pedir no chat, sem precisar escrever".

    Duas decisões que esta função toma, e por quê:

    **Devolve um plano `proposed`, não um fato.** A tentação é escrever
    direto: a pessoa clicou, escolheu o horário, o que falta aprovar?
    Falta o que ela não viu — se o bloco colide com algo, se estoura o
    limite diário (§5.4), se cai numa janela bloqueada. `validate_plan`
    sabe isso e a UI não. Aplicar sem passar pela revisão criaria um
    segundo caminho de escrita sem `PlanDiff`, sem motivo registrado e
    fora do `plan_undo_log` — e aí o "desfazer" do produto deixaria de
    cobrir tudo.

    **O `reason` diz que foi um clique.** §5.6 exige motivo em todo
    item, e o motivo honesto aqui não é um cálculo do Scheduler: é "você
    pediu para reservar". Inventar uma justificativa de otimização que
    não houve seria pior que a frase simples.
    """
    entries = await read_tasks(db, user_id, include_done=False)
    entry = next((e for e in entries if e.task.id == task_id), None)
    if entry is None:
        raise NaoEncontrado("task_not_found", "Essa tarefa não existe na sua lista.")

    if end <= start:
        raise ConteudoRecusado(
            "invalid_window", "O fim do bloco tem de vir depois do início."
        )

    task = entry.task
    minutes = int((end - start).total_seconds() // 60)
    reason = f"você pediu para reservar {minutes}min para esta tarefa"

    # O motivo do item de tarefa cita um horário, e horário citado para
    # uma pessoa vai no fuso dela (§9.5). Sem isto o texto saía em UTC,
    # e um bloco das 21:15 aparecia como "00:15" do dia seguinte — a
    # pessoa leria que o Age marcou madrugada.
    policy = await load_policy(db, user_id)
    local_start = start.astimezone(ZoneInfo(policy.timezone))

    # Os dois itens do par, no formato que `build_item` consome. O
    # `links` cruzado é o que faz a revisão tratá-los como unidade e o
    # executor revertê-los junto (§5.7.1).
    event_draft_id = "ui-event"
    task_draft_id = "ui-task"
    raw_items = [
        {
            "id": event_draft_id,
            "op": "CREATE",
            "target": "event",
            "reason": reason,
            "links": [task_draft_id],
            "payload": {
                "title": title or task.title,
                "start": start.isoformat(),
                "end": end.isoformat(),
            },
        },
        {
            "id": task_draft_id,
            "op": "UPDATE",
            "target": "task",
            "reason": (
                f"aponta para o bloco reservado em {local_start:%d/%m às %H:%M}"
            ),
            "links": [event_draft_id],
            "payload": {"task_id": task_id, "due_at": start.isoformat()},
        },
    ]

    plan_id = await build_plan_from_items(
        db,
        user_id,
        summary=f"Reservar {minutes}min para “{task.title}”",
        raw_items=raw_items,
    )
    return plan_id


# ---------------------------------------------------------------
# Panorama para o prompt e para a UI (§5.9.5)
# ---------------------------------------------------------------
@dataclass(frozen=True)
class TaskOverview:
    """O resumo que o assistente usa para responder sem alucinar.

    Os números vêm daqui, calculados, e não do modelo. É a mesma
    decisão do `Scheduler`: o LLM não inventa tempo livre, e também não
    inventa quantas tarefas vencem.
    """

    total_open: int
    overdue: tuple[TaskWithContext, ...]
    due_soon: tuple[TaskWithContext, ...]
    without_due: tuple[TaskWithContext, ...]
    unscheduled_due_soon: tuple[TaskWithContext, ...]
    estimated_minutes_unscheduled: int

    @property
    def has_anything(self) -> bool:
        return self.total_open > 0


async def summarize_tasks(
    db: AsyncSession,
    user_id: UUID,
    *,
    horizon_days: int = 7,
    now: datetime | None = None,
) -> TaskOverview:
    reference = now or datetime.now(UTC)
    horizon = (reference + timedelta(days=horizon_days)).date()

    everything = await read_tasks(db, user_id)

    overdue = tuple(e for e in everything if e.task.is_overdue(reference))
    overdue_ids = {(e.ref_kind, e.task.id) for e in overdue}

    due_soon = tuple(
        e
        for e in everything
        if (e.ref_kind, e.task.id) not in overdue_ids
        and e.task.due_date is not None
        and e.task.due_date <= horizon
    )
    without_due = tuple(e for e in everything if e.task.due_date is None)

    # A lista que gera a pergunta "quer que eu encaixe?": vence logo e
    # não tem bloco. Inclui as atrasadas, porque elas são o caso mais
    # urgente — deixá-las fora faria o resumo omitir o pior.
    unscheduled = tuple(e for e in overdue + due_soon if not e.has_reserved_time)

    # Soma das estimativas, para responder "cabe?" (§5.9.5). Quem não
    # tem estimativa não entra: inventar uma faria o "cabe" ser um
    # palpite apresentado como conta.
    estimated = sum(
        e.task.estimated_min or 0 for e in unscheduled if e.task.estimated_min
    )

    return TaskOverview(
        total_open=len(everything),
        overdue=overdue,
        due_soon=due_soon,
        without_due=without_due,
        unscheduled_due_soon=unscheduled,
        estimated_minutes_unscheduled=estimated,
    )


def describe_overview(overview: TaskOverview) -> str:
    """Texto compacto do panorama, para o prompt (§5.9.5).

    Formato pensado para o modelo citar sem recalcular: cada linha já
    diz se tem tempo reservado, porque é a distinção que ele não tem
    como inferir.
    """
    if not overview.has_anything:
        return "Lista: nenhuma tarefa aberta."

    lines = [f"Lista: {overview.total_open} tarefas abertas."]

    if overview.overdue:
        lines.append(f"ATRASADAS ({len(overview.overdue)}):")
        for entry in overview.overdue[:10]:
            lines.append("  " + _describe_entry(entry))

    if overview.due_soon:
        lines.append(f"Vencendo em breve ({len(overview.due_soon)}):")
        for entry in overview.due_soon[:10]:
            lines.append("  " + _describe_entry(entry))

    if overview.without_due:
        lines.append(f"Sem prazo: {len(overview.without_due)}.")

    if overview.estimated_minutes_unscheduled:
        hours = overview.estimated_minutes_unscheduled / 60
        lines.append(f"Sem tempo reservado, estimativa somada: {hours:.1f}h.")

    return "\n".join(lines)


def _describe_entry(entry: TaskWithContext) -> str:
    task = entry.task
    parts = [task.title]

    if task.due_at is not None:
        parts.append(f"vence {task.due_at:%d/%m às %H:%M}")
    elif task.due_date is not None:
        parts.append(f"vence {task.due_date:%d/%m}")
    else:
        parts.append("sem prazo")

    if entry.reserved:
        total = entry.reserved_minutes / 60
        first = entry.reserved[0]
        parts.append(f"{total:.1f}h reservadas {first.start:%d/%m}")
    else:
        parts.append("SEM tempo reservado")

    if task.estimated_min:
        parts.append(f"estimativa {task.estimated_min}min")

    if task.dropped_fields:
        parts.append(f"(o provedor não guarda: {', '.join(task.dropped_fields)})")

    return " · ".join(parts)
