"""O que o turno lê em `core` e grava em `ai` (§2.3.2)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any
from uuid import UUID

from sqlalchemy import Row, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.crypto import cifrar_json, cifrar_texto
from app.ports.llm import Usage


# ---------------------------------------------------------------
# Estado do turno
# ---------------------------------------------------------------
async def reivindicar(
    db: AsyncSession, turn_id: str, user_id: UUID, conversation_id: UUID
) -> bool:
    """`False` se outro worker já pegou, ou se o turno terminou."""
    row = await db.execute(
        text(
            """
            INSERT INTO ai.turns
              (id, user_id, conversation_id, status, started_at)
            VALUES (:tid, :uid, :cid, 'running', now())
            ON CONFLICT (id) DO UPDATE
              SET status = 'running', started_at = now()
              WHERE ai.turns.status = 'queued'
            RETURNING status
            """
        ),
        {"tid": turn_id, "uid": str(user_id), "cid": str(conversation_id)},
    )
    return row.scalar_one_or_none() is not None


async def estado(db: AsyncSession, turn_id: str) -> str | None:
    return (
        await db.execute(
            text("SELECT status FROM ai.turns WHERE id = :tid"), {"tid": turn_id}
        )
    ).scalar_one_or_none()


async def concluir(
    db: AsyncSession,
    turn_id: str,
    *,
    provider_key: str,
    model: str | None,
    usage: Usage,
) -> None:
    await db.execute(
        text(
            """
            UPDATE ai.turns
            SET status='done', finished_at=now(),
                provider_key=:pk, model=:model,
                prompt_tokens=:pt, completion_tokens=:ct
            WHERE id = :tid
            """
        ),
        {
            "tid": turn_id,
            "pk": provider_key,
            "model": model,
            "pt": usage.prompt_tokens,
            "ct": usage.completion_tokens,
        },
    )


async def cancelar(db: AsyncSession, turn_id: str) -> None:
    await db.execute(
        text(
            "UPDATE ai.turns SET status='cancelled', finished_at=now() WHERE id = :tid"
        ),
        {"tid": turn_id},
    )


async def falhar(db: AsyncSession, turn_id: str, code: str) -> None:
    await db.execute(
        text(
            "UPDATE ai.turns SET status='failed', finished_at=now(), "
            "error_code=:code WHERE id = :tid"
        ),
        {"tid": turn_id, "code": code},
    )


# ---------------------------------------------------------------
# O que o turno lê
# ---------------------------------------------------------------
async def mensagem_existe(db: AsyncSession, message_id: str) -> bool:
    achou = await db.execute(
        text("SELECT 1 FROM core.messages WHERE id = :mid"), {"mid": message_id}
    )
    return achou.first() is not None


async def modelo_da_conversa(db: AsyncSession, conversation_id: UUID) -> Row | None:
    """`(modelo, provedor)` escolhidos na conversa."""
    return (
        await db.execute(
            text("SELECT model, provider_key FROM core.conversations WHERE id = :cid"),
            {"cid": str(conversation_id)},
        )
    ).first()


async def mensagens(db: AsyncSession, conversation_id: UUID) -> Sequence[Row]:
    """Na ordem, com o conteúdo ainda cifrado."""
    rows = await db.execute(
        text(
            """
            SELECT id, role, content_enc, tool_calls_enc, tool_call_id
            FROM core.messages
            WHERE conversation_id = :cid AND deleted_at IS NULL
            ORDER BY created_at ASC
            """
        ),
        {"cid": str(conversation_id)},
    )
    return rows.all()


async def anexos(db: AsyncSession, conversation_id: UUID) -> Sequence[Row]:
    rows = await db.execute(
        text(
            """
            SELECT message_id, media_type, data_enc, filename, extracted_text_enc
            FROM core.message_attachments
            WHERE conversation_id = :cid
              AND message_id IS NOT NULL
              AND (data_enc IS NOT NULL OR extracted_text_enc IS NOT NULL)
            ORDER BY message_id, position ASC
            """
        ),
        {"cid": str(conversation_id)},
    )
    return rows.all()


async def tem_imagem(db: AsyncSession, conversation_id: UUID) -> bool:
    row = (
        await db.execute(
            text(
                """
                SELECT 1 FROM core.message_attachments
                WHERE conversation_id = :cid
                  AND message_id IS NOT NULL
                  AND media_type <> 'application/pdf'
                LIMIT 1
                """
            ),
            {"cid": str(conversation_id)},
        )
    ).first()
    return row is not None


async def resumo(db: AsyncSession, conversation_id: UUID) -> str | None:
    row = (
        await db.execute(
            text(
                """
                SELECT summary FROM core.conversation_summaries
                WHERE conversation_id = :cid
                ORDER BY created_at DESC LIMIT 1
                """
            ),
            {"cid": str(conversation_id)},
        )
    ).first()
    return row[0] if row else None


async def fuso(db: AsyncSession, user_id: UUID) -> str:
    row = (
        await db.execute(
            text("SELECT timezone FROM core.users WHERE id = :uid"),
            {"uid": str(user_id)},
        )
    ).first()
    return row[0] if row else "America/Sao_Paulo"


async def preferencias(db: AsyncSession, user_id: UUID) -> dict[str, Any]:
    row = (
        (
            await db.execute(
                text(
                    """
                SELECT session_min, session_max, break_min,
                       max_hours_per_day, buffer_min, working_hours,
                       blocked_windows, preferred_study_times
                FROM core.user_preferences WHERE user_id = :uid
                """
                ),
                {"uid": str(user_id)},
            )
        )
        .mappings()
        .first()
    )
    return dict(row) if row else {}


# ---------------------------------------------------------------
# O que o turno grava
# ---------------------------------------------------------------
async def guardar_rascunho(
    db: AsyncSession,
    turn_id: str,
    user_id: UUID,
    conversation_id: UUID,
    *,
    resumo: str,
    itens: str,
) -> None:
    await db.execute(
        text(
            """
            INSERT INTO ai.plan_drafts
              (turn_id, user_id, conversation_id, summary, items)
            VALUES (:tid, :uid, :cid, :summary, CAST(:items AS json))
            """
        ),
        {
            "tid": turn_id,
            "uid": str(user_id),
            "cid": str(conversation_id),
            "summary": resumo,
            "items": itens,
        },
    )


async def gravar_resposta(
    db: AsyncSession,
    *,
    turn_id: str,
    user_id: UUID,
    conversation_id: UUID,
    text_content: str,
    provider_key: str,
    model: str | None,
    usage: Usage,
    cost_usd: float | None,
    used_instance_key: bool,
    fontes: list[dict] | None = None,
) -> UUID:
    """Grava a saída do turno no schema `ai`.

    **Não** escreve em `core.messages` nem em `core.conversations`: o
    worker só tem SELECT ali (§2.3.2). Quem copia para `core` é o
    core-api, que é o dono daquele schema.

    Essa separação pareceu burocracia até o Postgres recusar a escrita
    na primeira execução real: `permission denied for table
    conversations`. O GRANT estava certo; o código estava errado.
    """
    row = await db.execute(
        text(
            """
            INSERT INTO ai.turn_outputs
              (turn_id, user_id, conversation_id, role, content_enc,
               sequence, provider_key, model, tool_calls_enc)
            VALUES (:tid, :uid, :cid, 'assistant', :content, 0, :pk,
                    :model, :fontes)
            RETURNING id
            """
        ),
        {
            "tid": turn_id,
            "uid": str(user_id),
            "cid": str(conversation_id),
            # Cifrado com `conv:<user_id>`, o contexto de `core.messages`:
            # o dreno do core-api copia o blob sem decifrar.
            "content": cifrar_texto(user_id, text_content),
            "pk": provider_key,
            "model": model,
            # As fontes da busca viajam na coluna `tool_calls`, que já
            # é copiada para `core.messages` pelo dreno. Reusar a coluna
            # evita migration para um dado que aparece em uma mensagem
            # a cada muitas — e o formato é discriminado por chave, então
            # quem lê sabe o que é.
            "fontes": cifrar_json(user_id, {"fontes": fontes}) if fontes else None,
        },
    )
    output_id = row.scalar_one()

    await db.execute(
        text(
            """
            INSERT INTO ai.turn_usage
              (turn_id, user_id, provider_key, model,
               prompt_tokens, completion_tokens, cached_prompt_tokens,
               estimated_cost_usd, used_instance_key)
            VALUES (:tid, :uid, :pk, :model, :pt, :ct, :cached,
                    :cost, :inst)
            """
        ),
        {
            "tid": turn_id,
            "uid": str(user_id),
            "pk": provider_key,
            "model": model or "?",
            "pt": usage.prompt_tokens,
            "ct": usage.completion_tokens,
            # A evidência do desconto de cache, para o custo poder ser
            # auditado contra os tokens que o geraram.
            "cached": usage.cached_prompt_tokens,
            "cost": cost_usd,
            # De quem foi o custo. É o que a consulta da cota filtra:
            # sem isto, turnos pagos pela chave do próprio usuário
            # descontariam da cota do operador.
            "inst": used_instance_key,
        },
    )
    return output_id
