"""Conexões de agenda externa: credencial, agendas, cópias e a fila."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import Row, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.ports.calendar import CalendarRef, Event
from app.repositories.resultado import linhas_afetadas


@dataclass(frozen=True)
class Conexao:
    id: UUID
    user_id: UUID
    provedor: str
    credencial: bytes
    conta: str | None
    escopos: frozenset[str]
    status: str
    fuso: str
    lida_em: datetime | None
    listada_em: datetime | None
    erro: str | None
    espelho: bool
    espelho_agenda: str | None
    espelho_cursor: str | None
    espelho_pausa: str | None


_CONEXAO = """
    SELECT c.id, c.user_id, c.provider_key, c.encrypted_credentials,
           c.account_label, c.scopes, c.status, u.timezone, c.last_synced_at,
           c.calendars_listed_at, c.last_error, c.mirror_enabled,
           c.mirror_calendar_id, c.mirror_cursor, c.mirror_paused
    FROM core.calendar_connections c JOIN core.users u ON u.id = c.user_id
    WHERE c.user_id = :uid AND u.deleted_at IS NULL
"""


def _conexao(r: Row) -> Conexao:
    return Conexao(
        id=r[0],
        user_id=r[1],
        provedor=r[2],
        credencial=bytes(r[3]),
        conta=r[4],
        escopos=frozenset(r[5].split()),
        status=r[6],
        fuso=r[7],
        lida_em=r[8],
        listada_em=r[9],
        erro=r[10],
        espelho=r[11],
        espelho_agenda=r[12],
        espelho_cursor=r[13],
        espelho_pausa=r[14],
    )


async def listar(db: AsyncSession, user_id: UUID) -> list[Conexao]:
    rows = await db.execute(
        text(f"{_CONEXAO} ORDER BY c.created_at"), {"uid": str(user_id)}
    )
    return [_conexao(r) for r in rows.all()]


async def uma(db: AsyncSession, user_id: UUID, conexao: UUID) -> Conexao | None:
    rows = await db.execute(
        text(f"{_CONEXAO} AND c.id = :id"), {"uid": str(user_id), "id": str(conexao)}
    )
    achada = rows.first()
    return _conexao(achada) if achada else None


async def gravar(
    db: AsyncSession,
    user_id: UUID,
    *,
    provedor: str,
    conta: str,
    credencial: bytes,
    escopos: Iterable[str],
) -> UUID:
    """Reconectar a mesma conta renova a conexão que já existe."""
    conexao = await db.scalar(
        text(
            """
            INSERT INTO core.calendar_connections
              (user_id, provider_key, account_label, encrypted_credentials, scopes)
            VALUES (:uid, :prov, :conta, :cred, :escopos)
            ON CONFLICT (user_id, provider_key, account_label) DO UPDATE SET
              encrypted_credentials = EXCLUDED.encrypted_credentials,
              scopes = EXCLUDED.scopes, status = 'active', last_error = NULL
            RETURNING id
            """
        ),
        {
            "uid": str(user_id),
            "prov": provedor,
            "conta": conta,
            "cred": credencial,
            "escopos": " ".join(sorted(escopos)),
        },
    )
    await db.execute(
        text(
            """
            INSERT INTO core.calendar_sync_queue (connection_id, user_id)
            VALUES (:id, :uid)
            ON CONFLICT (connection_id)
            DO UPDATE SET next_run_at = now(), failures = 0
            """
        ),
        {"id": str(conexao), "uid": str(user_id)},
    )
    return conexao


async def trocar_credencial(
    db: AsyncSession, user_id: UUID, conexao: UUID, *, antiga: bytes, nova: bytes
) -> None:
    """Só se ainda é a que foi lida: quem reconectou agora tem uma mais nova."""
    await db.execute(
        text(
            "UPDATE core.calendar_connections SET encrypted_credentials = :nova "
            "WHERE id = :id AND user_id = :uid AND encrypted_credentials = :antiga"
        ),
        {
            "nova": nova,
            "antiga": antiga,
            "id": str(conexao),
            "uid": str(user_id),
        },
    )


async def marcar(
    db: AsyncSession, user_id: UUID, conexao: UUID, status: str, erro: str | None
) -> None:
    await db.execute(
        text(
            "UPDATE core.calendar_connections SET status = :st, last_error = :erro "
            "WHERE id = :id AND user_id = :uid"
        ),
        {"st": status, "erro": erro, "id": str(conexao), "uid": str(user_id)},
    )


async def apagar(db: AsyncSession, user_id: UUID, conexao: UUID) -> None:
    """A cópia, os vínculos e a credencial saem juntos, em cascata."""
    await db.execute(
        text(
            """
            DELETE FROM core.task_event_links l
            USING core.events_shadow s
            WHERE l.user_id = :uid AND l.event_ref_kind = 'events_shadow'
              AND s.connection_id = :id AND l.event_ref_id = s.id::text
            """
        ),
        {"id": str(conexao), "uid": str(user_id)},
    )
    await db.execute(
        text(
            "DELETE FROM core.calendar_connections WHERE id = :id AND user_id = :uid"
        ),
        {"id": str(conexao), "uid": str(user_id)},
    )


# ---------------------------------------------------------------
# A fila
# ---------------------------------------------------------------
async def na_vez(db: AsyncSession, limite: int) -> list[tuple[UUID, UUID]]:
    """Sem usuário na sessão: é a política `varredura` que deixa."""
    rows = await db.execute(
        text(
            """
            SELECT connection_id, user_id FROM core.calendar_sync_queue
            WHERE next_run_at <= now()
              AND (running_until IS NULL OR running_until < now())
            ORDER BY next_run_at LIMIT :lim
            """
        ),
        {"lim": limite},
    )
    return [(r[0], r[1]) for r in rows.all()]


async def reivindicar(
    db: AsyncSession, user_id: UUID, conexao: UUID, por: timedelta
) -> Conexao | None:
    """Pega a vez, ou `None` se outro processo já pegou."""
    minha = await db.execute(
        text(
            """
            UPDATE core.calendar_sync_queue
            SET running_until = now() + :por, next_run_at = now() + :por
            WHERE connection_id = :id AND user_id = :uid AND next_run_at <= now()
              AND (running_until IS NULL OR running_until < now())
            """
        ),
        {"id": str(conexao), "uid": str(user_id), "por": por},
    )
    if not linhas_afetadas(minha):
        return None
    achada = await uma(db, user_id, conexao)
    return achada if achada and achada.status in ("active", "error") else None


async def terminar(
    db: AsyncSession, user_id: UUID, conexao: UUID, *, daqui: timedelta, falhou: bool
) -> None:
    """Solta a vez. Quem foi adiantado durante a leitura continua adiantado."""
    await db.execute(
        text(
            """
            UPDATE core.calendar_sync_queue
            SET running_until = NULL,
                failures = CASE WHEN :falhou THEN failures + 1 ELSE 0 END,
                next_run_at = CASE WHEN next_run_at <= now() AND NOT :falhou
                                   THEN next_run_at ELSE now() + :daqui END
            WHERE connection_id = :id AND user_id = :uid
            """
        ),
        {
            "id": str(conexao),
            "uid": str(user_id),
            "daqui": daqui,
            "falhou": falhou,
        },
    )


async def falhas(db: AsyncSession, user_id: UUID, conexao: UUID) -> int:
    return (
        await db.scalar(
            text(
                "SELECT failures FROM core.calendar_sync_queue "
                "WHERE connection_id = :id AND user_id = :uid"
            ),
            {"id": str(conexao), "uid": str(user_id)},
        )
        or 0
    )


async def adiantar(db: AsyncSession, user_id: UUID, conexao: UUID) -> None:
    await db.execute(
        text(
            "UPDATE core.calendar_sync_queue SET next_run_at = now() "
            "WHERE connection_id = :id AND user_id = :uid"
        ),
        {"id": str(conexao), "uid": str(user_id)},
    )


async def leu(db: AsyncSession, user_id: UUID, conexao: UUID) -> None:
    await db.execute(
        text(
            "UPDATE core.calendar_connections SET last_synced_at = now(), "
            "status = 'active', last_error = NULL WHERE id = :id AND user_id = :uid"
        ),
        {"id": str(conexao), "uid": str(user_id)},
    )


# ---------------------------------------------------------------
# As agendas
# ---------------------------------------------------------------
async def selecoes(
    db: AsyncSession, user_id: UUID, conexao: UUID | None = None
) -> Sequence[Row]:
    rows = await db.execute(
        text(
            """
            SELECT sel.id, sel.connection_id, sel.external_calendar_id AS agenda,
                   sel.name, sel.color, sel.read_enabled, sel.send_titles_to_llm,
                   sel.shared, st.cursor_opaque, st.cursor_issued_at,
                   st.last_full_resync_at AS inteira_em
            FROM core.calendar_selections sel
            LEFT JOIN core.calendar_sync_state st ON st.selection_id = sel.id
            WHERE sel.user_id = :uid
              AND (CAST(:id AS uuid) IS NULL
                   OR sel.connection_id = CAST(:id AS uuid))
            ORDER BY sel.is_write_target DESC, sel.name
            """
        ),
        {"uid": str(user_id), "id": str(conexao) if conexao else None},
    )
    return rows.all()


async def guardar_agendas(
    db: AsyncSession, user_id: UUID, conexao: UUID, agendas: Sequence[CalendarRef]
) -> None:
    """Agenda nova entra ligada só se for a principal; as outras, a pessoa escolhe."""
    for a in agendas:
        await db.execute(
            text(
                """
                INSERT INTO core.calendar_selections
                  (user_id, connection_id, external_calendar_id, name, timezone,
                   color, read_enabled, is_write_target, shared)
                VALUES (:uid, :con, :ext, :nome, :fuso, :cor, :principal,
                        :principal, :dividida)
                ON CONFLICT (connection_id, external_calendar_id) DO UPDATE SET
                  name = EXCLUDED.name, timezone = EXCLUDED.timezone,
                  color = EXCLUDED.color, shared = EXCLUDED.shared
                """
            ),
            {
                "uid": str(user_id),
                "con": str(conexao),
                "ext": a.id,
                "nome": a.name,
                "fuso": a.timezone,
                "cor": a.color,
                "principal": a.is_primary,
                "dividida": not a.propria,
            },
        )
    for tabela in ("events_shadow", "calendar_selections"):
        await db.execute(
            text(
                f"""
                DELETE FROM core.{tabela} t USING core.calendar_connections c
                WHERE c.id = :con AND t.connection_id = c.id AND t.user_id = :uid
                  AND t.external_calendar_id <> ALL(:ficam)
                  -- Recém-criada, a do espelho pode ainda não estar na lista.
                  AND t.external_calendar_id IS DISTINCT FROM c.mirror_calendar_id
                """
            ),
            {
                "con": str(conexao),
                "uid": str(user_id),
                "ficam": [a.id for a in agendas],
            },
        )
    await db.execute(
        text(
            "UPDATE core.calendar_connections SET calendars_listed_at = now() "
            "WHERE id = :con AND user_id = :uid"
        ),
        {"con": str(conexao), "uid": str(user_id)},
    )


async def mudar_selecao(
    db: AsyncSession,
    user_id: UUID,
    selecao: UUID,
    *,
    ler: bool | None,
    titulos: bool | None,
) -> UUID | None:
    """A conexão dela, ou `None` se não é desta conta."""
    conexao = await db.scalar(
        text(
            """
            UPDATE core.calendar_selections SET
              read_enabled = COALESCE(CAST(:ler AS boolean), read_enabled),
              send_titles_to_llm =
                COALESCE(CAST(:titulos AS boolean), send_titles_to_llm)
            WHERE id = :id AND user_id = :uid
            RETURNING connection_id
            """
        ),
        {"id": str(selecao), "uid": str(user_id), "ler": ler, "titulos": titulos},
    )
    if conexao is not None and ler is False:
        await esquecer_agenda(db, user_id, selecao)
    return conexao


async def esquecer_agenda(db: AsyncSession, user_id: UUID, selecao: UUID) -> None:
    """Parou de ler: as cópias saem na hora, e o cursor junto."""
    await db.execute(
        text(
            """
            DELETE FROM core.events_shadow s USING core.calendar_selections sel
            WHERE sel.id = :id AND sel.user_id = :uid AND s.user_id = :uid
              AND s.connection_id = sel.connection_id
              AND s.external_calendar_id = sel.external_calendar_id
            """
        ),
        {"id": str(selecao), "uid": str(user_id)},
    )
    await db.execute(
        text(
            "DELETE FROM core.calendar_sync_state "
            "WHERE selection_id = :id AND user_id = :uid"
        ),
        {"id": str(selecao), "uid": str(user_id)},
    )


# ---------------------------------------------------------------
# As cópias
# ---------------------------------------------------------------
async def continua_lendo(db: AsyncSession, user_id: UUID, selecao: UUID) -> bool:
    """A pessoa pode ter desligado a agenda enquanto o Google respondia."""
    return bool(
        await db.scalar(
            text(
                "SELECT read_enabled FROM core.calendar_selections "
                "WHERE id = :id AND user_id = :uid FOR UPDATE"
            ),
            {"id": str(selecao), "uid": str(user_id)},
        )
    )


async def copiar(
    db: AsyncSession, user_id: UUID, conexao: UUID, eventos: Sequence[Event]
) -> None:
    if not eventos:
        return
    await db.execute(
        text(
            """
            INSERT INTO core.events_shadow
              (user_id, connection_id, external_calendar_id, external_event_id,
               title, start_at, end_at, all_day, location, recurring_event_id,
               has_attendees, flexibility, etag, busy, by_someone_else, link)
            VALUES (:uid, :con, :cal, :eid, :titulo, :ini, :fim, :dia, :local,
                    :serie, :convidados, 'fixed', :etag, :ocupa, :outro, :link)
            ON CONFLICT (connection_id, external_calendar_id, external_event_id)
            DO UPDATE SET
              title = EXCLUDED.title, start_at = EXCLUDED.start_at,
              end_at = EXCLUDED.end_at, all_day = EXCLUDED.all_day,
              location = EXCLUDED.location, busy = EXCLUDED.busy,
              has_attendees = EXCLUDED.has_attendees, etag = EXCLUDED.etag,
              by_someone_else = EXCLUDED.by_someone_else, link = EXCLUDED.link,
              last_seen_at = now(), deleted_at = NULL
            """
        ),
        [
            {
                "uid": str(user_id),
                "con": str(conexao),
                "cal": e.calendar_id,
                "eid": e.id,
                "titulo": e.title,
                "ini": e.start,
                "fim": e.end,
                "dia": e.all_day,
                "local": e.location,
                "serie": e.recurring_event_id,
                "convidados": e.has_attendees,
                "etag": e.etag,
                "ocupa": e.ocupa,
                "outro": e.externo is not None and e.externo.de_outra_pessoa,
                "link": e.externo.link if e.externo else None,
            }
            for e in eventos
        ],
    )


async def tirar_copias(
    db: AsyncSession,
    user_id: UUID,
    conexao: UUID,
    agenda: str,
    *,
    ids: Sequence[str] = (),
    menos: Sequence[str] | None = None,
) -> None:
    """Os `ids` apagados lá, ou, numa leitura inteira, tudo `menos` o que veio."""
    await db.execute(
        text(
            """
            DELETE FROM core.events_shadow
            WHERE user_id = :uid AND connection_id = :con
              AND external_calendar_id = :cal
              AND (external_event_id = ANY(:ids)
                   OR (CAST(:inteira AS boolean)
                       AND external_event_id <> ALL(:menos)))
            """
        ),
        {
            "uid": str(user_id),
            "con": str(conexao),
            "cal": agenda,
            "ids": list(ids),
            "inteira": menos is not None,
            "menos": list(menos or ()),
        },
    )


async def guardar_cursor(
    db: AsyncSession,
    user_id: UUID,
    selecao: UUID,
    cursor: str | None,
    quando: datetime | None,
    *,
    inteira: bool,
) -> None:
    await db.execute(
        text(
            """
            INSERT INTO core.calendar_sync_state
              (user_id, selection_id, cursor_opaque, cursor_issued_at,
               last_full_resync_at)
            VALUES (:uid, :sel, :cur, :quando,
                    CASE WHEN :inteira THEN now() END)
            ON CONFLICT (selection_id) DO UPDATE SET
              cursor_opaque = EXCLUDED.cursor_opaque,
              cursor_issued_at = EXCLUDED.cursor_issued_at,
              last_full_resync_at = COALESCE(EXCLUDED.last_full_resync_at,
                core.calendar_sync_state.last_full_resync_at)
            """
        ),
        {
            "uid": str(user_id),
            "sel": str(selecao),
            "cur": cursor,
            "quando": quando,
            "inteira": inteira,
        },
    )


async def bate_com_o_age(
    db: AsyncSession, user_id: UUID, inicio: datetime, fim: datetime
) -> bool:
    return bool(
        await db.scalar(
            text(
                """
                SELECT EXISTS (
                  SELECT 1 FROM core.local_events
                  WHERE user_id = :uid AND deleted_at IS NULL AND created_by_age
                    AND NOT all_day AND start_at < :fim AND end_at > :ini)
                """
            ),
            {"uid": str(user_id), "ini": inicio, "fim": fim},
        )
    )


async def ja_copiados(
    db: AsyncSession, user_id: UUID, conexao: UUID, agenda: str, ids: Sequence[str]
) -> dict[str, tuple[datetime, datetime]]:
    rows = await db.execute(
        text(
            """
            SELECT external_event_id, start_at, end_at FROM core.events_shadow
            WHERE user_id = :uid AND connection_id = :con
              AND external_calendar_id = :cal AND external_event_id = ANY(:ids)
            """
        ),
        {
            "uid": str(user_id),
            "con": str(conexao),
            "cal": agenda,
            "ids": list(ids),
        },
    )
    return {r[0]: (r[1], r[2]) for r in rows.all()}


async def periodo_lido(db: AsyncSession, user_id: UUID) -> Row | None:
    """A leitura inteira mais antiga entre as agendas ligadas.

    `faltam` conta as que ainda não foram lidas nenhuma vez.
    """
    return (
        await db.execute(
            text(
                """
                SELECT count(*) FILTER (WHERE st.last_full_resync_at IS NULL)
                         AS faltam,
                       min(st.last_full_resync_at) AS inteira_em,
                       count(*) AS ligadas
                FROM core.calendar_selections sel
                LEFT JOIN core.calendar_sync_state st ON st.selection_id = sel.id
                JOIN core.calendar_connections c ON c.id = sel.connection_id
                WHERE sel.user_id = :uid AND sel.read_enabled
                  -- A do espelho é do Age: já está inteira aqui.
                  AND c.mirror_calendar_id IS DISTINCT FROM sel.external_calendar_id
                """
            ),
            {"uid": str(user_id)},
        )
    ).first()


async def tudo_copiado(db: AsyncSession, user_id: UUID) -> Sequence[Row]:
    """Para a exportação."""
    rows = await db.execute(
        text(
            """
            SELECT s.title, s.start_at, s.end_at, s.location, sel.name
            FROM core.events_shadow s
            JOIN core.calendar_selections sel
              ON sel.connection_id = s.connection_id
             AND sel.external_calendar_id = s.external_calendar_id
            WHERE s.user_id = :uid ORDER BY s.start_at
            """
        ),
        {"uid": str(user_id)},
    )
    return rows.all()


# ---------------------------------------------------------------
# O espelho: a agenda "Age" no Google
# ---------------------------------------------------------------
async def definir_espelho(
    db: AsyncSession, user_id: UUID, conexao: UUID, ligado: bool
) -> None:
    await db.execute(
        text(
            "UPDATE core.calendar_connections "
            "SET mirror_enabled = :lig, mirror_paused = NULL "
            "WHERE id = :id AND user_id = :uid"
        ),
        {"lig": ligado, "id": str(conexao), "uid": str(user_id)},
    )
    await db.execute(
        text(
            "UPDATE core.calendar_sync_queue SET pushes = :lig, "
            "next_run_at = now() WHERE connection_id = :id AND user_id = :uid"
        ),
        {"lig": ligado, "id": str(conexao), "uid": str(user_id)},
    )


async def guardar_agenda_do_espelho(
    db: AsyncSession, user_id: UUID, conexao: UUID, agenda: str | None
) -> None:
    """Agenda nova começa sem vínculo nenhum: tudo é enviado de novo."""
    if agenda is None:
        for tabela in ("events_shadow", "calendar_selections"):
            await db.execute(
                text(
                    f"""
                    DELETE FROM core.{tabela} t USING core.calendar_connections c
                    WHERE c.id = :id AND t.connection_id = c.id
                      AND t.user_id = :uid
                      AND t.external_calendar_id = c.mirror_calendar_id
                    """
                ),
                {"id": str(conexao), "uid": str(user_id)},
            )
    else:
        # O que a pessoa criar nela, à mão, aparece no Age como os de fora.
        await db.execute(
            text(
                """
                INSERT INTO core.calendar_selections
                  (user_id, connection_id, external_calendar_id, name,
                   read_enabled)
                VALUES (:uid, :id, :cal, 'Age', true)
                ON CONFLICT (connection_id, external_calendar_id) DO NOTHING
                """
            ),
            {"uid": str(user_id), "id": str(conexao), "cal": agenda},
        )
    await db.execute(
        text(
            "UPDATE core.calendar_connections "
            "SET mirror_calendar_id = :cal, mirror_cursor = NULL "
            "WHERE id = :id AND user_id = :uid"
        ),
        {"cal": agenda, "id": str(conexao), "uid": str(user_id)},
    )
    await db.execute(
        text(
            "DELETE FROM core.calendar_mirrors "
            "WHERE connection_id = :id AND user_id = :uid"
        ),
        {"id": str(conexao), "uid": str(user_id)},
    )


async def guardar_cursor_do_espelho(
    db: AsyncSession, user_id: UUID, conexao: UUID, cursor: str | None
) -> None:
    await db.execute(
        text(
            "UPDATE core.calendar_connections SET mirror_cursor = :cur "
            "WHERE id = :id AND user_id = :uid"
        ),
        {"cur": cursor, "id": str(conexao), "uid": str(user_id)},
    )


async def pausar_espelho(
    db: AsyncSession, user_id: UUID, conexao: UUID, motivo: str
) -> None:
    await db.execute(
        text(
            "UPDATE core.calendar_connections SET mirror_paused = :mot "
            "WHERE id = :id AND user_id = :uid"
        ),
        {"mot": motivo, "id": str(conexao), "uid": str(user_id)},
    )


@dataclass(frozen=True)
class NoEspelho:
    evento: str
    externo: str
    etag: str | None
    versao_enviada: int
    versao: int
    apagado: bool
    titulo: str
    inicio: datetime
    fim: datetime


async def do_espelho(
    db: AsyncSession, user_id: UUID, conexao: UUID, externos: Sequence[str]
) -> dict[str, NoEspelho]:
    rows = await db.execute(
        text(
            """
            SELECT m.event_id::text, m.external_event_id, m.etag, m.sent_version,
                   e.version, e.deleted_at IS NOT NULL, e.title, e.start_at,
                   e.end_at
            FROM core.calendar_mirrors m
            JOIN core.local_events e ON e.id = m.event_id AND e.user_id = m.user_id
            WHERE m.user_id = :uid AND m.connection_id = :id
              AND m.external_event_id = ANY(:ext)
            """
        ),
        {"uid": str(user_id), "id": str(conexao), "ext": list(externos)},
    )
    return {r[1]: NoEspelho(*r) for r in rows.all()}


async def quantos_no_espelho(db: AsyncSession, user_id: UUID, conexao: UUID) -> int:
    return (
        await db.scalar(
            text(
                """
                SELECT count(*) FROM core.calendar_mirrors m
                JOIN core.local_events e
                  ON e.id = m.event_id AND e.user_id = m.user_id
                WHERE m.user_id = :uid AND m.connection_id = :id
                  AND e.deleted_at IS NULL AND e.end_at > now()
                """
            ),
            {"uid": str(user_id), "id": str(conexao)},
        )
        or 0
    )


async def a_enviar(
    db: AsyncSession, user_id: UUID, conexao: UUID, *, desde: datetime, limite: int
) -> Sequence[Row]:
    """O que está diferente lá: novo, mudado, ou apagado aqui."""
    rows = await db.execute(
        text(
            """
            SELECT e.id::text AS id, e.title, e.start_at, e.end_at, e.all_day,
                   e.description, e.location, e.version,
                   e.deleted_at IS NOT NULL AS apagado,
                   m.external_event_id AS externo, m.etag
            FROM core.local_events e
            LEFT JOIN core.calendar_mirrors m
              ON m.event_id = e.id AND m.connection_id = :id
             AND m.user_id = e.user_id
            WHERE e.user_id = :uid
              AND ((m.event_id IS NULL AND e.deleted_at IS NULL
                    AND e.end_at >= :desde)
                   OR m.sent_version <> e.version)
            ORDER BY e.start_at LIMIT :lim
            """
        ),
        {"uid": str(user_id), "id": str(conexao), "desde": desde, "lim": limite},
    )
    return rows.all()


async def enviado(
    db: AsyncSession,
    user_id: UUID,
    conexao: UUID,
    evento: str,
    *,
    externo: str,
    etag: str | None,
    versao: int,
) -> None:
    await db.execute(
        text(
            """
            INSERT INTO core.calendar_mirrors
              (connection_id, event_id, user_id, external_event_id, etag,
               sent_version)
            VALUES (:con, CAST(:ev AS uuid), :uid, :ext, :etag, :ver)
            ON CONFLICT (connection_id, event_id) DO UPDATE SET
              external_event_id = EXCLUDED.external_event_id,
              etag = EXCLUDED.etag, sent_version = EXCLUDED.sent_version
            """
        ),
        {
            "con": str(conexao),
            "ev": evento,
            "uid": str(user_id),
            "ext": externo,
            "etag": etag,
            "ver": versao,
        },
    )


async def soltar_do_espelho(
    db: AsyncSession, user_id: UUID, conexao: UUID, evento: str
) -> None:
    await db.execute(
        text(
            "DELETE FROM core.calendar_mirrors WHERE connection_id = :con "
            "AND user_id = :uid AND event_id = CAST(:ev AS uuid)"
        ),
        {"con": str(conexao), "uid": str(user_id), "ev": evento},
    )


async def versao_do_evento(db: AsyncSession, user_id: UUID, evento: str) -> int | None:
    return await db.scalar(
        text(
            "SELECT version FROM core.local_events "
            "WHERE id = CAST(:ev AS uuid) AND user_id = :uid"
        ),
        {"ev": evento, "uid": str(user_id)},
    )
