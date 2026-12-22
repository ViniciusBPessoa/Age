"""O título automático: o que ele lê e onde fica a sugestão (§6.2.2)."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import Row, text
from sqlalchemy.ext.asyncio import AsyncSession


async def titulo_atual(db: AsyncSession, conversation_id: UUID) -> Row | None:
    """`(título, é automático)`."""
    return (
        await db.execute(
            text(
                """
                SELECT title, title_is_auto FROM core.conversations
                WHERE id = :cid
                """
            ),
            {"cid": str(conversation_id)},
        )
    ).first()


async def primeira_mensagem(db: AsyncSession, conversation_id: UUID) -> bytes | None:
    """Cifrada."""
    row = (
        await db.execute(
            text(
                """
                SELECT content_enc FROM core.messages
                WHERE conversation_id = :cid AND role = 'user'
                  AND deleted_at IS NULL
                ORDER BY created_at ASC LIMIT 1
                """
            ),
            {"cid": str(conversation_id)},
        )
    ).first()
    return row[0] if row else None


async def sugerir(
    db: AsyncSession, user_id: UUID, conversation_id: UUID, *, title: str, source: str
) -> None:
    await db.execute(
        text(
            """
            INSERT INTO ai.title_suggestions
              (conversation_id, user_id, title, source)
            VALUES (:cid, :uid, :title, :source)
            ON CONFLICT (conversation_id) DO UPDATE
              SET title = EXCLUDED.title, source = EXCLUDED.source,
                  applied = false, created_at = now()
            """
        ),
        {
            "cid": str(conversation_id),
            "uid": str(user_id),
            "title": title,
            "source": source,
        },
    )


async def registrar_gasto(
    db: AsyncSession,
    user_id: UUID,
    gasto: tuple[str, str, int, int, int | None, float | None],
) -> None:
    pk, mdl, pt, ct, cached, custo = gasto
    await db.execute(
        text(
            """
            INSERT INTO ai.turn_usage
              (turn_id, user_id, provider_key, model,
               prompt_tokens, completion_tokens,
               cached_prompt_tokens, estimated_cost_usd,
               used_instance_key)
            VALUES (NULL, :uid, :pk, :model, :pt, :ct,
                    :cached, :cost, false)
            """
        ),
        {
            "uid": str(user_id),
            "pk": pk,
            "model": mdl,
            "pt": pt,
            "ct": ct,
            "cached": cached,
            "cost": custo,
        },
    )
