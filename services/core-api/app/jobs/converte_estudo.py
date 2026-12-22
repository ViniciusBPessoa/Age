"""Planos de estudo aprovados pela conversa antes de virarem sessão.

    .\\age.ps1 convert-study                 # só mostra
    .\\age.ps1 convert-study gravar <plano>  # grava esse plano

Sem `--gravar` nada é escrito. Com ele, só os planos citados pelo id, e
neles só o que é certo: a regra está em `domain/estudo_antigo.py`. O que
já passou entra como sessão a marcar, porque o Age não sabe se foi feita.

Roda no core-api, com a credencial dele e sob RLS, conta por conta.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from datetime import UTC, datetime
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import text

from app.core.db import system_session, user_session
from app.services import sessoes_do_plano
from app.services.calendar_access import load_policy


async def _contas() -> list[tuple[UUID, str]]:
    async with system_session() as db:
        rows = await db.execute(
            text(
                "SELECT id, email::text FROM core.users "
                "WHERE deleted_at IS NULL ORDER BY created_at"
            )
        )
        return [(r[0], r[1]) for r in rows.all()]


async def mostra(contas: list[tuple[UUID, str]]) -> int:
    """Lista tudo. Devolve quantas sessões dá para criar."""
    total = ficam = 0
    agora = datetime.now(UTC)
    for user_id, email in contas:
        async with user_session(user_id) as db:
            planos = await sessoes_do_plano.antigos(db, user_id)
            tz = ZoneInfo((await load_policy(db, user_id)).timezone)
        ficam += sum(len(d) for c, d in planos.values() if not c)
        if not any(c for c, _ in planos.values()):
            continue
        print(f"\n{email}")
        for plan_id, (certos, duvidas) in planos.items():
            if not certos:
                continue
            total += len(certos)
            print(f"\n  plano {plan_id}")
            for c in certos:
                passou = "  (já passou)" if c.item.fim < agora else ""
                print(
                    f"    sessão  {c.item.inicio.astimezone(tz):%d/%m/%Y %H:%M}  "
                    f"{c.item.titulo}{passou}"
                )
            for d in duvidas:
                print(f"    fica    {d.item.titulo}: {d.porque}")
    if ficam:
        print(f"\n{ficam} eventos de outros planos ficam: nada prova que eram estudo.")
    return total


async def grava(contas: list[tuple[UUID, str]], planos: list[UUID]) -> dict[UUID, int]:
    """Cada plano na própria transação. Zero: não existe ou não há certeza."""
    feitos = dict.fromkeys(planos, 0)
    for user_id, _ in contas:
        for plan_id in planos:
            async with user_session(user_id) as db:
                feitos[plan_id] += await sessoes_do_plano.converter(
                    db, user_id, plan_id
                )
    return feitos


async def _principal(planos: list[UUID]) -> int:
    contas = await _contas()
    if not planos:
        total = await mostra(contas)
        print(f"\n{total} sessões podem ser criadas. Simulação: nada foi gravado.")
        if total:
            print("Para gravar: .\\age.ps1 convert-study gravar <plano> [<plano>...]")
        return 0
    feitos = await grava(contas, planos)
    for plan_id, n in feitos.items():
        print(
            f"plano {plan_id}: {n} sessões criadas" if n else f"plano {plan_id}: nada"
        )
    return 0 if all(feitos.values()) else 1


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="Planos de estudo antigos viram sessão.")
    p.add_argument("--gravar", nargs="+", type=UUID, default=[], metavar="PLANO")
    sys.exit(asyncio.run(_principal(p.parse_args().gravar)))
