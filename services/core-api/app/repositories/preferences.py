"""Preferências da conta (§6.1)."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import UserPreferences


async def carregar(db: AsyncSession, user_id: UUID) -> UserPreferences:
    row = (
        await db.execute(
            select(UserPreferences).where(UserPreferences.user_id == user_id)
        )
    ).scalar_one_or_none()

    if row is None:
        # Conta criada antes desta tabela existir, ou criada por caminho
        # que não passou pelo registro. Cria com os defaults.
        row = UserPreferences(user_id=user_id)
        db.add(row)
        await db.flush()
    return row


async def alterar(db: AsyncSession, user_id: UUID, **campos: Any) -> None:
    await db.execute(
        update(UserPreferences)
        .where(UserPreferences.user_id == user_id)
        .values(**campos)
    )


async def quer_ver_custo(db: AsyncSession, user_id: UUID) -> bool | None:
    """`None` quando a conta ainda não tem linha de preferências."""
    return (
        await db.execute(
            text(
                "SELECT show_cost_usd FROM core.user_preferences "
                "WHERE user_id = :uid"
            ),
            {"uid": str(user_id)},
        )
    ).scalar_one_or_none()


async def calendario_de_escrita(db: AsyncSession, user_id: UUID) -> str | None:
    return (
        await db.execute(
            text(
                "SELECT default_write_calendar_id "
                "FROM core.user_preferences WHERE user_id = :uid"
            ),
            {"uid": str(user_id)},
        )
    ).scalar_one_or_none()


async def lista_de_escrita(db: AsyncSession, user_id: UUID) -> str | None:
    return (
        await db.execute(
            text(
                "SELECT default_write_task_list_id "
                "FROM core.user_preferences WHERE user_id = :uid"
            ),
            {"uid": str(user_id)},
        )
    ).scalar_one_or_none()
