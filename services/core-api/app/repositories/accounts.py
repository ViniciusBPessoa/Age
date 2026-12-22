"""Contas, sessões e links de senha (§4.1).

Quem escolhe a sessão do banco é o serviço: o login e o refresh rodam sem
usuário, e o resto com o RLS da conta.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AuthToken, Session, User, UserPreferences


# ---------------------------------------------------------------
# Conta
# ---------------------------------------------------------------
async def por_id(db: AsyncSession, user_id: UUID) -> User | None:
    return (
        await db.execute(select(User).where(User.id == user_id))
    ).scalar_one_or_none()


async def por_email(db: AsyncSession, email: str) -> User | None:
    """Só conta ativa."""
    return (
        await db.execute(
            select(User).where(User.email == email, User.deleted_at.is_(None))
        )
    ).scalar_one_or_none()


async def criar(db: AsyncSession, **campos: Any) -> bool:
    """`False` se o e-mail já tem conta: o índice único decide a corrida."""
    db.add(User(**campos))
    # Preferências com os defaults do esquema, criadas junto: evita
    # checar "existe?" em toda leitura depois.
    db.add(UserPreferences(user_id=campos["id"]))
    try:
        await db.flush()
    except IntegrityError:
        return False
    return True


async def alterar(db: AsyncSession, user_id: UUID, **campos: Any) -> None:
    await db.execute(update(User).where(User.id == user_id).values(**campos))


async def trocar_senha(db: AsyncSession, user_id: UUID, password_hash: str) -> bool:
    """`False` se a conta foi apagada."""
    trocada = await db.execute(
        update(User)
        .where(User.id == user_id, User.deleted_at.is_(None))
        .values(password_hash=password_hash)
        .returning(User.id)
    )
    return trocada.scalar_one_or_none() is not None


# ---------------------------------------------------------------
# Sessões
# ---------------------------------------------------------------
async def criar_sessao(db: AsyncSession, **campos: Any) -> None:
    db.add(Session(**campos))
    await db.flush()


async def sessao_por_hash(db: AsyncSession, token_hash: str) -> Session | None:
    return (
        await db.execute(
            select(Session).where(Session.refresh_token_hash == token_hash)
        )
    ).scalar_one_or_none()


async def sessoes_abertas(db: AsyncSession, user_id: UUID) -> list[Session]:
    rows = await db.execute(
        select(Session)
        .where(Session.user_id == user_id, Session.revoked_at.is_(None))
        .order_by(Session.created_at.desc())
    )
    return list(rows.scalars())


async def ultima_aberta_da_familia(db: AsyncSession, family_id: UUID) -> Session | None:
    return (
        await db.execute(
            select(Session)
            .where(Session.token_family_id == family_id, Session.revoked_at.is_(None))
            .order_by(Session.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


async def marcar_rotacionada(
    db: AsyncSession, session_id: UUID, quando: datetime
) -> None:
    await db.execute(
        update(Session)
        .where(Session.id == session_id)
        .values(revoked_at=quando, revoked_reason="rotated", last_used_at=quando)
    )


async def revogar_sessao(
    db: AsyncSession, session_id: UUID, quando: datetime, motivo: str
) -> None:
    await db.execute(
        update(Session)
        .where(Session.id == session_id, Session.revoked_at.is_(None))
        .values(revoked_at=quando, revoked_reason=motivo)
    )


async def revogar_familia(
    db: AsyncSession, family_id: UUID, quando: datetime, motivo: str
) -> None:
    await db.execute(
        update(Session)
        .where(Session.token_family_id == family_id, Session.revoked_at.is_(None))
        .values(revoked_at=quando, revoked_reason=motivo)
    )


async def revogar_todas(
    db: AsyncSession, user_id: UUID, quando: datetime, motivo: str
) -> None:
    await db.execute(
        update(Session)
        .where(Session.user_id == user_id, Session.revoked_at.is_(None))
        .values(revoked_at=quando, revoked_reason=motivo)
    )


# ---------------------------------------------------------------
# Link de senha nova
# ---------------------------------------------------------------
async def trocar_link(db: AsyncSession, **campos: Any) -> None:
    """Um link vivo por conta: o novo apaga os anteriores ainda não usados.

    Os usados ficam, como registro de quando houve reset.
    """
    await db.execute(
        delete(AuthToken).where(
            AuthToken.user_id == campos["user_id"],
            AuthToken.purpose == campos["purpose"],
            AuthToken.used_at.is_(None),
        )
    )
    db.add(AuthToken(**campos))


async def usar_link(
    db: AsyncSession, user_id: UUID, token_hash: str, purpose: str, agora: datetime
) -> bool:
    """Marca o link como usado, se ainda valer. Só uma chamada consegue."""
    usado = await db.execute(
        update(AuthToken)
        .where(
            AuthToken.user_id == user_id,
            AuthToken.token_hash == token_hash,
            AuthToken.purpose == purpose,
            AuthToken.used_at.is_(None),
            AuthToken.expires_at > agora,
        )
        .values(used_at=agora)
        .returning(AuthToken.id)
    )
    return usado.scalar_one_or_none() is not None
