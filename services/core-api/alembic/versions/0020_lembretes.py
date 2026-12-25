"""Lembrete antes do compromisso, só para quem liga (§5.12).

Revision ID: 0020_lembretes
Revises: 0019_series_e_provas

Só cria três tabelas.

`reminder_settings` tem uma política a mais: o processo que envia precisa
saber de quais contas cuidar, e o RLS, com razão, não o deixa listar. Ela
não guarda nada além de "quantos minutos antes", então ler sem usuário não
conta nada de ninguém. Compromisso e aparelho continuam só com o dono.
"""

from __future__ import annotations

from alembic import op

revision: str = "0020_lembretes"
down_revision: str | None = "0019_series_e_provas"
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
    op.execute(f"REVOKE ALL ON core.{tabela} FROM ai_worker")


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE core.reminder_settings (
            user_id uuid PRIMARY KEY
                REFERENCES core.users (id) ON DELETE CASCADE,
            minutes integer NOT NULL
                CONSTRAINT reminder_minutes_valid
                CHECK (minutes BETWEEN 1 AND 1440),
            updated_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    _rls("reminder_settings")
    op.execute(
        f"CREATE POLICY varredura ON core.reminder_settings "
        f"FOR SELECT USING ({_UID} IS NULL)"
    )

    # O endereço de entrega e as chaves do aparelho, cifrados: quem os tem
    # sabe para onde mandar. `login_family` prende o aparelho ao login:
    # saiu da conta, não chega mais nada ali.
    op.execute(
        """
        CREATE TABLE core.push_devices (
            id uuid PRIMARY KEY DEFAULT ext.gen_random_uuid(),
            user_id uuid NOT NULL REFERENCES core.users (id) ON DELETE CASCADE,
            login_family uuid NOT NULL,
            endpoint_hash text NOT NULL,
            subscription_enc bytea NOT NULL,
            server_key text NOT NULL,
            label text,
            created_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (user_id, endpoint_hash)
        )
        """
    )
    _rls("push_devices")

    # Marcado antes de enviar: dois processos ao mesmo tempo, um só avisa.
    # Com o horário na chave, compromisso remarcado avisa de novo.
    op.execute(
        """
        CREATE TABLE core.reminders_sent (
            user_id uuid NOT NULL REFERENCES core.users (id) ON DELETE CASCADE,
            event_ref text NOT NULL,
            starts_at timestamptz NOT NULL,
            sent_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (user_id, event_ref, starts_at)
        )
        """
    )
    _rls("reminders_sent")


def downgrade() -> None:
    op.execute("DROP TABLE core.reminders_sent")
    op.execute("DROP TABLE core.push_devices")
    op.execute("DROP TABLE core.reminder_settings")
