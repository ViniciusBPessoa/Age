"""Consumo de tokens e custo de um período (§12)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID

from sqlalchemy import Row
from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories import usage as repo
from app.services.calendar_access import load_policy
from app.services.exibicao_de_custo import mostrar_custo


@dataclass(frozen=True)
class Consumo:
    inicio: datetime
    fim: datetime
    fuso: str
    mostra_custo: bool
    serie: Sequence[Row]
    por_modelo: Sequence[Row]
    totais: Row | None


async def consumo(
    db: AsyncSession,
    user_id: UUID,
    *,
    inicio: datetime,
    fim: datetime,
    bucket: Literal["day", "week", "month"],
) -> Consumo:
    policy = await load_policy(db, user_id)
    tz = policy.timezone

    return Consumo(
        inicio=inicio,
        fim=fim,
        fuso=tz,
        serie=await repo.serie(db, user_id, inicio, fim, passo=bucket, tz=tz),
        por_modelo=await repo.por_modelo(db, user_id, inicio, fim),
        totais=await repo.totais(db, user_id, inicio, fim),
        mostra_custo=await mostrar_custo(db, user_id),
    )
