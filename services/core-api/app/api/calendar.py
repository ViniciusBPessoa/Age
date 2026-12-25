"""Rotas de agenda.

ARQUITETURA.md §7. Duas superfícies:

- **pública** (`/api/v1/calendar/*`) — o front, autenticado por JWT de
  usuário.
- **interna** (`/internal/calendar/*`) — o ai-worker, autenticado por
  JWT de serviço. Fora do ingress (§7.3).

A interna existe porque o worker lê agenda mas não é dono dela (§3.4).
Duplicar o Scheduler lá seria pior: regra delicada em duas versões
diverge.
"""

from __future__ import annotations

import logging
from datetime import date, datetime
from typing import Literal

from fastapi import APIRouter, Query, status
from pydantic import BaseModel, Field

from app.core.deps import CurrentUser, DbSession
from app.core.limites import Id, Instante
from app.ports.calendar import Event, Flexibility
from app.services import calendar

log = logging.getLogger("core-api.calendar")
# Os nomes de `EVENT_COLORS`, como tipo: a validação acontece no
# Pydantic (422 com a lista de nomes aceitos) e no banco (CHECK da
# migration 0015), nunca só num dos dois.
EventColor = Literal[
    "tomate",
    "tangerina",
    "banana",
    "salvia",
    "manjericao",
    "pavao",
    "mirtilo",
    "lavanda",
    "uva",
    "flamingo",
    "grafite",
]

router = APIRouter(prefix="/calendar", tags=["calendar"])


# ---------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------
class ExternalOut(BaseModel):
    """De onde veio. Com isto preenchido, o compromisso não se edita aqui."""

    provider: str
    calendar: str
    busy: bool
    link: str | None = None


class EventOut(BaseModel):
    id: str
    calendar_id: str
    title: str
    start: datetime
    end: datetime
    all_day: bool
    description: str | None = None
    location: str | None = None
    recurrence: str | None = None
    flexibility: str
    created_by_age: bool
    etag: str | None = None
    # Cor de categoria (um nome de `EVENT_COLORS`), ou nenhuma.
    color: str | None = None
    # A série a que pertence, se ele se repete (§5.5.1).
    series_id: str | None = None
    external: ExternalOut | None = None


class EventList(BaseModel):
    events: list[EventOut]
    count: int
    # `false`: parte do período ainda não foi lida do Google. A tela avisa, em
    # vez de mostrar como livre o que ninguém conferiu.
    external_ready: bool = True


class CalendarOut(BaseModel):
    id: str
    name: str
    timezone: str
    is_primary: bool
    writable: bool
    color: str | None = None


class CreateEventIn(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    start: Instante
    end: Instante
    calendar_id: Id | None = None
    description: str | None = Field(default=None, max_length=5000)
    location: str | None = Field(default=None, max_length=300)
    all_day: bool = False
    recurrence: str | None = Field(default=None, max_length=500)
    flexibility: Literal["fixed", "semi_flexible", "flexible"] | None = None
    color: EventColor | None = None


class UpdateEventIn(BaseModel):
    """Campos editáveis de um evento local.

    Todos opcionais: um PATCH que muda só o título não deve exigir que
    o cliente reenvie start, end e o resto — reenviar tudo é como se
    perde campo numa tela que ainda não os mostra.
    """

    title: str | None = Field(default=None, min_length=1, max_length=300)
    start: Instante | None = None
    end: Instante | None = None
    description: str | None = Field(default=None, max_length=5000)
    location: str | None = Field(default=None, max_length=300)
    all_day: bool | None = None
    flexibility: Literal["fixed", "semi_flexible", "flexible"] | None = None
    # `null` explícito TIRA a cor; ausente mantém. A diferença é lida em
    # `model_fields_set`, porque os dois chegam como `None`.
    color: EventColor | None = None


class UpdateFlexibilityIn(BaseModel):
    flexibility: Literal["fixed", "semi_flexible", "flexible"]


class DayLoadOut(BaseModel):
    day: date
    busy_hours: float
    event_count: int
    over_limit: bool


class WorkloadOut(BaseModel):
    days: list[DayLoadOut]
    max_hours_per_day: float


class SlotOut(BaseModel):
    start: datetime
    end: datetime
    score: float
    reasons: list[str]


class SlotList(BaseModel):
    slots: list[SlotOut]
    count: int
    hint: str | None = None


# ---------------------------------------------------------------
def _to_out(event: Event) -> EventOut:
    return EventOut(
        id=event.id or "",
        calendar_id=event.calendar_id,
        title=event.title,
        start=event.start,
        end=event.end,
        all_day=event.all_day,
        description=event.description,
        location=event.location,
        recurrence=event.recurrence,
        flexibility=event.flexibility.value,
        created_by_age=event.source == "age",
        etag=event.etag,
        color=event.color,
        series_id=event.recurring_event_id,
        external=ExternalOut(
            provider=event.externo.provedor,
            calendar=event.externo.agenda,
            busy=event.externo.ocupa,
            link=event.externo.link,
        )
        if event.externo
        else None,
    )


# ---------------------------------------------------------------
# Público
# ---------------------------------------------------------------
@router.get("/calendars")
async def list_calendars(
    user: CurrentUser, db: DbSession
) -> list[CalendarOut]:
    """Calendários do usuário.

    Cria o nativo no primeiro acesso: `LocalCalendar` é o default de
    conta nova (§3.2.1), e criar aqui em vez de no registro evita que o
    cadastro falhe por algo secundário.
    """
    refs = await calendar.calendarios(db, user.id)
    return [
        CalendarOut(
            id=r.id,
            name=r.name,
            timezone=r.timezone,
            is_primary=r.is_primary,
            writable=r.writable,
            color=r.color,
        )
        for r in refs
    ]


@router.get("/events")
async def list_events(
    user: CurrentUser,
    db: DbSession,
    start: Instante = Query(...),
    end: Instante = Query(...),
) -> EventList:
    events = await calendar.eventos(db, user.id, start, end)
    return EventList(
        events=[_to_out(e) for e in events],
        count=len(events),
        external_ready=await calendar.periodo_externo_lido(db, user.id, start, end),
    )


@router.get("/events/search")
async def search_events(
    user: CurrentUser,
    db: DbSession,
    q: str = Query(min_length=2, max_length=100),
    limit: int = Query(default=8, ge=1, le=20),
) -> EventList:
    """Eventos pelo título, em qualquer data (a paleta de busca)."""
    achados = await calendar.procurar(db, user.id, q, limit)
    return EventList(events=[_to_out(e) for e in achados], count=len(achados))


@router.post("/events", status_code=status.HTTP_201_CREATED)
async def create_event(
    body: CreateEventIn, user: CurrentUser, db: DbSession
) -> EventOut:
    """Criação direta, sem passar pelo chat.

    Existe porque abrir o chat para marcar dentista quinta 15h é atrito
    desnecessário — e porque a timeline precisa de edição manual.
    """
    created = await calendar.criar_evento(db, user.id, **body.model_dump())
    return _to_out(created)


@router.patch("/events/{event_id}/flexibility")
async def set_flexibility(
    event_id: Id,
    body: UpdateFlexibilityIn,
    user: CurrentUser,
    db: DbSession,
) -> EventOut:
    """Fixar ou soltar um evento.

    O usuário sempre pode corrigir a heurística: é o cadeado da
    timeline (§8.1).
    """

    row = await calendar.fixar_ou_soltar(db, user.id, event_id, body.flexibility)
    return EventOut(
        id=str(row[0]),
        calendar_id=str(row[1]),
        title=row[2],
        start=row[3],
        end=row[4],
        all_day=row[5],
        description=row[6],
        location=row[7],
        recurrence=row[8],
        flexibility=row[9],
        created_by_age=row[10],
        etag=str(row[11]),
    )


@router.patch("/events/{event_id}", response_model=EventOut)
async def update_event(
    event_id: Id, body: UpdateEventIn, user: CurrentUser, db: DbSession
) -> EventOut:
    """Edita um evento local, direto, sem passar por proposta."""
    # Ausente ou nulo mantém o valor; só a cor aceita nulo, que a tira.
    mudancas: dict = body.model_dump(exclude_none=True)
    if "flexibility" in mudancas:
        mudancas["flexibility"] = Flexibility(mudancas["flexibility"])
    if "color" in body.model_fields_set:
        mudancas["color"] = body.color
    atualizado = await calendar.editar_evento(db, user.id, event_id, mudancas)
    return _to_out(atualizado)


@router.delete("/events/{event_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_event(
    event_id: Id,
    user: CurrentUser,
    db: DbSession,
    scope: Literal["este", "seguintes", "todos"] = Query(default="este"),
) -> None:
    """Num compromisso que se repete, `scope` diz até onde apagar."""
    await calendar.apagar_evento(db, user.id, event_id, alcance=scope)


@router.post("/events/{event_id}/restore", status_code=status.HTTP_204_NO_CONTENT)
async def restore_event(event_id: Id, user: CurrentUser, db: DbSession) -> None:
    """Desfaz a última remoção deste compromisso."""
    await calendar.restaurar_evento(db, user.id, event_id)


@router.get("/free-slots")
async def get_free_slots(
    user: CurrentUser,
    db: DbSession,
    start: Instante = Query(...),
    end: Instante = Query(...),
    duration_min: int = Query(..., ge=5, le=600),
    deadline: Instante | None = Query(default=None),
    count: int = Query(default=10, ge=1, le=50),
) -> SlotList:
    """Horários livres, calculados deterministicamente (§5.3).

    Exposto no público porque a UI também precisa: o botão "reservar
    tempo" não passa pelo chat.
    """
    slots = await calendar.horarios_livres(
        db,
        user.id,
        start,
        end,
        duration_min=duration_min,
        deadline=deadline,
        count=count,
    )

    hint = None
    if not slots:
        hint = (
            "Nenhum horário livre nessa janela. Tente uma janela maior, "
            "sessões mais curtas, ou mover algo flexível."
        )

    return SlotList(
        slots=[
            SlotOut(
                start=s.start,
                end=s.end,
                score=round(s.score, 3),
                reasons=list(s.reasons),
            )
            for s in slots
        ],
        count=len(slots),
        hint=hint,
    )


@router.get("/workload")
async def get_workload(
    user: CurrentUser,
    db: DbSession,
    start: Instante = Query(...),
    end: Instante = Query(...),
) -> WorkloadOut:
    """Carga por dia — responde "minha semana está pesada?" (§5.9.1)."""
    loads, policy = await calendar.carga(db, user.id, start, end)
    return WorkloadOut(
        days=[
            DayLoadOut(
                day=load.day,
                busy_hours=round(load.busy.total_seconds() / 3600, 2),
                event_count=load.event_count,
                over_limit=load.over_limit,
            )
            for load in loads
        ],
        max_hours_per_day=policy.max_hours_per_day.total_seconds() / 3600,
    )


