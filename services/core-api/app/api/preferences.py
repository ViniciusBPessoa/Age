"""Preferências do usuário.

ARQUITETURA.md §6.1. A maioria dos campos só passa a ser usada no M2
(agendamento) e M4 (destino), mas a rota existe desde já porque o
onboarding precisa gravar fuso e destino padrão.
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.core.deps import CurrentUser, DbSession
from app.core.limites import JsonPequeno, MapaPequeno
from app.services import preferences

router = APIRouter(prefix="/preferences", tags=["preferences"])


class PreferencesOut(BaseModel):
    working_hours: dict | None
    blocked_windows: dict | None
    # Lista de faixas, não mapa por dia: a preferência de horário é a
    # mesma em qualquer dia. `working_hours` é por dia porque sábado
    # costuma ser diferente de segunda.
    preferred_study_times: list | None
    session_min: int
    session_max: int
    break_min: int
    max_hours_per_day: int
    buffer_min: int
    autonomy_level: str
    spaced_repetition_enabled: bool
    default_target: str
    private_mode: bool
    # Já com o teto da instância aplicado: o front lê isto como "mostro
    # dinheiro?" e não precisa conhecer as duas camadas. Por isso NÃO
    # vem do `model_validate` direto — ver `services/preferences.py`.
    show_cost_usd: bool


class PreferencesIn(BaseModel):
    working_hours: MapaPequeno | None = None
    blocked_windows: MapaPequeno | None = None
    preferred_study_times: list[JsonPequeno] | None = Field(
        default=None, max_length=50
    )
    session_min: int | None = Field(default=None, ge=15, le=180)
    session_max: int | None = Field(default=None, ge=15, le=300)
    break_min: int | None = Field(default=None, ge=0, le=60)
    max_hours_per_day: int | None = Field(default=None, ge=1, le=16)
    buffer_min: int | None = Field(default=None, ge=0, le=120)
    autonomy_level: Literal["propose", "auto_create", "auto_all"] | None = None
    spaced_repetition_enabled: bool | None = None
    default_target: Literal["event", "task", "both", "ask"] | None = None
    private_mode: bool | None = None
    show_cost_usd: bool | None = None


def _saida(row, mostra_custo: bool) -> PreferencesOut:
    out = PreferencesOut.model_validate(row, from_attributes=True)
    return out.model_copy(update={"show_cost_usd": mostra_custo})


@router.get("")
async def get_preferences(user: CurrentUser, db: DbSession) -> PreferencesOut:
    return _saida(*await preferences.ler(db, user.id))


@router.put("")
async def update_preferences(
    body: PreferencesIn, user: CurrentUser, db: DbSession
) -> PreferencesOut:
    campos = body.model_dump(exclude_none=True)
    return _saida(*await preferences.alterar(db, user.id, campos))
