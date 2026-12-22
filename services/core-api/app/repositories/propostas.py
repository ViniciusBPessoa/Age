"""Itens de plano que esperam aprovação."""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncSession


@dataclass(frozen=True)
class ItemPendente:
    id: UUID
    plan_id: UUID
    op: str
    target: str
    # `after` do item. Vazio em remoção, que não tem estado novo.
    payload: dict[str, Any]


async def pendentes(db: AsyncSession, user_id: UUID) -> list[ItemPendente]:
    """O que foi proposto e ainda não foi decidido, na ordem da proposta."""
    linhas = await db.execute(
        text(
            """
            SELECT pi.id, pi.plan_id, pi.op, pi.target, pi.after
            FROM core.plan_items pi
            JOIN core.plans p ON p.id = pi.plan_id
            WHERE p.user_id = :uid
              AND p.status = 'proposed'
              AND pi.status = 'pending'
            ORDER BY p.created_at, pi.sequence
            """
        ),
        {"uid": str(user_id)},
    )
    return [
        ItemPendente(
            id=r[0],
            plan_id=r[1],
            op=r[2],
            target=r[3],
            payload=_como_dict(r[4]),
        )
        for r in linhas.all()
    ]


def _como_dict(after: object) -> dict[str, Any]:
    if after is None:
        return {}
    return after if isinstance(after, dict) else json.loads(str(after))


async def rejeitar(db: AsyncSession, user_id: UUID, ids: Iterable[UUID]) -> None:
    # `IN (...)` com `expanding`, não `ANY(:ids)`: o asyncpg espera uma
    # LISTA Python para um array, e a literal do Postgres (`'{a,b}'`)
    # chega como str e estoura com "a sized iterable container expected
    # (got type 'str')". Foi o que aconteceu no primeiro teste real.
    await db.execute(
        text(
            "UPDATE core.plan_items SET status = 'rejected' "
            "WHERE id IN :ids AND user_id = :uid"
        ).bindparams(bindparam("ids", expanding=True)),
        {"ids": list(ids), "uid": str(user_id)},
    )


async def encerrar_planos_sem_pendencia(db: AsyncSession, user_id: UUID) -> None:
    """Plano sem nada pendente sai de `proposed`.

    Continuaria contando no cabeçalho da agenda, pedindo uma aprovação
    que não tem mais o que aprovar.
    """
    await db.execute(
        text(
            """
            UPDATE core.plans p SET status = 'rejected'
            WHERE p.user_id = :uid AND p.status = 'proposed'
              AND NOT EXISTS (
                  SELECT 1 FROM core.plan_items pi
                  WHERE pi.plan_id = p.id AND pi.status = 'pending'
              )
            """
        ),
        {"uid": str(user_id)},
    )
