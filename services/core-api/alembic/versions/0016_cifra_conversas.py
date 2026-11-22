"""Conteúdo de conversa cifrado em repouso

Revision ID: 0016_cifra_conversas
Revises: 0015_cor_do_evento
Create Date: 2026-11-22

Cifra com AES-256-GCM (chave derivada da MASTER_KEY, contexto
`conv:<user_id>`, ver `app/core/crypto.py`):

    core.messages              content, tool_calls  -> content_enc, tool_calls_enc
    core.message_attachments   data, extracted_text -> data_enc, extracted_text_enc

As colunas em claro SAEM, e com elas o índice GIN de busca por texto:
não existe busca no banco sobre texto cifrado. A busca passa a decifrar
na aplicação (`api/conversations.py`).

## Por que tudo numa migration só, e não migration + script + migration

Numa transação só, ou tudo fica cifrado e as colunas em claro somem, ou
nada muda. Com um script no meio, uma falha deixaria o banco com metade
cifrada e o código sem saber qual metade.

## RLS: por que `NO FORCE` durante a migration

As tabelas têm `FORCE ROW LEVEL SECURITY`, que vale até para o dono.
Sem `app.user_id`, as políticas estritas não mostram linha nenhuma, e um
UPDATE "de manutenção" mudaria zero linhas sem erro, deixando a
migration "aplicada" com tudo em claro. Aqui o `age_owner`, que é dono
das tabelas, tira o FORCE dentro da transação, faz o trabalho, CONFERE
as contagens e devolve o FORCE. O `ALTER TABLE` trava a tabela até o
commit, então nenhuma outra sessão vê a janela sem FORCE.

Precisa da MASTER_KEY no ambiente: roda dentro do container do core-api.
"""

from __future__ import annotations

import os
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0016_cifra_conversas"
down_revision: str | None = "0015_cor_do_evento"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABELAS = ("messages", "message_attachments")


def _cofre():
    from app.core.crypto import SecretBox, conversa_context

    chave = os.environ.get("MASTER_KEY", "")
    if len(chave) < 32:
        raise RuntimeError(
            "MASTER_KEY ausente: rode a migration no container do core-api"
        )
    return SecretBox(chave), conversa_context


def _sem_force(conn) -> None:
    for t in _TABELAS:
        conn.execute(sa.text(f"ALTER TABLE core.{t} NO FORCE ROW LEVEL SECURITY"))


def _com_force(conn) -> None:
    for t in _TABELAS:
        conn.execute(sa.text(f"ALTER TABLE core.{t} FORCE ROW LEVEL SECURITY"))


def _conta(conn, sql: str) -> int:
    return conn.execute(sa.text(sql)).scalar_one()


def _confere(rotulo: str, antes: int, depois: int) -> None:
    if antes != depois:
        # `raise` desfaz a transação inteira: nada fica pela metade.
        raise RuntimeError(
            f"{rotulo}: {antes} linhas antes, {depois} depois. Abortado."
        )


def upgrade() -> None:
    conn = op.get_bind()
    box, ctx = _cofre()
    _sem_force(conn)

    op.add_column("messages", sa.Column("content_enc", sa.LargeBinary()), schema="core")
    op.add_column(
        "messages", sa.Column("tool_calls_enc", sa.LargeBinary()), schema="core"
    )
    op.add_column(
        "message_attachments", sa.Column("data_enc", sa.LargeBinary()), schema="core"
    )
    op.add_column(
        "message_attachments",
        sa.Column("extracted_text_enc", sa.LargeBinary()),
        schema="core",
    )

    # --- mensagens ---
    com_texto = _conta(
        conn, "SELECT count(*) FROM core.messages WHERE content IS NOT NULL"
    )
    com_tools = _conta(
        conn, "SELECT count(*) FROM core.messages WHERE tool_calls IS NOT NULL"
    )
    # `tool_calls::text`: o JSON como foi gravado, sem passar por dict.
    linhas = conn.execute(
        sa.text(
            "SELECT id, user_id, content, tool_calls::text FROM core.messages "
            "WHERE content IS NOT NULL OR tool_calls IS NOT NULL"
        )
    ).all()
    for mid, uid, conteudo, tools in linhas:
        c = ctx(uid)
        conn.execute(
            sa.text(
                "UPDATE core.messages SET content_enc = :c, tool_calls_enc = :t "
                "WHERE id = :id"
            ),
            {
                "id": mid,
                "c": box.encrypt(conteudo, c) if conteudo is not None else None,
                "t": box.encrypt(tools, c) if tools is not None else None,
            },
        )
    _confere(
        "messages.content",
        com_texto,
        _conta(
            conn, "SELECT count(*) FROM core.messages WHERE content_enc IS NOT NULL"
        ),
    )
    _confere(
        "messages.tool_calls",
        com_tools,
        _conta(
            conn, "SELECT count(*) FROM core.messages WHERE tool_calls_enc IS NOT NULL"
        ),
    )

    # --- anexos: um por vez, porque cada um pode ter 5 MB ---
    com_dados = _conta(
        conn, "SELECT count(*) FROM core.message_attachments WHERE data IS NOT NULL"
    )
    com_extraido = _conta(
        conn,
        "SELECT count(*) FROM core.message_attachments "
        "WHERE extracted_text IS NOT NULL",
    )
    ids = (
        conn.execute(
            sa.text(
                "SELECT id FROM core.message_attachments "
                "WHERE data IS NOT NULL OR extracted_text IS NOT NULL"
            )
        )
        .scalars()
        .all()
    )
    for aid in ids:
        uid, dados, extraido = conn.execute(
            sa.text(
                "SELECT user_id, data, extracted_text FROM core.message_attachments "
                "WHERE id = :id"
            ),
            {"id": aid},
        ).one()
        c = ctx(uid)
        conn.execute(
            sa.text(
                "UPDATE core.message_attachments "
                "SET data_enc = :d, extracted_text_enc = :e WHERE id = :id"
            ),
            {
                "id": aid,
                "d": box.encrypt_bytes(bytes(dados), c) if dados is not None else None,
                "e": box.encrypt(extraido, c) if extraido is not None else None,
            },
        )
    _confere(
        "message_attachments.data",
        com_dados,
        _conta(
            conn,
            "SELECT count(*) FROM core.message_attachments WHERE data_enc IS NOT NULL",
        ),
    )
    _confere(
        "message_attachments.extracted_text",
        com_extraido,
        _conta(
            conn,
            "SELECT count(*) FROM core.message_attachments "
            "WHERE extracted_text_enc IS NOT NULL",
        ),
    )

    # As duas regras de integridade dos anexos citam as colunas em claro.
    # `DROP COLUMN` apagaria as duas JUNTO, sem erro nem aviso (foi o que
    # aconteceu na primeira versão desta migration, e só os testes de
    # constraint perceberam). Então elas saem explicitamente aqui e
    # voltam, as mesmas regras, sobre as colunas cifradas.
    _troca_constraints(conn, "data_enc", "extracted_text_enc")

    # O índice GIN de `to_tsvector(content)` cai junto com a coluna.
    op.drop_column("messages", "content", schema="core")
    op.drop_column("messages", "tool_calls", schema="core")
    op.drop_column("message_attachments", "data", schema="core")
    op.drop_column("message_attachments", "extracted_text", schema="core")

    _com_force(conn)


def _troca_constraints(conn, dados: str, texto: str) -> None:
    """Recria as regras dos anexos apontando para `dados` e `texto`."""
    for nome in ("ck_attachment_tem_conteudo", "ck_attachment_pdf_tem_texto"):
        conn.execute(
            sa.text(
                f"ALTER TABLE core.message_attachments DROP CONSTRAINT IF EXISTS {nome}"
            )
        )
    conn.execute(
        sa.text(
            "ALTER TABLE core.message_attachments ADD CONSTRAINT "
            f"ck_attachment_tem_conteudo CHECK ({dados} IS NOT NULL "
            "OR storage_key IS NOT NULL)"
        )
    )
    conn.execute(
        sa.text(
            "ALTER TABLE core.message_attachments ADD CONSTRAINT "
            "ck_attachment_pdf_tem_texto CHECK (media_type <> 'application/pdf' "
            f"OR {texto} IS NOT NULL)"
        )
    )


def downgrade() -> None:
    """Decifra de volta para as colunas em claro (precisa da mesma MASTER_KEY)."""
    conn = op.get_bind()
    box, ctx = _cofre()
    _sem_force(conn)

    op.add_column("messages", sa.Column("content", sa.Text()), schema="core")
    op.add_column("messages", sa.Column("tool_calls", sa.JSON()), schema="core")
    op.add_column(
        "message_attachments", sa.Column("data", sa.LargeBinary()), schema="core"
    )
    op.add_column(
        "message_attachments", sa.Column("extracted_text", sa.Text()), schema="core"
    )

    for mid, uid, conteudo, tools in conn.execute(
        sa.text("SELECT id, user_id, content_enc, tool_calls_enc FROM core.messages")
    ).all():
        c = ctx(uid)
        conn.execute(
            sa.text(
                "UPDATE core.messages SET content = :c, tool_calls = CAST(:t AS json) "
                "WHERE id = :id"
            ),
            {
                "id": mid,
                "c": box.decrypt(bytes(conteudo), c) if conteudo is not None else None,
                "t": box.decrypt(bytes(tools), c) if tools is not None else None,
            },
        )
    for aid in conn.execute(
        sa.text("SELECT id FROM core.message_attachments")
    ).scalars():
        uid, dados, extraido = conn.execute(
            sa.text(
                "SELECT user_id, data_enc, extracted_text_enc "
                "FROM core.message_attachments WHERE id = :id"
            ),
            {"id": aid},
        ).one()
        c = ctx(uid)
        conn.execute(
            sa.text(
                "UPDATE core.message_attachments SET data = :d, extracted_text = :e "
                "WHERE id = :id"
            ),
            {
                "id": aid,
                "d": box.decrypt_bytes(bytes(dados), c) if dados is not None else None,
                "e": box.decrypt(bytes(extraido), c) if extraido is not None else None,
            },
        )

    _troca_constraints(conn, "data", "extracted_text")
    op.drop_column("messages", "content_enc", schema="core")
    op.drop_column("messages", "tool_calls_enc", schema="core")
    op.drop_column("message_attachments", "data_enc", schema="core")
    op.drop_column("message_attachments", "extracted_text_enc", schema="core")
    op.execute(
        "CREATE INDEX IF NOT EXISTS messages_content_fts_idx ON core.messages "
        "USING gin (to_tsvector('simple', coalesce(content, '')))"
    )
    _com_force(conn)
