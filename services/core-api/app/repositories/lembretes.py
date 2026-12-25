"""Lembretes: a escolha da conta, os aparelhos e o que já foi avisado."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import Row, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.lembretes import Lembrete
from app.repositories.resultado import linhas_afetadas


async def contas_com_lembrete(db: AsyncSession) -> list[UUID]:
    """Sem usuário na sessão: é a política `varredura` que deixa."""
    return list(
        (await db.scalars(text("SELECT user_id FROM core.reminder_settings"))).all()
    )


async def minutos(db: AsyncSession, user_id: UUID) -> int | None:
    return await db.scalar(
        text("SELECT minutes FROM core.reminder_settings WHERE user_id = :uid"),
        {"uid": str(user_id)},
    )


async def definir(db: AsyncSession, user_id: UUID, antes: int | None) -> None:
    if antes is None:
        await db.execute(
            text("DELETE FROM core.reminder_settings WHERE user_id = :uid"),
            {"uid": str(user_id)},
        )
        return
    await db.execute(
        text(
            """
            INSERT INTO core.reminder_settings (user_id, minutes)
            VALUES (:uid, :min)
            ON CONFLICT (user_id)
            DO UPDATE SET minutes = :min, updated_at = now()
            """
        ),
        {"uid": str(user_id), "min": antes},
    )


# Só o aparelho cujo login ainda vale. O refresh troca a sessão a cada uso
# e mantém a família, então é ela que diz se a pessoa saiu.
_LOGADO = """
    EXISTS (SELECT 1 FROM core.sessions s
            WHERE s.user_id = d.user_id AND s.token_family_id = d.login_family
              AND s.revoked_at IS NULL AND s.expires_at > now())
"""


async def aparelhos(db: AsyncSession, user_id: UUID) -> Sequence[Row]:
    rows = await db.execute(
        text(
            f"""
            SELECT d.id, d.endpoint_hash, d.subscription_enc, d.server_key,
                   d.label, d.created_at
            FROM core.push_devices d
            WHERE d.user_id = :uid AND {_LOGADO}
            ORDER BY d.created_at
            """
        ),
        {"uid": str(user_id)},
    )
    return rows.all()


async def guardar_aparelho(
    db: AsyncSession,
    user_id: UUID,
    *,
    sessao: UUID,
    endpoint_hash: str,
    inscricao: bytes,
    chave: str,
    rotulo: str | None,
) -> None:
    await db.execute(
        text(
            """
            INSERT INTO core.push_devices
              (user_id, login_family, endpoint_hash, subscription_enc,
               server_key, label)
            SELECT :uid, s.token_family_id, :hash, :inscricao, :chave, :rotulo
            FROM core.sessions s WHERE s.id = :sid AND s.user_id = :uid
            ON CONFLICT (user_id, endpoint_hash) DO UPDATE SET
              login_family = EXCLUDED.login_family,
              subscription_enc = EXCLUDED.subscription_enc,
              server_key = EXCLUDED.server_key, label = EXCLUDED.label
            """
        ),
        {
            "uid": str(user_id),
            "sid": str(sessao),
            "hash": endpoint_hash,
            "inscricao": inscricao,
            "chave": chave,
            "rotulo": rotulo,
        },
    )


async def tirar_aparelho(db: AsyncSession, user_id: UUID, aparelho: UUID) -> bool:
    saiu = await db.execute(
        text("DELETE FROM core.push_devices WHERE id = :id AND user_id = :uid"),
        {"id": str(aparelho), "uid": str(user_id)},
    )
    return linhas_afetadas(saiu) > 0


async def tirar_deslogados(db: AsyncSession, user_id: UUID) -> None:
    await db.execute(
        text(
            f"DELETE FROM core.push_devices d WHERE d.user_id = :uid AND NOT {_LOGADO}"
        ),
        {"uid": str(user_id)},
    )


@dataclass(frozen=True)
class Conta:
    fuso: str
    minutos: int


async def conta(db: AsyncSession, user_id: UUID) -> Conta | None:
    row = (
        await db.execute(
            text(
                """
                SELECT u.timezone, r.minutes
                FROM core.users u JOIN core.reminder_settings r ON r.user_id = u.id
                WHERE u.id = :uid AND u.deleted_at IS NULL
                """
            ),
            {"uid": str(user_id)},
        )
    ).first()
    return Conta(fuso=row.timezone, minutos=row.minutes) if row else None


async def pegar_devidos(
    db: AsyncSession, user_id: UUID, *, agora: datetime, ate: datetime
) -> list[Lembrete]:
    """Marca como avisado e devolve o que acabou de marcar.

    Compromisso criado já dentro do prazo não avisa: a pessoa acabou de
    escrevê-lo. Dia inteiro também não, porque não tem hora.
    """
    rows = await db.execute(
        text(
            """
            WITH perto AS (
                SELECT id::text AS ref, title, start_at, location
                FROM core.local_events
                WHERE user_id = :uid AND deleted_at IS NULL AND NOT all_day
                  AND start_at > CAST(:agora AS timestamptz)
                  AND start_at <= CAST(:ate AS timestamptz)
                  AND created_at < start_at
                      - (CAST(:ate AS timestamptz) - CAST(:agora AS timestamptz))
            ), novos AS (
                INSERT INTO core.reminders_sent (user_id, event_ref, starts_at)
                SELECT :uid, ref, start_at FROM perto
                ON CONFLICT DO NOTHING
                RETURNING event_ref, starts_at
            )
            SELECT p.ref, p.title, p.start_at, p.location
            FROM perto p JOIN novos n
              ON n.event_ref = p.ref AND n.starts_at = p.start_at
            ORDER BY p.start_at
            """
        ),
        {"uid": str(user_id), "agora": agora, "ate": ate},
    )
    return [
        Lembrete(evento=r.ref, titulo=r.title, inicio=r.start_at, local=r.location)
        for r in rows.all()
    ]


async def devolver(db: AsyncSession, user_id: UUID, lembrete: Lembrete) -> None:
    """Não chegou a nenhum aparelho: a próxima rodada tenta de novo."""
    await db.execute(
        text(
            "DELETE FROM core.reminders_sent WHERE user_id = :uid "
            "AND event_ref = :ref AND starts_at = :inicio"
        ),
        {
            "uid": str(user_id),
            "ref": lembrete.evento,
            "inicio": lembrete.inicio,
        },
    )


async def esquecer_antigos(db: AsyncSession, user_id: UUID) -> None:
    await db.execute(
        text(
            "DELETE FROM core.reminders_sent "
            "WHERE user_id = :uid AND starts_at < now() - interval '7 days'"
        ),
        {"uid": str(user_id)},
    )
