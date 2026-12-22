"""Conversas, mensagens, anexos e o dono de cada turno."""

from __future__ import annotations

import json
from collections.abc import Iterable, Sequence
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import Row, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Conversation, Message, MessageAttachment


# ---------------------------------------------------------------
# Conversas
# ---------------------------------------------------------------
async def buscar(
    db: AsyncSession, user_id: UUID, conversation_id: UUID, *, apagada: bool = False
) -> Conversation | None:
    stmt = select(Conversation).where(
        Conversation.id == conversation_id, Conversation.user_id == user_id
    )
    if not apagada:
        stmt = stmt.where(Conversation.deleted_at.is_(None))
    return (await db.execute(stmt)).scalar_one_or_none()


async def listar(
    db: AsyncSession,
    user_id: UUID,
    *,
    filtro: Literal["active", "archived", "trash"],
    titulo_ou_ids: tuple[str, set[UUID]] | None,
    antes_de: datetime | None,
    limite: int,
) -> list[Conversation]:
    stmt = select(Conversation).where(Conversation.user_id == user_id)

    match filtro:
        case "active":
            stmt = stmt.where(
                Conversation.deleted_at.is_(None),
                Conversation.archived_at.is_(None),
            )
        case "archived":
            stmt = stmt.where(
                Conversation.deleted_at.is_(None),
                Conversation.archived_at.is_not(None),
            )
        case "trash":
            stmt = stmt.where(Conversation.deleted_at.is_not(None))

    if titulo_ou_ids is not None:
        termo, ids = titulo_ou_ids
        stmt = stmt.where(
            Conversation.title.ilike(f"%{termo}%") | Conversation.id.in_(ids)
        )
    if antes_de is not None:
        stmt = stmt.where(Conversation.created_at < antes_de)

    # Fixadas primeiro, depois por recência.
    stmt = stmt.order_by(
        Conversation.pinned_at.desc().nullslast(),
        Conversation.last_message_at.desc().nullslast(),
        Conversation.created_at.desc(),
    ).limit(limite)
    return list((await db.execute(stmt)).scalars())


async def criar(db: AsyncSession, **campos: Any) -> Conversation:
    db.add(Conversation(**campos))
    await db.flush()
    # Relida: `created_at` e os contadores são do banco.
    return (
        await db.execute(select(Conversation).where(Conversation.id == campos["id"]))
    ).scalar_one()


async def alterar(
    db: AsyncSession, user_id: UUID, conversation_id: UUID, **campos: Any
) -> None:
    await db.execute(
        update(Conversation)
        .where(Conversation.id == conversation_id, Conversation.user_id == user_id)
        .values(**campos)
    )


async def registrar_envio(
    db: AsyncSession, user_id: UUID, conversation_id: UUID, quando: datetime
) -> None:
    await db.execute(
        update(Conversation)
        .where(Conversation.id == conversation_id, Conversation.user_id == user_id)
        .values(
            last_message_at=quando,
            message_count=Conversation.message_count + 1,
            updated_at=quando,
        )
    )


async def itens_aplicados(
    db: AsyncSession, user_id: UUID, conversation_ids: Sequence[UUID]
) -> dict[UUID, tuple[int, int]]:
    """Itens de plano APLICADOS por conversa, separados por destino.

    Uma query agregada para a página inteira, e não uma por conversa:
    a sidebar é a tela mais aberta do produto, e 50 conversas dariam 50
    consultas em cada abertura.

    Conta `status = 'applied'` no item, não no plano: aprovação é
    granular (§5.8), então um plano `partially_applied` tem itens
    aplicados e itens rejeitados, e só os primeiros entraram na vida da
    pessoa. Contar pelo plano inflaria o número — e um contador que
    exagera o que o produto fez é pior que contador nenhum.

    O id vai como JSON e volta via `json_array_elements_text` porque
    asyncpg recusa literal de array de Postgres num parâmetro tipado
    (mesma lição do M4, em `reorder` e `list_tasks`).
    """
    if not conversation_ids:
        return {}

    rows = await db.execute(
        text(
            """
            SELECT p.conversation_id,
                   count(*) FILTER (WHERE i.target = 'event') AS events,
                   count(*) FILTER (WHERE i.target = 'task')  AS tasks
            FROM core.plan_items i
            JOIN core.plans p ON p.id = i.plan_id
            WHERE i.user_id = :uid
              AND i.status = 'applied'
              AND p.conversation_id IN (
                    SELECT value::uuid
                    FROM json_array_elements_text(CAST(:ids AS json))
                  )
            GROUP BY p.conversation_id
            """
        ),
        {
            "uid": str(user_id),
            "ids": json.dumps([str(cid) for cid in conversation_ids]),
        },
    )
    return {row[0]: (row[1], row[2]) for row in rows.all()}


# ---------------------------------------------------------------
# Mensagens
# ---------------------------------------------------------------
async def mensagens(
    db: AsyncSession,
    user_id: UUID,
    conversation_id: UUID,
    *,
    depois_de: datetime | None = None,
    ate: datetime | None = None,
    limite: int | None = None,
) -> list[Message]:
    stmt = select(Message).where(
        Message.conversation_id == conversation_id,
        Message.user_id == user_id,
        Message.deleted_at.is_(None),
    )
    if depois_de is not None:
        stmt = stmt.where(Message.created_at > depois_de)
    if ate is not None:
        stmt = stmt.where(Message.created_at <= ate)
    stmt = stmt.order_by(Message.created_at)
    if limite is not None:
        stmt = stmt.limit(limite)
    return list((await db.execute(stmt)).scalars())


async def textos_recentes(
    db: AsyncSession, user_id: UUID, limite: int
) -> list[tuple[UUID, bytes]]:
    """`(conversa, texto cifrado)` das mensagens mais novas da conta."""
    linhas = await db.execute(
        select(Message.conversation_id, Message.content_enc)
        .where(Message.user_id == user_id, Message.content_enc.is_not(None))
        .order_by(Message.created_at.desc())
        .limit(limite)
    )
    return [(c, bytes(t)) for c, t in linhas if t is not None]


async def hora_da_mensagem(
    db: AsyncSession, user_id: UUID, message_id: UUID
) -> datetime | None:
    return (
        await db.execute(
            select(Message.created_at).where(
                Message.id == message_id, Message.user_id == user_id
            )
        )
    ).scalar_one_or_none()


async def mensagem_do_turno(
    db: AsyncSession, user_id: UUID, turn_id: UUID
) -> UUID | None:
    return (
        await db.execute(
            select(Message.id).where(
                Message.client_turn_id == turn_id, Message.user_id == user_id
            )
        )
    ).scalar_one_or_none()


async def inserir_mensagem(db: AsyncSession, **campos: Any) -> bool:
    """`False` se o turno já tem mensagem: o índice único decide a corrida.

    Num savepoint: a transação da sessão carrega o `app.user_id` do RLS, e
    um `rollback()` nela derrubava o clique duplo com 500.
    """
    try:
        async with db.begin_nested():
            db.add(Message(**campos))
    except IntegrityError:
        return False
    return True


def copiar_mensagens(db: AsyncSession, copias: Iterable[dict[str, Any]]) -> None:
    db.add_all([Message(**c) for c in copias])


async def apagar_mensagem(
    db: AsyncSession,
    user_id: UUID,
    conversation_id: UUID,
    message_id: UUID,
    quando: datetime,
) -> None:
    await db.execute(
        update(Message)
        .where(
            Message.id == message_id,
            Message.conversation_id == conversation_id,
            Message.user_id == user_id,
        )
        .values(deleted_at=quando)
    )


# ---------------------------------------------------------------
# Anexos
# ---------------------------------------------------------------
async def guardar_anexo(db: AsyncSession, **campos: Any) -> None:
    db.add(MessageAttachment(**campos))
    await db.flush()


async def anexos_por_id(
    db: AsyncSession, user_id: UUID, ids: Sequence[UUID]
) -> dict[UUID, MessageAttachment]:
    linhas = await db.execute(
        select(MessageAttachment).where(
            MessageAttachment.id.in_(ids), MessageAttachment.user_id == user_id
        )
    )
    return {linha.id: linha for linha in linhas.scalars()}


async def anexos_das_mensagens(
    db: AsyncSession, user_id: UUID, message_ids: Sequence[UUID]
) -> dict[UUID, list[MessageAttachment]]:
    """Numa consulta só: uma por mensagem seria N+1 numa rota chamada a
    cada turno."""
    if not message_ids:
        return {}
    linhas = await db.execute(
        select(MessageAttachment)
        .where(
            MessageAttachment.message_id.in_(message_ids),
            MessageAttachment.user_id == user_id,
        )
        .order_by(MessageAttachment.message_id, MessageAttachment.position)
    )
    por_mensagem: dict[UUID, list[MessageAttachment]] = {}
    for linha in linhas.scalars():
        if linha.message_id is not None:
            por_mensagem.setdefault(linha.message_id, []).append(linha)
    return por_mensagem


# ---------------------------------------------------------------
# Turnos
# ---------------------------------------------------------------
async def turno_e_do_usuario(db: AsyncSession, user_id: UUID, turn_id: UUID) -> bool:
    """`ai.turns` cobre os turnos anteriores a `client_turn_id` ser gravado
    em toda mensagem."""
    dono = await db.execute(
        text(
            """
            SELECT 1 FROM core.messages
            WHERE client_turn_id = :tid AND user_id = :uid
            UNION ALL
            SELECT 1 FROM ai.turns WHERE id = :tid AND user_id = :uid
            LIMIT 1
            """
        ),
        {"tid": turn_id, "uid": user_id},
    )
    return dono.first() is not None


async def estado_do_turno(
    db: AsyncSession, user_id: UUID, turn_id: UUID
) -> Row | None:
    return (
        await db.execute(
            text(
                """
                SELECT status, provider_key, model, prompt_tokens,
                       completion_tokens, error_code
                FROM ai.turns WHERE id = :tid AND user_id = :uid
                """
            ),
            {"tid": str(turn_id), "uid": str(user_id)},
        )
    ).first()
