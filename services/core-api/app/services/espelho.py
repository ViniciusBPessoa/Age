"""A agenda "Age" dentro do Google Agenda da pessoa (§3.2.5).

O original mora aqui. Lá é uma agenda separada, criada pelo Age, e é a
única em que ele escreve. Primeiro se lê o que a pessoa mexeu lá, depois se
envia o que mudou aqui: na ordem inversa, a mudança dela seria coberta.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, time
from uuid import UUID
from zoneinfo import ZoneInfo

from age_contracts.logs import descreve
from sqlalchemy import Row
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.calendar.google import GoogleCalendar
from app.adapters.google_oauth import ESPELHAR
from app.core.db import user_session
from app.core.erros import ErroDoAge
from app.ports.calendar import (
    AuthenticationError,
    CalendarError,
    ConcurrencyConflict,
    Event,
    EventNotFound,
    SyncCursor,
)
from app.repositories import conexoes as repo
from app.repositories.conexoes import Conexao, NoEspelho
from app.repositories.routines import LOCAL_EVENTS, record_external_change
from app.services import calendar

log = logging.getLogger("core-api.espelho")

NOME = "Age"
_LOTE = 100
# Mais que isto sumindo de uma vez, e mais da metade: é alguém limpando a
# agenda do Google, e não decidindo cada compromisso.
_SUMICO = 10


async def por_em_dia(c: Conexao, google: GoogleCalendar) -> bool:
    """Devolve se ainda falta enviar alguma coisa."""
    if not c.espelho or c.espelho_pausa or ESPELHAR not in c.escopos:
        return False
    agenda = c.espelho_agenda
    if agenda is None:
        agenda = await google.criar_agenda(NOME)
        async with user_session(c.user_id) as db:
            await repo.guardar_agenda_do_espelho(db, c.user_id, c.id, agenda)
    try:
        if not await _puxar(c, google, agenda):
            return False
    except EventNotFound:
        # A pessoa apagou a agenda inteira lá. Criar outra seria insistir.
        await _pausar(c, "calendar_gone")
        return False
    return await _empurrar(c, google, agenda)


async def _pausar(c: Conexao, motivo: str) -> None:
    async with user_session(c.user_id) as db:
        await repo.pausar_espelho(db, c.user_id, c.id, motivo)


# ---------------------------------------------------------------
# De lá para cá
# ---------------------------------------------------------------
async def _puxar(c: Conexao, google: GoogleCalendar, agenda: str) -> bool:
    agora = datetime.now(UTC)
    cursor = (
        SyncCursor(opaque=c.espelho_cursor, issued_at=agora)
        if c.espelho_cursor
        else None
    )
    r = await google.sync(agenda, cursor)
    inteira = cursor is None or r.full_resync_required
    if r.full_resync_required:
        r = await google.sync(agenda, None)

    async with user_session(c.user_id) as db:
        ligados = await repo.do_espelho(
            db, c.user_id, c.id, [*(e.id or "" for e in r.changed), *r.deleted_ids]
        )
        sumiram = [
            v for i in r.deleted_ids if (v := ligados.get(i)) and not v.apagado
        ]
        if len(sumiram) > _SUMICO and len(sumiram) * 2 > await repo.quantos_no_espelho(
            db, c.user_id, c.id
        ):
            await repo.pausar_espelho(db, c.user_id, c.id, "many_deleted")
            return False

        for item in r.changed:
            if v := ligados.get(item.id or ""):
                await _aplicar(db, c, v, item)
        for v in sumiram:
            await calendar.apagar_evento(db, c.user_id, v.evento)
            await repo.soltar_do_espelho(db, c.user_id, c.id, v.evento)
            await record_external_change(
                db,
                c.user_id,
                change_kind="deleted",
                title=v.titulo,
                starts_at=v.inicio,
                ends_at=v.fim,
                event_ref_kind=LOCAL_EVENTS,
                event_ref_id=v.evento,
            )

        # Criado à mão naquela agenda: aparece no Age como os de fora.
        dela = [e for e in r.changed if e.source != "age" and e.id not in ligados]
        await repo.copiar(db, c.user_id, c.id, dela)
        await repo.tirar_copias(
            db,
            c.user_id,
            c.id,
            agenda,
            ids=r.deleted_ids,
            menos=[e.id or "" for e in dela] if inteira else None,
        )
        await repo.guardar_cursor_do_espelho(
            db, c.user_id, c.id, r.next_cursor.opaque if r.next_cursor else None
        )
    return True


async def _aplicar(db: AsyncSession, c: Conexao, v: NoEspelho, item: Event) -> None:
    """A pessoa mexeu lá: vale aqui. O próprio envio volta igual, e não conta."""
    if v.apagado or v.etag == item.etag:
        return
    try:
        await calendar.editar_evento(
            db,
            c.user_id,
            v.evento,
            {
                "title": item.title,
                "start": item.start,
                "end": item.end,
                "all_day": item.all_day,
                "location": item.location,
            },
        )
    except ErroDoAge as exc:
        # Um horário que o Age não aceita (fim igual ao começo): fica como
        # está aqui, e a versão zero faz o próximo envio corrigir lá.
        log.info("mudança do espelho recusada: %s", exc.codigo)
        versao: int | None = 0
    else:
        versao = await repo.versao_do_evento(db, c.user_id, v.evento)
    await repo.enviado(
        db,
        c.user_id,
        c.id,
        v.evento,
        externo=v.externo,
        etag=item.etag,
        versao=versao if versao is not None else v.versao,
    )


# ---------------------------------------------------------------
# Daqui para lá
# ---------------------------------------------------------------
async def _empurrar(c: Conexao, google: GoogleCalendar, agenda: str) -> bool:
    hoje = datetime.combine(datetime.now(ZoneInfo(c.fuso)), time(0), ZoneInfo(c.fuso))
    async with user_session(c.user_id) as db:
        linhas = await repo.a_enviar(db, c.user_id, c.id, desde=hoje, limite=_LOTE)
    enviados = 0
    for linha in linhas:
        enviados += await _um(c, google, agenda, linha)
    # Um lote inteiro sem nada enviado não anda repetindo: fica para depois.
    return len(linhas) == _LOTE and enviados > 0


async def _um(c: Conexao, google: GoogleCalendar, agenda: str, linha: Row) -> bool:
    if linha.apagado:
        await google.delete_event(agenda, linha.externo)
        async with user_session(c.user_id) as db:
            await repo.soltar_do_espelho(db, c.user_id, c.id, linha.id)
        return True

    evento = Event(
        # O mesmo id nas duas pontas: repetir um envio não duplica nada.
        id=linha.externo or f"age{UUID(linha.id).hex}",
        calendar_id=agenda,
        title=linha.title,
        start=linha.start_at,
        end=linha.end_at,
        all_day=linha.all_day,
        description=linha.description,
        location=linha.location,
        source="age",
    )
    try:
        la = await _gravar(google, evento, linha)
        externo, etag = la.id or "", la.etag
    except ConcurrencyConflict:
        # Ela mexeu lá enquanto isto rodava. A próxima leitura traz.
        return False
    except AuthenticationError:
        raise
    except CalendarError as exc:
        if exc.retryable or exc.http != 400:
            raise
        # O Google não aceita este do jeito que está. Marcar como enviado
        # deixa os outros passarem; a próxima edição tenta de novo.
        log.warning("um compromisso não foi aceito: %s", descreve(exc))
        externo, etag = evento.id or "", None
    async with user_session(c.user_id) as db:
        await repo.enviado(
            db,
            c.user_id,
            c.id,
            linha.id,
            externo=externo,
            etag=etag,
            versao=linha.version,
        )
    return True


async def _gravar(google: GoogleCalendar, evento: Event, linha: Row) -> Event:
    if linha.externo:
        try:
            return await google.update_event(evento, linha.etag)
        except EventNotFound:
            pass
    try:
        return await google.create_event(evento)
    except ConcurrencyConflict:
        # Já existe lá, talvez na lixeira: o "Desfazer" daqui traz de volta.
        return await google.update_event(evento)
