"""As tarefas, para o worker. Só leitura (§3.4)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query

from app.api.internal.auth import WorkerUser
from app.api.tasks import _provider
from app.core.db import user_session
from app.core.limites import Dia
from app.services.task_store import (
    describe_overview,
    read_tasks,
    summarize_tasks,
)

# ---------------------------------------------------------------
# Superfície interna — o worker LÊ, nunca escreve (§3.4)
# ---------------------------------------------------------------
internal = APIRouter(prefix="/internal/tasks", tags=["internal"])


@internal.get("/overview")
async def internal_overview(
    user_id: WorkerUser,
    horizon_days: Annotated[int, Query(ge=1, le=366)] = 7,
) -> dict:
    """Panorama para o prompt (§5.9.5).

    O worker chama isto em vez de consultar o banco direto: a regra de
    "qual tarefa tem tempo reservado" é uma só, e tê-la em dois lugares
    divergiria — a mesma razão pela qual o Planner é chamado por rota
    interna e não reimplementado no worker.
    """
    async with user_session(user_id) as db:
        data = await summarize_tasks(db, user_id, horizon_days=horizon_days)
        return {
            "total_open": data.total_open,
            "overdue_count": len(data.overdue),
            "due_soon_count": len(data.due_soon),
            "without_due_count": len(data.without_due),
            "unscheduled": [
                {
                    "id": e.task.id,
                    "ref_kind": e.ref_kind,
                    "title": e.task.title,
                    "due_date": (
                        e.task.due_date.isoformat() if e.task.due_date else None
                    ),
                    "due_at": (e.task.due_at.isoformat() if e.task.due_at else None),
                    "estimated_min": e.task.estimated_min,
                    "priority": (e.task.priority.value if e.task.priority else None),
                }
                for e in data.unscheduled_due_soon
            ],
            "estimated_minutes_unscheduled": (data.estimated_minutes_unscheduled),
            "summary_text": describe_overview(data),
        }


@internal.get("/list")
async def internal_list(
    user_id: WorkerUser,
    include_done: Annotated[bool, Query()] = False,
    due_before: Annotated[Dia | None, Query()] = None,
) -> dict:
    async with user_session(user_id) as db:
        entries = await read_tasks(
            db, user_id, include_done=include_done, due_before=due_before
        )
        return {
            "tasks": [
                {
                    "id": e.task.id,
                    "ref_kind": e.ref_kind,
                    "list_id": e.task.list_id,
                    "title": e.task.title,
                    "status": e.task.status.value,
                    "due_date": (
                        e.task.due_date.isoformat() if e.task.due_date else None
                    ),
                    "due_at": (e.task.due_at.isoformat() if e.task.due_at else None),
                    "estimated_min": e.task.estimated_min,
                    "priority": (e.task.priority.value if e.task.priority else None),
                    "labels": list(e.task.labels),
                    "has_reserved_time": e.has_reserved_time,
                    "reserved_minutes": e.reserved_minutes,
                    "dropped_fields": list(e.task.dropped_fields),
                }
                for e in entries
            ]
        }


@internal.get("/lists")
async def internal_lists(user_id: WorkerUser) -> dict:
    """Listas disponíveis e qual é destino de escrita (§5.2)."""
    async with user_session(user_id) as db:
        provider = _provider(db, user_id)
        await provider.ensure_default_list()
        entries = await provider.list_task_lists()
        return {
            "lists": [
                {
                    "id": e.id,
                    "name": e.name,
                    "is_default": e.is_default,
                    "writable": e.writable,
                }
                for e in entries
            ]
        }
