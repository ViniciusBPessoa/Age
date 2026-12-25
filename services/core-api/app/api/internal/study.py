"""O estudo, para o worker."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from app.api.internal.auth import WorkerUser
from app.core.db import user_session
from app.core.limites import Id, JsonPequeno, MapaPequeno
from app.services import provas, study

# ---------------------------------------------------------------
# Interno: o worker chama por aqui
# ---------------------------------------------------------------
internal = APIRouter(prefix="/internal/study", tags=["internal"])


class InternalPlanIn(BaseModel):
    subject: str = Field(max_length=200)
    topics: list[MapaPequeno] = Field(max_length=100)
    deadline: str | None = Field(default=None, max_length=40)
    start_from: str | None = Field(default=None, max_length=40)
    include_reviews: bool = True


@internal.post("/plan")
async def internal_plan(body: InternalPlanIn, user_id: WorkerUser) -> dict:
    async with user_session(user_id) as db:
        return await study.montar_plano(
            db,
            user_id,
            subject=body.subject,
            topics=body.topics,
            deadline=body.deadline,
            start_from=body.start_from,
            include_reviews=body.include_reviews,
        )


@internal.get("/progress")
async def internal_progress(
    user_id: WorkerUser, subject: str | None = Query(default=None, max_length=200)
) -> dict:
    async with user_session(user_id) as db:
        subjects = await study.list_subjects(db, user_id)

        if subject:
            lowered = subject.lower()
            subjects = [
                s for s in subjects if lowered in s["name"].lower()
            ]

        enriched = []
        for item in subjects:
            progress = await study.subject_progress(
                db, user_id, UUID(item["id"])
            )
            if progress is None:
                continue
            enriched.append(
                {
                    **item,
                    "sessions_skipped": progress.sessions_skipped,
                    "topics_completed": progress.topics_completed,
                    "topics_total": progress.topics_total,
                    "done_min": int(
                        progress.total_done.total_seconds() // 60
                    ),
                }
            )

        pending = await study.pending_sessions(db, user_id, limit=10)
        return {"subjects": enriched, "pending_sessions": pending}


@internal.get("/exams")
async def internal_exams(user_id: WorkerUser) -> dict:
    async with user_session(user_id) as db:
        return {
            "exams": [
                {
                    "event_id": p.prova.evento,
                    "subject": p.prova.assunto,
                    "start": p.prova.inicio.isoformat(),
                    "all_day": p.prova.dia_inteiro,
                    "weight": p.prova.peso,
                    "days_left": p.dias,
                    "why_this_position": p.motivo,
                }
                for p in await provas.listar(db, user_id)
            ]
        }


class InternalMarkIn(BaseModel):
    session_id: Id
    status: Literal["done", "skipped"]
    actual_min: int | None = None
    difficulty: int | None = None


@internal.post("/mark")
async def internal_mark(body: InternalMarkIn, user_id: WorkerUser) -> dict:
    async with user_session(user_id) as db:
        try:
            return await study.mark_session(
                db,
                user_id,
                UUID(body.session_id),
                status=body.status,
                actual_min=body.actual_min,
                difficulty=body.difficulty,
            )
        except (LookupError, ValueError) as exc:
            return {"error": str(exc)}


class InternalPrefIn(BaseModel):
    key: str = Field(max_length=60)
    value: JsonPequeno
    confirmed: bool = False


@internal.post("/preference")
async def internal_preference(
    body: InternalPrefIn, user_id: WorkerUser
) -> dict:
    async with user_session(user_id) as db:
        await study.save_learned_preference(
            db,
            user_id,
            body.key,
            body.value,
            source="chat",
            confirmed=body.confirmed,
        )
        return {"saved": True}
