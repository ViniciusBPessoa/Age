"""Rotas de lembrete (§5.12)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, status
from pydantic import BaseModel, Field

from app.core.config import get_settings
from app.core.deps import CurrentUser, DbSession
from app.core.rate_limit import enforce
from app.services import lembretes

router = APIRouter(prefix="/reminders", tags=["reminders"])


class ReminderDevice(BaseModel):
    id: UUID
    label: str | None
    created_at: datetime
    # Para a tela saber qual da lista é o próprio aparelho.
    endpoint_hash: str


class ReminderSettings(BaseModel):
    # `null`: desligado.
    minutes: int | None
    public_key: str
    devices: list[ReminderDevice]


class ReminderIn(BaseModel):
    minutes: Literal[5, 10, 15, 30, 60, 120, 1440] | None


class DeviceIn(BaseModel):
    endpoint: str = Field(min_length=1, max_length=2000)
    p256dh: str = Field(min_length=1, max_length=200)
    auth: str = Field(min_length=1, max_length=100)
    label: str | None = Field(default=None, max_length=80)


class TestOut(BaseModel):
    delivered: int


async def _situacao(db: DbSession, user_id: UUID) -> ReminderSettings:
    s = await lembretes.ver(db, user_id)
    return ReminderSettings(
        minutes=s.minutos,
        public_key=s.chave_publica,
        devices=[
            ReminderDevice(
                id=a.id,
                label=a.label,
                created_at=a.created_at,
                endpoint_hash=a.endpoint_hash,
            )
            for a in s.aparelhos
        ],
    )


@router.get("")
async def get_reminders(user: CurrentUser, db: DbSession) -> ReminderSettings:
    return await _situacao(db, user.id)


@router.put("")
async def set_reminders(
    body: ReminderIn, user: CurrentUser, db: DbSession
) -> ReminderSettings:
    await lembretes.definir(db, user.id, body.minutes)
    return await _situacao(db, user.id)


@router.post("/devices", status_code=status.HTTP_201_CREATED)
async def add_device(
    body: DeviceIn, user: CurrentUser, db: DbSession
) -> ReminderSettings:
    await lembretes.ligar_aparelho(
        db,
        user.id,
        sessao=user.session_id,
        endpoint=body.endpoint,
        p256dh=body.p256dh,
        auth=body.auth,
        rotulo=body.label,
    )
    return await _situacao(db, user.id)


@router.delete("/devices/{device_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_device(device_id: UUID, user: CurrentUser, db: DbSession) -> None:
    await lembretes.tirar_aparelho(db, user.id, device_id)


@router.post("/test")
async def send_test(user: CurrentUser, db: DbSession) -> TestOut:
    await enforce(
        "push-test",
        str(user.id),
        get_settings().rate_limit_push_test_per_user,
        "Muitos testes seguidos. Espere um pouco.",
    )
    return TestOut(delivered=await lembretes.testar(db, user.id))
