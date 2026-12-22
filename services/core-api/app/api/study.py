"""Rotas de estudo.

ARQUITETURA.md §5.5, §5.9.8 e §8.1. Duas superfícies, como no
calendário: a pública para o front e a interna para o worker.

A interna existe porque o Planner é regra de negócio delicada
(pré-requisitos, espaçamento, DST) e tê-la em duas versões — uma no
core-api, outra no worker — divergiria.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field

from app.core.deps import CurrentUser, DbSession
from app.core.limites import Instante, JsonPequeno
from app.services import study

log = logging.getLogger("core-api.study")
router = APIRouter(prefix="/study", tags=["study"])


# ---------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------
class TopicIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    estimated_min: int = Field(ge=5, le=600)
    prerequisites: list[Annotated[str, Field(max_length=200)]] = Field(
        default_factory=list, max_length=50
    )


class SubjectOut(BaseModel):
    id: str
    name: str
    deadline: str | None
    status: str
    total_estimated_min: int | None
    sessions_planned: int
    sessions_done: int


class ProgressOut(BaseModel):
    subject_id: UUID
    name: str
    deadline: datetime | None
    total_estimated_min: int
    total_done_min: int
    sessions_planned: int
    sessions_done: int
    sessions_skipped: int
    topics_total: int
    topics_completed: int
    completion: float
    focused_min: int


class MarkSessionIn(BaseModel):
    status: Literal["done", "skipped"]
    actual_min: int | None = Field(default=None, ge=1, le=600)
    difficulty: int | None = Field(default=None, ge=1, le=5)
    notes: str | None = Field(default=None, max_length=1000)


class PreferenceIn(BaseModel):
    key: str = Field(min_length=1, max_length=60)
    value: JsonPequeno
    confirmed: bool = False


# ---------------------------------------------------------------
# Público
# ---------------------------------------------------------------
class PlanPreviewIn(BaseModel):
    subject: str = Field(min_length=1, max_length=200)
    topics: list[TopicIn] = Field(max_length=100)
    deadline: Instante | None = None
    start_from: Instante | None = None
    include_reviews: bool = True


@router.post("/plan/preview")
async def preview_plan(
    body: PlanPreviewIn, user: CurrentUser, db: DbSession
) -> dict:
    """Simula um plano sem gravar nada.

    Existe para o painel de estudo poder mostrar "se você estudar isso,
    fica assim" antes de o usuário se comprometer.
    """
    return await study.montar_plano(
        db,
        user.id,
        subject=body.subject,
        topics=[t.model_dump() for t in body.topics],
        deadline=body.deadline.isoformat() if body.deadline else None,
        start_from=body.start_from.isoformat() if body.start_from else None,
        include_reviews=body.include_reviews,
    )


class CreateSubjectIn(BaseModel):
    """Materializa um plano de estudo nas tabelas de acompanhamento."""

    subject: str = Field(min_length=1, max_length=200)
    topics: list[TopicIn] = Field(max_length=100)
    deadline: Instante | None = None
    start_from: Instante | None = None
    include_reviews: bool = True
    syllabus: str | None = Field(default=None, max_length=20000)
    # Plano cujos eventos já foram aprovados, para ligar as sessões.
    plan_id: UUID | None = None


@router.post("/subjects", status_code=status.HTTP_201_CREATED)
async def create_subject(
    body: CreateSubjectIn, user: CurrentUser, db: DbSession
) -> dict:
    """Grava assunto, tópicos e sessões.

    Separado do `preview` de propósito: prever é barato e não deixa
    rastro; materializar cria compromisso de acompanhamento. Misturar
    os dois faria toda simulação sujar o painel de estudo.
    """
    return await study.criar_assunto(
        db,
        user.id,
        subject=body.subject,
        topics=[t.model_dump() for t in body.topics],
        deadline=body.deadline,
        start_from=body.start_from,
        include_reviews=body.include_reviews,
        syllabus=body.syllabus,
        plan_id=body.plan_id,
    )


@router.get("/subjects")
async def get_subjects(user: CurrentUser, db: DbSession) -> list[SubjectOut]:
    return [SubjectOut(**s) for s in await study.list_subjects(db, user.id)]


@router.get("/subjects/{subject_id}")
async def get_subject(
    subject_id: UUID, user: CurrentUser, db: DbSession
) -> ProgressOut:
    progress = await study.subject_progress(db, user.id, subject_id)
    if progress is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "error": {
                    "code": "subject_not_found",
                    "message": "Assunto não encontrado.",
                }
            },
        )

    return ProgressOut(
        subject_id=progress.subject_id,
        name=progress.name,
        deadline=progress.deadline,
        total_estimated_min=int(progress.total_estimated.total_seconds() // 60),
        total_done_min=int(progress.total_done.total_seconds() // 60),
        sessions_planned=progress.sessions_planned,
        sessions_done=progress.sessions_done,
        sessions_skipped=progress.sessions_skipped,
        topics_total=progress.topics_total,
        topics_completed=progress.topics_completed,
        completion=round(progress.completion, 3),
        focused_min=round(progress.focused.total_seconds() / 60),
    )


@router.get("/sessions/pending")
async def get_pending(
    user: CurrentUser,
    db: DbSession,
    limit: int = Query(default=20, ge=1, le=50),
) -> list[dict]:
    """Sessões que já passaram e não foram marcadas.

    Alimenta a marcação rápida de §8.1 — abrir o chat para dizer "fui
    à academia" é atrito demais.
    """
    return await study.pending_sessions(db, user.id, limit=limit)


@router.post("/sessions/{session_id}/mark")
async def mark(
    session_id: UUID, body: MarkSessionIn, user: CurrentUser, db: DbSession
) -> dict:
    """Registra feito ou pulado.

    Não passa por aprovação: é fato sobre o passado, não proposta
    (§5.2). O que vem depois — reagendar — é que entra no diff.
    """
    try:
        return await study.mark_session(
            db,
            user.id,
            session_id,
            status=body.status,
            actual_min=body.actual_min,
            difficulty=body.difficulty,
            notes=body.notes,
        )
    except LookupError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "error": {
                    "code": "session_not_found",
                    "message": "Sessão não encontrada.",
                }
            },
        ) from exc


@router.get("/preferences/learned")
async def get_learned(user: CurrentUser, db: DbSession) -> dict:
    return await study.learned_preferences(db, user.id, only_confirmed=False)


@router.put("/preferences/learned")
async def put_learned(
    body: PreferenceIn, user: CurrentUser, db: DbSession
) -> dict:
    await study.save_learned_preference(
        db,
        user.id,
        body.key,
        body.value,
        source="manual",
        confirmed=body.confirmed,
    )
    return {"saved": True, "key": body.key}


