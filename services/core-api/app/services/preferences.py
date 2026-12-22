"""Ler e mudar as preferências da conta (§6.1)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import UserPreferences
from app.repositories import preferences as repo
from app.services.exibicao_de_custo import mostrar_custo


async def ler(db: AsyncSession, user_id: UUID) -> tuple[UserPreferences, bool]:
    """As preferências e se esta conta vê dinheiro.

    A segunda parte é a resposta FINAL, e não o valor cru da coluna: com
    `cost_display_enabled` desligado, uma conta com a preferência ligada
    veria `true` e o front mostraria o custo que o operador acabou de
    esconder.
    """
    return await repo.carregar(db, user_id), await mostrar_custo(db, user_id)


async def alterar(
    db: AsyncSession, user_id: UUID, campos: dict[str, Any]
) -> tuple[UserPreferences, bool]:
    await repo.carregar(db, user_id)
    if campos:
        await repo.alterar(db, user_id, **campos, updated_at=datetime.now(UTC))
    return await ler(db, user_id)
