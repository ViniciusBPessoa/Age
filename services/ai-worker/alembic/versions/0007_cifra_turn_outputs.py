"""Saídas de turno cifradas em repouso

Revision ID: 0007_cifra_turn_outputs
Revises: 0006_usage_cache_e_titulo
Create Date: 2026-11-22

`ai.turn_outputs.content` e `tool_calls` passam a `content_enc` e
`tool_calls_enc`, cifrados com o MESMO contexto de `core.messages`
(`conv:<user_id>`). É isso que deixa o dreno do core-api (`turn_sync`)
copiar uma tabela para a outra em SQL puro, sem decifrar no caminho.

Mesmo desenho da `0016_cifra_conversas` do core-api: tudo numa
transação, `NO FORCE ROW LEVEL SECURITY` só durante o trabalho (o
`age_owner` é dono da tabela), contagens conferidas antes de apagar as
colunas em claro. Precisa da MASTER_KEY: roda no container do worker.
"""

from __future__ import annotations

import os
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0007_cifra_turn_outputs"
down_revision: str | None = "0006_usage_cache_e_titulo"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _cofre():
    from app.crypto import SecretBox, conversa_context

    chave = os.environ.get("MASTER_KEY", "")
    if len(chave) < 32:
        raise RuntimeError(
            "MASTER_KEY ausente: rode a migration no container do worker"
        )
    return SecretBox(chave), conversa_context


def _conta(conn, sql: str) -> int:
    return conn.execute(sa.text(sql)).scalar_one()


def upgrade() -> None:
    conn = op.get_bind()
    box, ctx = _cofre()
    conn.execute(sa.text("ALTER TABLE ai.turn_outputs NO FORCE ROW LEVEL SECURITY"))

    op.add_column(
        "turn_outputs", sa.Column("content_enc", sa.LargeBinary()), schema="ai"
    )
    op.add_column(
        "turn_outputs", sa.Column("tool_calls_enc", sa.LargeBinary()), schema="ai"
    )

    com_texto = _conta(
        conn, "SELECT count(*) FROM ai.turn_outputs WHERE content IS NOT NULL"
    )
    com_tools = _conta(
        conn, "SELECT count(*) FROM ai.turn_outputs WHERE tool_calls IS NOT NULL"
    )
    linhas = conn.execute(
        sa.text(
            "SELECT id, user_id, content, tool_calls::text FROM ai.turn_outputs "
            "WHERE content IS NOT NULL OR tool_calls IS NOT NULL"
        )
    ).all()
    for oid, uid, conteudo, tools in linhas:
        c = ctx(uid)
        conn.execute(
            sa.text(
                "UPDATE ai.turn_outputs SET content_enc = :c, tool_calls_enc = :t "
                "WHERE id = :id"
            ),
            {
                "id": oid,
                "c": box.encrypt(conteudo, c) if conteudo is not None else None,
                "t": box.encrypt(tools, c) if tools is not None else None,
            },
        )

    for rotulo, antes, coluna in (
        ("content", com_texto, "content_enc"),
        ("tool_calls", com_tools, "tool_calls_enc"),
    ):
        depois = _conta(
            conn, f"SELECT count(*) FROM ai.turn_outputs WHERE {coluna} IS NOT NULL"
        )
        if antes != depois:
            raise RuntimeError(
                f"turn_outputs.{rotulo}: {antes} linhas antes, "
                f"{depois} depois. Abortado."
            )

    op.drop_column("turn_outputs", "content", schema="ai")
    op.drop_column("turn_outputs", "tool_calls", schema="ai")
    conn.execute(sa.text("ALTER TABLE ai.turn_outputs FORCE ROW LEVEL SECURITY"))


def downgrade() -> None:
    conn = op.get_bind()
    box, ctx = _cofre()
    conn.execute(sa.text("ALTER TABLE ai.turn_outputs NO FORCE ROW LEVEL SECURITY"))
    op.add_column("turn_outputs", sa.Column("content", sa.Text()), schema="ai")
    op.add_column("turn_outputs", sa.Column("tool_calls", sa.JSON()), schema="ai")
    for oid, uid, conteudo, tools in conn.execute(
        sa.text("SELECT id, user_id, content_enc, tool_calls_enc FROM ai.turn_outputs")
    ).all():
        c = ctx(uid)
        conn.execute(
            sa.text(
                "UPDATE ai.turn_outputs "
                "SET content = :c, tool_calls = CAST(:t AS json) WHERE id = :id"
            ),
            {
                "id": oid,
                "c": box.decrypt(bytes(conteudo), c) if conteudo is not None else None,
                "t": box.decrypt(bytes(tools), c) if tools is not None else None,
            },
        )
    op.drop_column("turn_outputs", "content_enc", schema="ai")
    op.drop_column("turn_outputs", "tool_calls_enc", schema="ai")
    conn.execute(sa.text("ALTER TABLE ai.turn_outputs FORCE ROW LEVEL SECURITY"))
