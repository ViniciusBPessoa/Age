"""Ler o Google Agenda, de tempos em tempos (§3.2.5).

O Age guarda uma cópia do que lê, e a agenda, os horários livres e o
planejador consultam a cópia. Sem aviso do Google a cada mudança: isso
exigiria um endereço público, e a instância é o computador da pessoa.
"""

from __future__ import annotations

import asyncio
import logging
import random
from datetime import UTC, datetime, timedelta
from uuid import UUID

from age_contracts.logs import descreve
from sqlalchemy import Row
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.calendar.google import GoogleCalendar
from app.core.db import system_session, user_session
from app.ports.calendar import (
    AuthenticationError,
    CalendarError,
    Event,
    EventNotFound,
    SyncCursor,
)
from app.repositories import conexoes as repo
from app.repositories.calendar import SEM_TITULO
from app.repositories.conexoes import Conexao
from app.repositories.routines import SHADOW_EVENTS, record_external_change
from app.services import conexoes, espelho

log = logging.getLogger("core-api.sincronizacao")

INTERVALO = timedelta(minutes=5)
ESPERA_MAXIMA = timedelta(hours=6)
# Quanto uma leitura pode levar antes de outro processo assumir.
VEZ = timedelta(minutes=10)
# A janela lida anda com o calendário; o cursor, sozinho, não a move.
INTEIRA_A_CADA = timedelta(days=7)
AGENDAS_A_CADA = timedelta(hours=24)
_POR_VEZ = 40
_JUNTAS = 4


async def varrer() -> int:
    """Atende as conexões que estão na vez. Devolve quantas."""
    if not conexoes.disponivel():
        # Sem o segredo do cliente, nenhum acesso se renova.
        return 0
    async with system_session() as db:
        vez = await repo.na_vez(db, _POR_VEZ)
    porta = asyncio.Semaphore(_JUNTAS)

    async def uma(conexao: UUID, user_id: UUID) -> bool:
        async with porta:
            try:
                return await ler(user_id, conexao)
            except Exception as exc:  # noqa: BLE001
                # Uma conta com defeito não pode parar as outras.
                log.warning("conexão %s falhou: %s", conexao, descreve(exc))
                return False

    return sum(await asyncio.gather(*(uma(c, u) for c, u in vez)))


async def ler(user_id: UUID, conexao: UUID) -> bool:
    """Uma rodada: ler as agendas e pôr o espelho em dia."""
    async with user_session(user_id) as db:
        c = await repo.reivindicar(db, user_id, conexao, VEZ)
        falhas = await repo.falhas(db, user_id, conexao)
    if c is None:
        return False

    status, erro, falta = "active", None, False
    google: GoogleCalendar | None = None
    try:
        google = conexoes.abrir(c)
        await _agendas(c, google)
        async with user_session(user_id) as db:
            ligadas = [
                s for s in await repo.selecoes(db, user_id, c.id) if s.read_enabled
            ]
        for sel in ligadas:
            if not (c.espelho and sel.agenda == c.espelho_agenda):
                await _uma_agenda(c, google, sel)
        falta = await espelho.por_em_dia(c, google)
    except AuthenticationError:
        # Revogado, ou venceu. Só a pessoa resolve, reconectando.
        status, erro = "expired", AuthenticationError.code
    except CalendarError as exc:
        status, erro = "error", exc.code
        log.warning("conexão %s: %s", c.id, descreve(exc))
    except Exception:
        # Defeito daqui: conta como falha, para não repetir a cada minuto.
        await _terminar(c, falhou=True, falhas=falhas, falta=False)
        raise
    finally:
        if google is not None:
            await google.aclose()

    async with user_session(user_id) as db:
        if erro is None:
            await repo.leu(db, user_id, c.id)
        else:
            await repo.marcar(db, user_id, c.id, status, erro)
    await _terminar(c, falhou=erro is not None, falhas=falhas, falta=falta)
    return erro is None


async def _terminar(c: Conexao, *, falhou: bool, falhas: int, falta: bool) -> None:
    if falta:
        daqui = timedelta(0)
    elif falhou:
        daqui = min(INTERVALO * 2 ** min(falhas, 10), ESPERA_MAXIMA)
    else:
        # Variação, para as contas não baterem todas no mesmo segundo.
        daqui = INTERVALO * random.uniform(0.9, 1.2)
    async with user_session(c.user_id) as db:
        await repo.terminar(db, c.user_id, c.id, daqui=daqui, falhou=falhou)


async def _agendas(c: Conexao, google: GoogleCalendar) -> None:
    if c.listada_em and datetime.now(UTC) - c.listada_em < AGENDAS_A_CADA:
        return
    agendas = await google.list_calendars()
    async with user_session(c.user_id) as db:
        await repo.guardar_agendas(db, c.user_id, c.id, agendas)


async def _uma_agenda(c: Conexao, google: GoogleCalendar, sel: Row) -> None:
    agora = datetime.now(UTC)
    recente = sel.inteira_em and agora - sel.inteira_em < INTEIRA_A_CADA
    cursor = (
        SyncCursor(opaque=sel.cursor_opaque, issued_at=sel.cursor_issued_at or agora)
        if sel.cursor_opaque and recente
        else None
    )
    try:
        r = await google.sync(sel.agenda, cursor)
        if r.full_resync_required:
            cursor = None
            r = await google.sync(sel.agenda, None)
    except EventNotFound:
        # A agenda foi apagada, ou deixou de ser compartilhada.
        async with user_session(c.user_id) as db:
            await repo.mudar_selecao(db, c.user_id, sel.id, ler=False, titulos=None)
        return

    # O que o Age mesmo pôs lá já está aqui, no original.
    eventos = [e for e in r.changed if e.source != "age"]
    async with user_session(c.user_id) as db:
        if not await repo.continua_lendo(db, c.user_id, sel.id):
            return
        if cursor is not None:
            await _registrar_choques(db, c, sel, eventos, agora)
        await repo.copiar(db, c.user_id, c.id, eventos)
        # Só chega aqui com todas as páginas lidas: o que não veio, saiu.
        await repo.tirar_copias(
            db,
            c.user_id,
            c.id,
            sel.agenda,
            ids=r.deleted_ids,
            menos=[e.id or "" for e in eventos] if cursor is None else None,
        )
        await repo.guardar_cursor(
            db,
            c.user_id,
            sel.id,
            r.next_cursor.opaque if r.next_cursor else None,
            agora,
            inteira=cursor is None,
        )


async def _registrar_choques(
    db: AsyncSession, c: Conexao, sel: Row, eventos: list[Event], agora: datetime
) -> None:
    """O que passou a bater com um bloco do Age. O resto não é notícia (§5.10)."""
    novos = [e for e in eventos if e.ocupa and e.end > agora and e.id]
    antes = await repo.ja_copiados(
        db, c.user_id, c.id, sel.agenda, [e.id or "" for e in novos]
    )
    for e in novos:
        anterior = antes.get(e.id or "")
        if anterior == (e.start, e.end):
            continue
        if not await repo.bate_com_o_age(db, c.user_id, e.start, e.end):
            continue
        await record_external_change(
            db,
            c.user_id,
            change_kind="moved" if anterior else "created",
            # O assistente lê isto: vale a mesma escolha dos títulos.
            title=e.title if sel.send_titles_to_llm else SEM_TITULO,
            starts_at=e.start,
            ends_at=e.end,
            event_ref_kind=SHADOW_EVENTS,
        )
