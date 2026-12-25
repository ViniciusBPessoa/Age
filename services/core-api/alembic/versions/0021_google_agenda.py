"""Google Agenda: o que faltava nas tabelas externas (§3.2.5).

Revision ID: 0021_google_agenda
Revises: 0020_lembretes

As tabelas externas existem desde a 0006 e nunca tiveram linha: nenhum
adaptador externo existia. Mudar regra delas não toca em dado de ninguém.

- O id do evento só é único dentro da agenda dele. O mesmo compromisso em
  duas agendas se sobrescrevia.
- Título para o assistente nasce DESLIGADO: um convite é escrito por
  qualquer pessoa, e o texto iria para o provedor de LLM.
- O `ai_worker` perde a leitura destas tabelas. Ele pergunta ao core-api,
  que sabe o que pode contar.
- `calendar_sync_queue` diz a quem o core-worker deve atender, sem dizer
  mais nada. O gatilho em `local_events` adianta a vez de quem espelha: é o
  único jeito de aprovar, arrastar, editar e desfazer valerem todos, sem
  cada um precisar lembrar.
"""

from __future__ import annotations

from alembic import op

revision: str = "0021_google_agenda"
down_revision: str | None = "0020_lembretes"
branch_labels = None
depends_on = None

_UID = "NULLIF(current_setting('app.user_id', true), '')::uuid"
_SO_DO_CORE = (
    "calendar_connections",
    "calendar_selections",
    "calendar_sync_state",
    "events_shadow",
    "calendar_mirrors",
    "calendar_sync_queue",
)


def _rls(tabela: str) -> None:
    op.execute(f"ALTER TABLE core.{tabela} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE core.{tabela} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY own_rows ON core.{tabela} "
        f"USING (user_id = {_UID}) WITH CHECK (user_id = {_UID})"
    )


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE core.events_shadow
            DROP CONSTRAINT shadow_event_unique,
            ADD CONSTRAINT shadow_event_unique UNIQUE
                (connection_id, external_calendar_id, external_event_id),
            ADD COLUMN busy boolean NOT NULL DEFAULT true,
            ADD COLUMN by_someone_else boolean NOT NULL DEFAULT false,
            ADD COLUMN link text
        """
    )
    op.execute(
        "ALTER TABLE core.calendar_selections "
        "ALTER COLUMN send_titles_to_llm SET DEFAULT false, "
        "ADD COLUMN shared boolean NOT NULL DEFAULT false"
    )
    op.execute(
        """
        ALTER TABLE core.calendar_connections
            ADD COLUMN scopes text NOT NULL DEFAULT '',
            ADD COLUMN calendars_listed_at timestamptz,
            ADD COLUMN mirror_enabled boolean NOT NULL DEFAULT false,
            ADD COLUMN mirror_calendar_id text,
            ADD COLUMN mirror_cursor text,
            ADD COLUMN mirror_paused text,
            ADD CONSTRAINT connection_account_unique
                UNIQUE (user_id, provider_key, account_label),
            ADD CONSTRAINT mirror_paused_valid CHECK (
                mirror_paused IS NULL
                OR mirror_paused IN ('calendar_gone', 'many_deleted'))
        """
    )
    op.execute(
        """
        CREATE TABLE core.calendar_mirrors (
            connection_id uuid NOT NULL
                REFERENCES core.calendar_connections (id) ON DELETE CASCADE,
            event_id uuid NOT NULL
                REFERENCES core.local_events (id) ON DELETE CASCADE,
            user_id uuid NOT NULL REFERENCES core.users (id) ON DELETE CASCADE,
            external_event_id text NOT NULL,
            etag text,
            -- A `version` do compromisso que está no Google. Outra: falta enviar.
            sent_version integer NOT NULL,
            PRIMARY KEY (connection_id, event_id),
            UNIQUE (connection_id, external_event_id)
        )
        """
    )
    _rls("calendar_mirrors")
    op.execute(
        """
        CREATE TABLE core.calendar_sync_queue (
            connection_id uuid PRIMARY KEY
                REFERENCES core.calendar_connections (id) ON DELETE CASCADE,
            user_id uuid NOT NULL REFERENCES core.users (id) ON DELETE CASCADE,
            next_run_at timestamptz NOT NULL DEFAULT now(),
            running_until timestamptz,
            failures integer NOT NULL DEFAULT 0,
            pushes boolean NOT NULL DEFAULT false
        )
        """
    )
    _rls("calendar_sync_queue")
    op.execute(
        f"CREATE POLICY varredura ON core.calendar_sync_queue "
        f"FOR SELECT USING ({_UID} IS NULL)"
    )
    op.execute(
        "CREATE INDEX calendar_sync_queue_user_idx "
        "ON core.calendar_sync_queue (user_id) WHERE pushes"
    )

    op.execute(
        """
        CREATE FUNCTION core.adianta_espelho() RETURNS trigger
        LANGUAGE plpgsql SET search_path = core, pg_temp AS $$
        BEGIN
            UPDATE core.calendar_sync_queue
            SET next_run_at = LEAST(next_run_at, now())
            WHERE user_id = NEW.user_id AND pushes AND next_run_at > now();
            RETURN NULL;
        END $$
        """
    )
    op.execute(
        "CREATE TRIGGER local_events_espelho "
        "AFTER INSERT OR UPDATE ON core.local_events "
        "FOR EACH ROW EXECUTE FUNCTION core.adianta_espelho()"
    )
    for tabela in _SO_DO_CORE:
        op.execute(f"REVOKE ALL ON core.{tabela} FROM ai_worker")


def downgrade() -> None:
    op.execute("DROP TRIGGER local_events_espelho ON core.local_events")
    op.execute("DROP FUNCTION core.adianta_espelho()")
    op.execute("DROP TABLE core.calendar_sync_queue")
    op.execute("DROP TABLE core.calendar_mirrors")
    op.execute(
        """
        ALTER TABLE core.calendar_connections
            DROP CONSTRAINT mirror_paused_valid,
            DROP CONSTRAINT connection_account_unique,
            DROP COLUMN mirror_paused,
            DROP COLUMN mirror_cursor,
            DROP COLUMN mirror_calendar_id,
            DROP COLUMN mirror_enabled,
            DROP COLUMN calendars_listed_at,
            DROP COLUMN scopes
        """
    )
    op.execute(
        "ALTER TABLE core.calendar_selections "
        "ALTER COLUMN send_titles_to_llm SET DEFAULT true, "
        "DROP COLUMN shared"
    )
    op.execute(
        """
        ALTER TABLE core.events_shadow
            DROP COLUMN link,
            DROP COLUMN by_someone_else,
            DROP COLUMN busy,
            DROP CONSTRAINT shadow_event_unique,
            ADD CONSTRAINT shadow_event_unique
                UNIQUE (connection_id, external_event_id)
        """
    )
    for tabela in _SO_DO_CORE[:4]:
        op.execute(f"GRANT SELECT ON core.{tabela} TO ai_worker")
