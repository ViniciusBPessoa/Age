"""As rotinas, para o worker."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field

from app.api.internal.auth import WorkerUser
from app.api.routines import MarkOccurrenceIn, _adherence_out
from app.core.db import user_session
from app.core.limites import Id, Instante
from app.services.calendar_access import load_policy
from app.services.routine_store import (
    adherence_for,
    describe_changes,
    describe_report,
    load_routine,
    load_routines,
    mark_occurrence,
    pending_external_changes,
    period_report,
    record_external_change,
)

# ---------------------------------------------------------------
# Superfície interna
# ---------------------------------------------------------------
internal = APIRouter(prefix="/internal/routines", tags=["internal"])


@internal.get("/list")
async def internal_list(user_id: WorkerUser) -> dict:
    async with user_session(user_id) as db:
        from app.domain.routines import next_occurrence

        now = datetime.now(UTC)
        out = []
        for routine in await load_routines(db, user_id):
            try:
                nxt = next_occurrence(routine, after=now)
            except ValueError:
                nxt = None
            out.append(
                {
                    "id": routine.id,
                    "title": routine.title,
                    "rrule": routine.rrule,
                    "duration_min": routine.duration_min,
                    "flexibility": routine.flexibility.value,
                    "target_per_week": routine.target_per_week,
                    "is_active": routine.is_active,
                    "paused": routine.paused_at is not None,
                    "next_occurrence": nxt.start.isoformat() if nxt else None,
                }
            )
        return {"routines": out}


@internal.get("/adherence")
async def internal_adherence(
    user_id: WorkerUser,
    days: Annotated[int, Query(ge=7, le=366)] = 28,
) -> dict:
    async with user_session(user_id) as db:
        now = datetime.now(UTC)
        out = []
        for routine in await load_routines(db, user_id):
            entry = await adherence_for(
                db,
                user_id,
                routine,
                period_start=now - timedelta(days=days),
                period_end=now + timedelta(days=1),
            )
            if entry.planned:
                out.append(_adherence_out(entry).model_dump())
        return {"adherence": out}


@internal.get("/report")
async def internal_report(
    user_id: WorkerUser,
    days: Annotated[int, Query(ge=1, le=366)] = 7,
) -> dict:
    """O relatório que o assistente cita (§5.9.9).

    Os números e o padrão vêm calculados. O modelo redige, e o system
    prompt proíbe elogio que o dado não sustenta.
    """
    async with user_session(user_id) as db:
        now = datetime.now(UTC)
        policy = await load_policy(db, user_id)
        data = await period_report(
            db,
            user_id,
            period_start=now - timedelta(days=days),
            period_end=now,
            timezone_name=policy.timezone,
        )
        return {
            "study": {
                "planned": data.study.planned,
                "done": data.study.done,
                "skipped": data.study.skipped,
                "planned_minutes": data.study.planned_minutes,
                "done_minutes": data.study.done_minutes,
                "completion": round(data.study.completion, 3),
            },
            "routines": [_adherence_out(a).model_dump() for a in data.routines],
            "events_total": data.events_total,
            "patterns": list(data.patterns),
            "summary_text": describe_report(data),
        }


@internal.get("/external-changes")
async def internal_external_changes(user_id: WorkerUser) -> dict:
    """O que mudou fora do Age e ainda não foi reconhecido (§5.10).

    O worker lê para montar a abertura da conversa. Reconhecer é da
    rota pública, chamada pelo front: marcar como visto aqui faria a
    mudança ser "reconhecida" sem o usuário ter lido nada.
    """
    async with user_session(user_id) as db:
        pending = await pending_external_changes(db, user_id)
        policy = await load_policy(db, user_id)
        return {
            "count": len(pending),
            "conflict_count": sum(1 for c in pending if c.is_conflict),
            "summary_text": describe_changes(
                pending, timezone_name=policy.timezone
            ),
        }


@internal.post("/{routine_id}/mark")
async def internal_mark(
    routine_id: UUID, payload: MarkOccurrenceIn, user_id: WorkerUser
) -> dict:
    """Registro de fato pelo chat (§5.2).

    Esta é a única rota de ESCRITA na superfície interna de todo o
    projeto, e a exceção é justificada: registrar que algo aconteceu no
    passado não é mudança de agenda, não precisa de aprovação, e tratar
    como proposta forçaria o usuário a "aprovar" que faltou à academia.

    Quem escreve continua sendo o core-api — o worker chama a rota, não
    o banco. O GRANT dele em `core` segue sendo só SELECT.
    """
    if payload.status == "moved" and payload.moved_to is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "Para marcar como movida, diga para quando — senão não "
                "há como distinguir de pulada."
            ),
        )

    async with user_session(user_id) as db:
        ok = await mark_occurrence(
            db,
            user_id,
            routine_id=routine_id,
            scheduled_start=payload.scheduled_start,
            status=payload.status,
            actual_min=payload.actual_min,
            notes=payload.notes,
            moved_to=payload.moved_to,
        )
        if not ok:
            return {
                "error": (
                    "não encontrei essa ocorrência; talvez ela ainda não "
                    "tenha sido materializada"
                )
            }

        routine = await load_routine(db, user_id, routine_id)
        if routine is None:
            return {"status": payload.status}

        now = datetime.now(UTC)
        entry = await adherence_for(
            db,
            user_id,
            routine,
            period_start=now - timedelta(days=28),
            period_end=now + timedelta(days=28),
        )
        return {
            "status": payload.status,
            "routine_title": routine.title,
            "adherence": _adherence_out(entry).model_dump(),
        }


class ExternalChangeIn(BaseModel):
    change_kind: Literal["created", "moved", "deleted", "updated"]
    title: str | None = Field(default=None, max_length=300)
    starts_at: Instante | None = None
    ends_at: Instante | None = None
    event_ref_kind: str | None = Field(default=None, max_length=30)
    event_ref_id: Id | None = None


@internal.post("/external-change")
async def internal_record_change(
    payload: ExternalChangeIn, user_id: WorkerUser
) -> dict:
    """O worker reporta; o core-api decide o que conta como conflito.

    O sync roda no worker (§3.4), mas a regra de "isso colide com algo
    que o Age marcou" fica aqui. Tê-la nos dois lugares é como ela
    passaria a divergir — e o worker nem tem GRANT de escrita em
    `core`.
    """
    async with user_session(user_id) as db:
        change_id = await record_external_change(
            db,
            user_id,
            change_kind=payload.change_kind,
            title=payload.title,
            starts_at=payload.starts_at,
            ends_at=payload.ends_at,
            event_ref_kind=payload.event_ref_kind,
            event_ref_id=payload.event_ref_id,
        )
        return {"id": str(change_id) if change_id else None}
