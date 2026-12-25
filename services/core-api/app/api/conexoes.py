"""Rotas do Google Agenda (§3.2.5)."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Query, status
from pydantic import BaseModel, Field

from app.core.config import get_settings
from app.core.deps import CurrentUser, DbSession
from app.core.rate_limit import enforce
from app.services import conexoes

router = APIRouter(prefix="/calendar", tags=["calendar"])


class ExternalCalendar(BaseModel):
    id: UUID
    name: str
    color: str | None
    read: bool
    # O assistente vê os títulos. Desligado, ele só vê o horário ocupado.
    titles: bool
    # Compartilhada com a pessoa: quem escreve ali são outros.
    shared: bool


class MirrorOut(BaseModel):
    enabled: bool
    # Falta a permissão de criar a agenda "Age": ligar passa pelo Google.
    needs_consent: bool
    # `calendar_gone` ou `many_deleted`: parou para a pessoa decidir.
    paused: str | None


class ConnectionOut(BaseModel):
    id: UUID
    provider: str
    account: str | None
    # `active`, `expired` (reconectar) ou `error` (tenta sozinho de novo).
    status: str
    last_synced_at: datetime | None
    calendars: list[ExternalCalendar]
    mirror: MirrorOut


class ConnectionList(BaseModel):
    # Se o operador configurou o Google nesta instância.
    available: bool
    connections: list[ConnectionOut]


class StartIn(BaseModel):
    mirror: bool = False


class StartOut(BaseModel):
    url: str


class CompleteIn(BaseModel):
    state: str = Field(min_length=1, max_length=200)
    code: str = Field(min_length=1, max_length=2000)


class CalendarIn(BaseModel):
    read: bool | None = None
    titles: bool | None = None


class MirrorIn(BaseModel):
    enabled: bool
    # Só ao desligar: tira a agenda "Age" do Google também.
    remove_calendar: bool = False


async def _limite(user_id: UUID) -> None:
    await enforce(
        "google",
        str(user_id),
        get_settings().rate_limit_google_per_user,
        "Muitos pedidos ao Google seguidos. Espere um pouco.",
    )


async def _lista(db: DbSession, user_id: UUID) -> ConnectionList:
    return ConnectionList(
        available=conexoes.disponivel(),
        connections=[
            ConnectionOut(
                id=v.conexao.id,
                provider=v.conexao.provedor,
                account=v.conexao.conta,
                status=v.conexao.status,
                last_synced_at=v.conexao.lida_em,
                calendars=[
                    ExternalCalendar(
                        id=a.id,
                        name=a.name or "",
                        color=a.color,
                        read=a.read_enabled,
                        titles=a.send_titles_to_llm,
                        shared=a.shared,
                    )
                    for a in v.agendas
                ],
                mirror=MirrorOut(
                    enabled=v.conexao.espelho,
                    needs_consent=not v.pode_espelhar,
                    paused=v.conexao.espelho_pausa,
                ),
            )
            for v in await conexoes.listar(db, user_id)
        ],
    )


@router.get("/connections")
async def list_connections(user: CurrentUser, db: DbSession) -> ConnectionList:
    return await _lista(db, user.id)


@router.post("/connect/google/start")
async def start_google(body: StartIn, user: CurrentUser) -> StartOut:
    """O endereço de consentimento. Quem navega até ele é o navegador."""
    await _limite(user.id)
    return StartOut(url=await conexoes.iniciar(user.id, espelhar=body.mirror))


@router.post("/connect/google/complete", status_code=status.HTTP_201_CREATED)
async def complete_google(
    body: CompleteIn, user: CurrentUser, db: DbSession
) -> ConnectionList:
    """A volta do Google, trazida pela página de retorno.

    É um POST da própria tela, e não a rota que o Google chama: assim o
    pedido passa pela mesma defesa contra CSRF de todos os outros.
    """
    await _limite(user.id)
    await conexoes.concluir(db, user.id, state=body.state, code=body.code)
    return await _lista(db, user.id)


@router.patch("/external/{google_calendar_id}")
async def update_external_calendar(
    google_calendar_id: UUID, body: CalendarIn, user: CurrentUser, db: DbSession
) -> ConnectionList:
    """Escolhe o que ler, e se o assistente vê os títulos."""
    await conexoes.mudar_agenda(
        db, user.id, google_calendar_id, ler=body.read, titulos=body.titles
    )
    return await _lista(db, user.id)


@router.post(
    "/connections/{connection_id}/sync", status_code=status.HTTP_202_ACCEPTED
)
async def sync_now(connection_id: UUID, user: CurrentUser, db: DbSession) -> None:
    await _limite(user.id)
    await conexoes.ler_agora(db, user.id, connection_id)


@router.put("/connections/{connection_id}/mirror")
async def set_mirror(
    connection_id: UUID, body: MirrorIn, user: CurrentUser, db: DbSession
) -> ConnectionList:
    """Liga, desliga ou retoma a agenda "Age" dentro do Google."""
    await _limite(user.id)
    await conexoes.definir_espelho(
        db,
        user.id,
        connection_id,
        ligado=body.enabled,
        tirar_agenda=body.remove_calendar,
    )
    return await _lista(db, user.id)


@router.delete(
    "/connections/{connection_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def disconnect(
    connection_id: UUID,
    user: CurrentUser,
    db: DbSession,
    remove_calendar: bool = Query(default=False),
) -> None:
    """Revoga o acesso e apaga daqui o que foi lido."""
    await conexoes.desconectar(
        db, user.id, connection_id, tirar_agenda=remove_calendar
    )
