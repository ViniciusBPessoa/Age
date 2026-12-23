"""O aplicativo Pomodoro: token, leitura do dia e tempo de foco (§7.4).

Nada aqui cria, move ou apaga evento. Concluir é ação da própria pessoa,
como a edição na grade (§8.0), e por isso não vira proposta.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import Row
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.erros import Conflito, NaoEncontrado, PedidoInvalido
from app.core.security import hash_token, new_opaque_token
from app.domain.pomodoro import (
    Item,
    TipoDeItem,
    entra_no_dia,
    minutos_reais,
    montar_itens,
)
from app.repositories import pomodoro as repo
from app.repositories.study import mark_session
from app.repositories.tasks import LOCAL_TASKS, read_tasks, resolve_events
from app.services.calendar_access import load_policy, read_events
from app.services.tasks import concluir as concluir_tarefa

PERIODO_MAXIMO = timedelta(days=31)
_PREFIXO = "agepomo_"


# ---------------------------------------------------------------
# Token: `agepomo_<conta>.<segredo>`
# ---------------------------------------------------------------
# A conta vai no token pelo mesmo motivo do link de senha nova
# (`password_reset.py`): sem ela seria preciso abrir uma exceção no RLS
# para achar o dono pelo hash.
def dono_do_token(token: str) -> UUID | None:
    """De quem o token diz ser. Só vale depois de `entrar`."""
    conta, ponto, segredo = token.removeprefix(_PREFIXO).partition(".")
    if not token.startswith(_PREFIXO) or not ponto:
        return None
    if len(segredo) < 32 or len(token) > 200:
        return None
    try:
        return UUID(conta)
    except ValueError:
        return None


async def conectar(db: AsyncSession, user_id: UUID) -> tuple[str, Row]:
    """O token, que ninguém consegue ler de novo, e a conexão criada."""
    token = f"{_PREFIXO}{user_id}.{new_opaque_token()}"
    if not await repo.gravar_token(db, user_id, hash_token(token)):
        raise Conflito(
            "already_connected",
            "O Pomodoro já está conectado. Revogue o acesso atual para criar outro.",
        )
    criada = await repo.conexao(db, user_id)
    assert criada is not None
    return token, criada


async def conexao(db: AsyncSession, user_id: UUID) -> Row | None:
    return await repo.conexao(db, user_id)


async def desconectar(db: AsyncSession, user_id: UUID) -> None:
    await repo.revogar(db, user_id)


@dataclass(frozen=True)
class Aplicativo:
    """Quem entrou pelo token, e a transação da conta dela."""

    user_id: UUID
    db: AsyncSession


async def entrar(db: AsyncSession, user_id: UUID, token: str) -> bool:
    if not await repo.token_vale(db, user_id, hash_token(token)):
        return False
    await repo.anotar_uso(db, user_id)
    return True


# ---------------------------------------------------------------
# O contrato
# ---------------------------------------------------------------
@dataclass(frozen=True)
class Dia:
    conta_id: str
    usuario: str
    fuso: str
    itens: list[Item]


async def itens(
    db: AsyncSession,
    user_id: UUID,
    inicio: datetime,
    fim: datetime,
    *,
    agora: datetime | None = None,
) -> Dia:
    if fim <= inicio:
        raise PedidoInvalido("invalid_window", "O fim precisa vir depois do início.")
    if fim - inicio > PERIODO_MAXIMO:
        raise PedidoInvalido("invalid_window", "O período máximo é de 31 dias.")

    fuso = (await load_policy(db, user_id)).timezone
    tz = ZoneInfo(fuso)
    agora = agora or datetime.now(UTC)
    eventos = await read_events(db, user_id, inicio, fim)
    sessoes = await repo.sessoes(
        db, user_id, inicio, fim, [e.id for e in eventos if e.id]
    )
    tarefas = [
        t.task
        for t in await read_tasks(
            db,
            user_id,
            include_done=True,
            due_before=fim.astimezone(tz).date(),
        )
        # A de um provedor externo não dá para concluir daqui.
        if t.ref_kind == LOCAL_TASKS and entra_no_dia(t.task, inicio, fim, agora, tz)
    ]
    return Dia(
        conta_id=str(user_id),
        usuario=await repo.titular(db, user_id),
        fuso=fuso,
        itens=montar_itens(eventos, sessoes, tarefas, tz),
    )


async def registrar_foco(
    db: AsyncSession,
    user_id: UUID,
    foco_id: UUID,
    *,
    item_tipo: TipoDeItem | None,
    item_id: str | None,
    inicio: datetime,
    fim: datetime,
    segundos: int,
    completo: bool,
) -> None:
    if item_tipo is not None and item_id is not None:
        item_id = _canonico(item_tipo, item_id)
        # Reenvio do que já foi aceito não confere de novo: o item pode
        # ter saído da lista depois, e o foco aconteceu do mesmo jeito.
        anterior = await repo.item_do_foco(db, user_id, foco_id)
        if anterior is None or tuple(anterior) != (item_tipo, item_id):
            await _exigir_item(db, user_id, item_tipo, item_id)
    await repo.gravar_foco(
        db,
        user_id,
        foco_id,
        item_tipo=item_tipo,
        item_id=item_id,
        inicio=inicio,
        fim=fim,
        segundos=segundos,
        completo=completo,
    )


async def apagar_foco(db: AsyncSession, user_id: UUID, foco_id: UUID) -> None:
    """Some com o foco, se ele for desta conta.

    Não diz se havia algo a apagar: contar isso revelaria o uuid alheio.
    O tempo que uma conclusão já registrou fica como está.
    """
    await repo.apagar_foco(db, user_id, foco_id)


async def concluir(
    db: AsyncSession,
    user_id: UUID,
    tipo: TipoDeItem,
    item_id: str,
    segundos_reais: int | None,
) -> None:
    """Conclui a sessão ou a tarefa. Repetir não muda nada."""
    item_id = _canonico(tipo, item_id)
    if tipo is TipoDeItem.TAREFA:
        tarefa = await repo.status_da_tarefa(db, user_id, item_id, travar=True)
        if tarefa is None:
            raise _nao_existe()
        if tarefa == "open":
            await concluir_tarefa(db, user_id, item_id)
        return

    status = await repo.status_da_sessao(db, user_id, item_id, travar=True)
    if status is None:
        raise _nao_existe()
    if status == "done":
        return
    if status != "planned":
        raise Conflito(
            "item_changed",
            "Essa sessão foi pulada, remarcada ou apagada no Age. Atualize a lista.",
        )
    focado = await repo.segundos_no_item(db, user_id, tipo, item_id)
    await mark_session(
        db,
        user_id,
        UUID(item_id),
        status="done",
        actual_min=minutos_reais(focado, segundos_reais),
    )


def _nao_existe() -> NaoEncontrado:
    return NaoEncontrado("item_not_found", "Esse item não existe no Age.")


def _canonico(tipo: TipoDeItem, item_id: str) -> str:
    """Uma grafia por id, senão os focos do mesmo item não se somam."""
    if tipo is TipoDeItem.EVENTO:
        return item_id
    try:
        return str(UUID(item_id))
    except ValueError:
        raise _nao_existe() from None


async def _exigir_item(
    db: AsyncSession, user_id: UUID, tipo: TipoDeItem, item_id: str
) -> None:
    if tipo is TipoDeItem.SESSAO:
        achou = await repo.status_da_sessao(db, user_id, item_id) is not None
    elif tipo is TipoDeItem.TAREFA:
        achou = await repo.status_da_tarefa(db, user_id, item_id) is not None
    else:
        achou = any(e.found for e in await resolve_events(db, user_id, [item_id]))
    if not achou:
        raise _nao_existe()
