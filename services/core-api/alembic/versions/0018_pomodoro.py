"""Pomodoro: o token do aplicativo e o tempo de foco que ele manda.

Revision ID: 0018_pomodoro
Revises: 0017_registro_com_aprovacao

Só cria duas tabelas: nenhuma linha existente muda (ARQUITETURA.md §7.4).
"""

from __future__ import annotations

from alembic import op

revision: str = "0018_pomodoro"
down_revision: str | None = "0017_registro_com_aprovacao"
branch_labels = None
depends_on = None

_UID = "NULLIF(current_setting('app.user_id', true), '')::uuid"


def _rls(tabela: str) -> None:
    op.execute(f"ALTER TABLE core.{tabela} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE core.{tabela} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY own_rows ON core.{tabela} "
        f"USING (user_id = {_UID}) WITH CHECK (user_id = {_UID})"
    )


def upgrade() -> None:
    # Um token por conta: criar outro exige revogar o atual, e revogar é
    # apagar a linha. Só o hash fica aqui.
    op.execute(
        """
        CREATE TABLE core.pomodoro_tokens (
            user_id uuid PRIMARY KEY
                REFERENCES core.users (id) ON DELETE CASCADE,
            token_hash text NOT NULL UNIQUE,
            created_at timestamptz NOT NULL DEFAULT now(),
            last_used_at timestamptz
        )
        """
    )
    _rls("pomodoro_tokens")
    # O worker lê `core` por padrão, e não tem o que fazer com isto.
    op.execute("REVOKE ALL ON core.pomodoro_tokens FROM ai_worker")

    # A chave inclui a conta: o uuid vem do aplicativo, e o mesmo uuid em
    # duas contas não pode colidir nem contar que o outro existe.
    #
    # `item_id` é texto, sem chave estrangeira: aponta para três lugares,
    # e o evento externo não tem uuid. O foco é fato e sobrevive ao item.
    op.execute(
        """
        CREATE TABLE core.focus_sessions (
            user_id uuid NOT NULL REFERENCES core.users (id) ON DELETE CASCADE,
            id uuid NOT NULL,
            item_kind text,
            item_id text,
            started_at timestamptz NOT NULL,
            ended_at timestamptz NOT NULL,
            seconds integer NOT NULL,
            completed boolean NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (user_id, id),
            CONSTRAINT focus_item_valid CHECK (
                (item_kind IS NULL) = (item_id IS NULL)
                AND (item_kind IS NULL
                     OR item_kind IN ('sessao_estudo', 'evento', 'tarefa'))
            ),
            CONSTRAINT focus_time_valid CHECK (
                ended_at >= started_at AND seconds BETWEEN 0 AND 86400
            )
        )
        """
    )
    op.execute(
        "CREATE INDEX focus_sessions_item_idx "
        "ON core.focus_sessions (user_id, item_kind, item_id)"
    )
    op.execute(
        "CREATE INDEX focus_sessions_started_idx "
        "ON core.focus_sessions (user_id, started_at)"
    )
    _rls("focus_sessions")


def downgrade() -> None:
    op.execute("DROP TABLE core.focus_sessions")
    op.execute("DROP TABLE core.pomodoro_tokens")
