"""Chaves de provedor, sempre cifradas (§4.3)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import LLMCredential


async def tem_chave_ativa(
    db: AsyncSession, user_id: UUID, *, fora: Sequence[str]
) -> bool:
    achada = await db.execute(
        select(LLMCredential.id)
        .where(
            LLMCredential.user_id == user_id,
            LLMCredential.is_active.is_(True),
            LLMCredential.provider_key.not_in(fora),
        )
        .limit(1)
    )
    return achada.scalar_one_or_none() is not None


async def listar(db: AsyncSession, user_id: UUID) -> list[LLMCredential]:
    rows = await db.execute(
        select(LLMCredential)
        .where(LLMCredential.user_id == user_id)
        .order_by(LLMCredential.created_at.asc())
    )
    return list(rows.scalars())


async def buscar(
    db: AsyncSession, user_id: UUID, credential_id: UUID
) -> LLMCredential | None:
    return (
        await db.execute(
            select(LLMCredential).where(
                LLMCredential.id == credential_id, LLMCredential.user_id == user_id
            )
        )
    ).scalar_one_or_none()


async def buscar_por_provedor(
    db: AsyncSession, user_id: UUID, provider_key: str
) -> LLMCredential | None:
    return (
        await db.execute(
            select(LLMCredential).where(
                LLMCredential.user_id == user_id,
                LLMCredential.provider_key == provider_key,
            )
        )
    ).scalar_one_or_none()


async def criar(db: AsyncSession, user_id: UUID, **campos: Any) -> UUID:
    credential_id = uuid4()
    db.add(LLMCredential(id=credential_id, user_id=user_id, **campos))
    await db.flush()
    return credential_id


async def alterar(
    db: AsyncSession, user_id: UUID, credential_id: UUID, **campos: Any
) -> None:
    await db.execute(
        update(LLMCredential)
        .where(LLMCredential.id == credential_id, LLMCredential.user_id == user_id)
        .values(**campos)
    )


async def apagar(db: AsyncSession, user_id: UUID, credential_id: UUID) -> None:
    await db.execute(
        delete(LLMCredential).where(
            LLMCredential.id == credential_id, LLMCredential.user_id == user_id
        )
    )
