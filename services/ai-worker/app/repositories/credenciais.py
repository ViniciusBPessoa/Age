"""A chave salva e o gasto do mês, para decidir quem paga o turno."""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal
from uuid import UUID

from sqlalchemy import Row, text
from sqlalchemy.ext.asyncio import AsyncSession


async def da_conversa(
    db: AsyncSession, user_id: UUID, conversation_id: UUID, *, proibidos: Sequence[str]
) -> Row | None:
    """`(provedor, chave cifrada, modelo)`, respeitando o provedor escolhido."""
    return (
        await db.execute(
            text(
                """
                SELECT provider_key, encrypted_api_key, default_model
                FROM core.llm_credentials
                WHERE user_id = :uid AND is_active = true
                  AND NOT (provider_key = ANY(CAST(:proibidos AS text[])))
                  AND provider_key = COALESCE(
                      (SELECT provider_key FROM core.conversations
                       WHERE id = :cid),
                      provider_key
                  )
                LIMIT 1
                """
            ),
            {
                "uid": str(user_id),
                "cid": str(conversation_id),
                "proibidos": list(proibidos),
            },
        )
    ).first()


async def mais_recente(
    db: AsyncSession, user_id: UUID, *, proibidos: Sequence[str]
) -> Row | None:
    return (
        await db.execute(
            text(
                """
                SELECT provider_key, encrypted_api_key, default_model
                FROM core.llm_credentials
                WHERE user_id = :uid AND is_active = true
                  AND NOT (provider_key = ANY(CAST(:proibidos AS text[])))
                ORDER BY last_verified_at DESC NULLS LAST LIMIT 1
                """
            ),
            {"uid": str(user_id), "proibidos": list(proibidos)},
        )
    ).first()


async def por_id(db: AsyncSession, user_id: UUID, credential_id: UUID) -> Row | None:
    return (
        await db.execute(
            text(
                "SELECT provider_key, encrypted_api_key, default_model "
                "FROM core.llm_credentials WHERE id = :cid AND user_id = :uid"
            ),
            {"cid": str(credential_id), "uid": str(user_id)},
        )
    ).first()


async def gasto_da_casa_no_mes(db: AsyncSession, user_id: UUID) -> Decimal:
    row = (
        await db.execute(
            text(
                """
                SELECT COALESCE(SUM(estimated_cost_usd), 0)
                FROM ai.turn_usage
                WHERE user_id = :uid
                  AND used_instance_key = true
                  AND created_at >= date_trunc('month', now())
                """
            ),
            {"uid": str(user_id)},
        )
    ).first()
    return Decimal(str(row[0])) if row and row[0] is not None else Decimal(0)


async def cota_mensal(db: AsyncSession, user_id: UUID) -> Decimal | None:
    row = (
        await db.execute(
            text("SELECT monthly_quota_usd FROM core.users WHERE id = :uid"),
            {"uid": str(user_id)},
        )
    ).first()
    return Decimal(str(row[0])) if row and row[0] is not None else None
