"""As rotas do aplicativo Pomodoro (§7.4), em duas superfícies.

`conexao` é da tela de Configurações, com o login de sempre: cria, mostra
e revoga o token. `integracao` é o contrato com o aplicativo, só com o
token, e é a única coisa que o token abre: ele não é um JWT, então todas
as outras rotas o recusam sozinhas.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import date, datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import AfterValidator, BaseModel, Field, model_validator

from app.core.config import get_settings
from app.core.db import user_session
from app.core.deps import CurrentUser, DbSession
from app.core.limites import Id, Instante
from app.core.rate_limit import enforce
from app.core.tracing import set_user_id as set_log_user_id
from app.domain.pomodoro import UM_DIA, TipoDeItem
from app.services import pomodoro
from app.services.pomodoro import Aplicativo

# ---------------------------------------------------------------
# Configurações > Conexões
# ---------------------------------------------------------------
conexao = APIRouter(prefix="/pomodoro", tags=["pomodoro"])


class ConexaoOut(BaseModel):
    connected: bool
    created_at: datetime | None = None
    last_used_at: datetime | None = None


class TokenOut(BaseModel):
    """A única vez em que o token aparece."""

    token: str
    created_at: datetime


@conexao.get("/connection", response_model=ConexaoOut)
async def ver_conexao(user: CurrentUser, db: DbSession) -> ConexaoOut:
    atual = await pomodoro.conexao(db, user.id)
    if atual is None:
        return ConexaoOut(connected=False)
    return ConexaoOut(
        connected=True, created_at=atual.created_at, last_used_at=atual.last_used_at
    )


@conexao.post(
    "/connection", response_model=TokenOut, status_code=status.HTTP_201_CREATED
)
async def conectar(user: CurrentUser, db: DbSession) -> TokenOut:
    token, criada = await pomodoro.conectar(db, user.id)
    return TokenOut(token=token, created_at=criada.created_at)


@conexao.delete("/connection", status_code=status.HTTP_204_NO_CONTENT)
async def desconectar(user: CurrentUser, db: DbSession) -> None:
    await pomodoro.desconectar(db, user.id)


# ---------------------------------------------------------------
# O contrato
# ---------------------------------------------------------------
# Fora de `/api/v1`: quem fala aqui não é a tela, e o repasse geral do BFF
# só alcança `/api/v1`.
integracao = APIRouter(prefix="/api/integracoes/pomodoro/v1", tags=["integracoes"])


async def _entrar(request: Request) -> AsyncIterator[Aplicativo]:
    recusa = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail={
            "error": {
                "code": "invalid_token",
                "message": "Token inválido ou revogado. Crie outro no Age, em "
                "Configurações, Conexões.",
            }
        },
        headers={"WWW-Authenticate": "Bearer"},
    )
    esquema, _, token = request.headers.get("Authorization", "").partition(" ")
    token = token.strip()
    user_id = pomodoro.dono_do_token(token)
    if esquema.lower() != "bearer" or user_id is None:
        raise recusa

    async with user_session(user_id) as db:
        if not await pomodoro.entrar(db, user_id, token):
            raise recusa
        set_log_user_id(str(user_id))
        # Cada conta tem um token só, então contar pela conta é contar
        # pelo token, e criar outro não zera o limite.
        await enforce(
            "pomodoro",
            str(user_id),
            get_settings().rate_limit_pomodoro_per_token,
            "Muitos pedidos do Pomodoro. Espere um pouco.",
        )
        yield Aplicativo(user_id, db)


# `scope="function"`: grava antes de responder, como `DbSession`.
App = Annotated[Aplicativo, Depends(_entrar, scope="function")]


class ItemOut(BaseModel):
    id: str
    tipo: TipoDeItem
    titulo: str
    inicio: datetime | None
    fim: datetime | None
    prazo: datetime | None
    duracao_prevista_min: int | None
    concluido: bool | None
    dia_inteiro: bool
    data_inicio: date | None
    data_fim: date | None
    prazo_data: date | None


class ItensOut(BaseModel):
    conta_id: str
    usuario: str
    fuso: str
    itens: list[ItemOut]


# Sem fuso, "14:00" seria um chute de quem lê.
def _com_fuso(valor: datetime) -> datetime:
    if valor.utcoffset() is None:
        raise ValueError("horário sem fuso")
    return valor


Momento = Annotated[Instante, AfterValidator(_com_fuso)]


@integracao.get("/itens", response_model=ItensOut)
async def itens(app: App, inicio: Momento, fim: Momento) -> ItensOut:
    dia = await pomodoro.itens(app.db, app.user_id, inicio, fim)
    return ItensOut.model_validate(dia, from_attributes=True)


class FocoIn(BaseModel):
    item_id: Id | None = None
    item_tipo: TipoDeItem | None = None
    inicio: Momento
    fim: Momento
    segundos: int = Field(ge=0, le=UM_DIA)
    completo: bool

    @model_validator(mode="after")
    def _coerente(self) -> Self:
        if (self.item_id is None) != (self.item_tipo is None):
            raise ValueError("item_id e item_tipo vêm juntos, ou nenhum dos dois")
        if self.fim < self.inicio:
            raise ValueError("fim antes do início")
        return self


class FocoOut(BaseModel):
    id: UUID


@integracao.put("/focos/{foco_id}", response_model=FocoOut)
async def registrar_foco(foco_id: UUID, corpo: FocoIn, app: App) -> FocoOut:
    await pomodoro.registrar_foco(app.db, app.user_id, foco_id, **corpo.model_dump())
    return FocoOut(id=foco_id)


@integracao.delete("/focos/{foco_id}", status_code=status.HTTP_204_NO_CONTENT)
async def apagar_foco(foco_id: UUID, app: App) -> None:
    await pomodoro.apagar_foco(app.db, app.user_id, foco_id)


class ConcluirIn(BaseModel):
    segundos_reais: int | None = Field(default=None, ge=0, le=UM_DIA)


class ConcluidoOut(BaseModel):
    id: str
    tipo: TipoDeItem
    concluido: bool = True


@integracao.post("/itens/{tipo}/{item_id}/concluir", response_model=ConcluidoOut)
async def concluir(
    tipo: Literal[TipoDeItem.SESSAO, TipoDeItem.TAREFA],
    item_id: Id,
    corpo: ConcluirIn,
    app: App,
) -> ConcluidoOut:
    await pomodoro.concluir(app.db, app.user_id, tipo, item_id, corpo.segundos_reais)
    return ConcluidoOut(id=item_id, tipo=tipo)
