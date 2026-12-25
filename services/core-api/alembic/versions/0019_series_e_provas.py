"""Séries na agenda nativa e provas como item próprio.

Revision ID: 0019_series_e_provas
Revises: 0018_pomodoro

Só acrescenta: nenhuma linha existente muda (ARQUITETURA.md §5.5.1 e §5.11).

- `recurrence_parent_id` existia desde a 0006 e ninguém gravava. Passa a
  dizer a qual série o compromisso pertence.
- A prova não guarda data: ela é a do compromisso ligado. Com duas datas,
  arrastar a prova na agenda deixaria uma das duas mentindo.
"""

from __future__ import annotations

from alembic import op

revision: str = "0019_series_e_provas"
down_revision: str | None = "0018_pomodoro"
branch_labels = None
depends_on = None

_UID = "NULLIF(current_setting('app.user_id', true), '')::uuid"


def upgrade() -> None:
    op.execute(
        "CREATE INDEX local_events_series_idx "
        "ON core.local_events (user_id, recurrence_parent_id) "
        "WHERE recurrence_parent_id IS NOT NULL"
    )
    op.execute(
        """
        CREATE TABLE core.exams (
            id uuid PRIMARY KEY DEFAULT ext.gen_random_uuid(),
            user_id uuid NOT NULL REFERENCES core.users (id) ON DELETE CASCADE,
            event_id uuid NOT NULL UNIQUE
                REFERENCES core.local_events (id) ON DELETE CASCADE,
            subject text NOT NULL,
            weight numeric(5, 2),
            created_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT exams_subject_valid
                CHECK (char_length(subject) BETWEEN 1 AND 200),
            CONSTRAINT exams_weight_valid
                CHECK (weight IS NULL OR (weight > 0 AND weight <= 100))
        )
        """
    )
    op.execute("CREATE INDEX exams_user_idx ON core.exams (user_id)")
    op.execute("ALTER TABLE core.exams ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE core.exams FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY own_rows ON core.exams "
        f"USING (user_id = {_UID}) WITH CHECK (user_id = {_UID})"
    )
    # O worker pergunta ao core-api, que confere o dono.
    op.execute("REVOKE ALL ON core.exams FROM ai_worker")


def downgrade() -> None:
    op.execute("DROP TABLE core.exams")
    op.execute("DROP INDEX core.local_events_series_idx")
