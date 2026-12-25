"""Rotas de prova (§5.11)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, status
from pydantic import BaseModel, Field, StringConstraints

from app.core.deps import CurrentUser, DbSession
from app.core.limites import Instante
from app.services import provas

router = APIRouter(prefix="/study/exams", tags=["study"])

Materia = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
]


class ExamOut(BaseModel):
    id: UUID
    event_id: str
    subject: str
    title: str
    start: datetime
    end: datetime
    all_day: bool
    weight: float | None
    location: str | None
    days_left: int
    estimated_min: int
    done_min: int
    # Por que está nesta posição, em palavras.
    reason: str


class ExamIn(BaseModel):
    subject: Materia
    start: Instante
    end: Instante
    all_day: bool = False
    weight: float | None = Field(default=None, gt=0, le=100)
    location: str | None = Field(default=None, max_length=300)


class ExamPatch(BaseModel):
    subject: Materia | None = None
    start: Instante | None = None
    end: Instante | None = None
    all_day: bool | None = None
    # Nulo explícito tira o peso; ausente mantém.
    weight: float | None = Field(default=None, gt=0, le=100)
    location: str | None = Field(default=None, max_length=300)


def _out(p: provas.ProvaNaOrdem) -> ExamOut:
    return ExamOut(
        id=p.prova.id,
        event_id=p.prova.evento,
        subject=p.prova.assunto,
        title=p.prova.titulo,
        start=p.prova.inicio,
        end=p.prova.fim,
        all_day=p.prova.dia_inteiro,
        weight=p.prova.peso,
        location=p.prova.local,
        days_left=p.dias,
        estimated_min=p.prova.estimado_min,
        done_min=p.prova.estudado_min,
        reason=p.motivo,
    )


@router.get("")
async def list_exams(user: CurrentUser, db: DbSession) -> list[ExamOut]:
    """As que vêm, da que mais pede estudo para a que menos pede."""
    return [_out(p) for p in await provas.listar(db, user.id)]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_exam(body: ExamIn, user: CurrentUser, db: DbSession) -> ExamOut:
    return _out(await provas.criar(db, user.id, **body.model_dump()))


@router.patch("/{exam_id}")
async def update_exam(
    exam_id: UUID, body: ExamPatch, user: CurrentUser, db: DbSession
) -> ExamOut:
    mudancas = body.model_dump(exclude_none=True)
    if "weight" in body.model_fields_set:
        mudancas["weight"] = body.weight
    return _out(await provas.editar(db, user.id, exam_id, mudancas))


@router.delete("/{exam_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_exam(exam_id: UUID, user: CurrentUser, db: DbSession) -> None:
    await provas.apagar(db, user.id, exam_id)
