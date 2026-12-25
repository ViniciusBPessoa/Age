"""Ligar e desligar o Google Agenda (§3.2.5 e §4.1.3)."""

from __future__ import annotations

import hashlib
import json
import logging
import secrets
import time
from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from age_contracts.logs import descreve
from sqlalchemy import Row
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters import google_oauth
from app.adapters.calendar.google import GoogleCalendar
from app.core.crypto import DecryptionError, cofre, oauth_context
from app.core.db import user_session
from app.core.erros import Conflito, NaoEncontrado, PedidoInvalido
from app.core.redis import get_arq, get_redis
from app.ports.calendar import AuthenticationError, CalendarError
from app.repositories import conexoes as repo
from app.repositories.conexoes import Conexao

log = logging.getLogger("core-api.conexoes")

GOOGLE = GoogleCalendar.key
FILA, LER_AGORA = "age:core", "ler_conexao"
MAXIMO = 3
_VALIDADE_DO_PEDIDO = 600


# ---------------------------------------------------------------
# A credencial
# ---------------------------------------------------------------
def _cifrar(user_id: UUID, dados: dict[str, str | int]) -> bytes:
    return cofre().encrypt(json.dumps(dados), oauth_context(user_id, GOOGLE))


def _decifrar(c: Conexao) -> dict[str, str | int]:
    try:
        return json.loads(
            cofre().decrypt(c.credencial, oauth_context(c.user_id, c.provedor))
        )
    except (DecryptionError, ValueError) as exc:
        raise AuthenticationError("credencial ilegível", provider=GOOGLE) from exc


def abrir(c: Conexao) -> GoogleCalendar:
    """O calendário desta conexão, com o acesso renovado quando preciso."""
    dados = _decifrar(c)
    antiga = c.credencial

    async def token(recusado: bool) -> str:
        nonlocal antiga
        if recusado or int(dados["expira"]) < time.time() + 60:
            novo = await google_oauth.renovar(str(dados["refresh"]))
            dados.update(
                access=novo.access,
                expira=novo.expira,
                refresh=novo.refresh or dados["refresh"],
            )
            nova = _cifrar(c.user_id, dados)
            async with user_session(c.user_id) as db:
                await repo.trocar_credencial(
                    db, c.user_id, c.id, antiga=antiga, nova=nova
                )
            antiga = nova
        return str(dados["access"])

    return GoogleCalendar(token=token, timezone=c.fuso)


# ---------------------------------------------------------------
# O consentimento
# ---------------------------------------------------------------
def disponivel() -> bool:
    """Se o operador configurou o Google nesta instância."""
    return google_oauth.disponivel()


def _exige_disponivel() -> None:
    if not disponivel():
        raise PedidoInvalido(
            "google_not_configured",
            "Este Age ainda não tem o Google Agenda configurado.",
        )


def _chave_do_pedido(state: str) -> str:
    return f"oauth:google:{hashlib.sha256(state.encode()).hexdigest()}"


async def iniciar(user_id: UUID, *, espelhar: bool) -> str:
    """O endereço do Google para onde a pessoa vai."""
    _exige_disponivel()
    state, verificador = secrets.token_urlsafe(32), secrets.token_urlsafe(64)
    await get_redis().set(
        _chave_do_pedido(state),
        json.dumps(
            {
                "user_id": str(user_id),
                "verificador": verificador,
                "espelhar": espelhar,
            }
        ),
        ex=_VALIDADE_DO_PEDIDO,
    )
    escopos = [google_oauth.LISTAR, google_oauth.LER]
    if espelhar:
        escopos.append(google_oauth.ESPELHAR)
    return google_oauth.endereco(
        state=state, verificador=verificador, escopos=escopos
    )


async def concluir(
    db: AsyncSession, user_id: UUID, *, state: str, code: str
) -> UUID:
    """A volta do Google. O pedido vale uma vez, e só para quem o fez."""
    _exige_disponivel()
    guardado = await get_redis().getdel(_chave_do_pedido(state))
    pedido = json.loads(guardado) if guardado else {}
    if pedido.get("user_id") != str(user_id):
        # Sem isto, um link pronto ligaria a agenda de outra pessoa a esta
        # conta, e o que ela escrevesse iria parar lá.
        raise PedidoInvalido(
            "invalid_state", "Este pedido venceu ou já foi usado. Tente de novo."
        )
    try:
        tokens = await google_oauth.trocar(code, str(pedido["verificador"]))
    except AuthenticationError as exc:
        raise PedidoInvalido(
            "google_refused", "O Google não confirmou o acesso. Tente de novo."
        ) from exc
    except CalendarError as exc:
        raise _google_fora() from exc
    if not {google_oauth.LISTAR, google_oauth.LER} <= tokens.escopos:
        raise PedidoInvalido(
            "scope_missing",
            "Faltou permissão. Na tela do Google, marque as duas opções de agenda.",
        )
    if tokens.refresh is None:
        raise PedidoInvalido(
            "google_refused", "O Google não liberou o acesso contínuo. Tente de novo."
        )

    async def token(_recusado: bool) -> str:
        return tokens.access

    google = GoogleCalendar(token=token)
    try:
        agendas = await google.list_calendars()
    except CalendarError as exc:
        raise _google_fora() from exc
    finally:
        await google.aclose()
    conta = next((a.id for a in agendas if a.is_primary), None)
    if conta is None:
        raise PedidoInvalido(
            "google_refused", "Essa conta do Google não tem uma agenda."
        )

    atuais = await repo.listar(db, user_id)
    if len(atuais) >= MAXIMO and conta not in {c.conta for c in atuais}:
        raise Conflito(
            "too_many_connections",
            f"No máximo {MAXIMO} contas do Google. Desconecte uma antes.",
        )
    conexao = await repo.gravar(
        db,
        user_id,
        provedor=GOOGLE,
        conta=conta,
        credencial=_cifrar(
            user_id,
            {
                "access": tokens.access,
                "expira": tokens.expira,
                "refresh": tokens.refresh,
            },
        ),
        escopos=tokens.escopos,
    )
    await repo.guardar_agendas(db, user_id, conexao, agendas)
    if pedido.get("espelhar") and google_oauth.ESPELHAR in tokens.escopos:
        # Foi para ligar o espelho que a pessoa voltou ao Google.
        await definir_espelho(db, user_id, conexao, ligado=True, tirar_agenda=False)
    await _ler_logo(user_id, conexao)
    return conexao


def _google_fora() -> Conflito:
    return Conflito(
        "google_unavailable", "O Google não respondeu agora. Tente em alguns minutos."
    )


# ---------------------------------------------------------------
# O que a tela mostra e muda
# ---------------------------------------------------------------
@dataclass(frozen=True)
class Vista:
    conexao: Conexao
    agendas: list[Row]

    @property
    def pode_espelhar(self) -> bool:
        return google_oauth.ESPELHAR in self.conexao.escopos


async def listar(db: AsyncSession, user_id: UUID) -> list[Vista]:
    selecoes: Sequence[Row] = await repo.selecoes(db, user_id)
    return [
        Vista(
            conexao=c,
            agendas=[
                s
                for s in selecoes
                # A "Age" se liga no espelho, e não aqui.
                if s.connection_id == c.id and s.agenda != c.espelho_agenda
            ],
        )
        for c in await repo.listar(db, user_id)
    ]


async def _uma(db: AsyncSession, user_id: UUID, conexao: UUID) -> Conexao:
    achada = await repo.uma(db, user_id, conexao)
    if achada is None:
        raise NaoEncontrado("connection_not_found", "Essa conexão não existe mais.")
    return achada


async def _ler_logo(user_id: UUID, conexao: UUID) -> None:
    """Adianta a leitura. Sem a fila, a varredura de cada minuto a faz."""
    try:
        arq = await get_arq()
        await arq.enqueue_job(
            LER_AGORA,
            str(user_id),
            str(conexao),
            _queue_name=FILA,
            # Depois de esta transação gravar.
            _defer_by=2,
        )
    except Exception as exc:  # noqa: BLE001
        log.warning("leitura imediata não entrou na fila: %s", descreve(exc))


async def ler_agora(db: AsyncSession, user_id: UUID, conexao: UUID) -> None:
    await _uma(db, user_id, conexao)
    await repo.adiantar(db, user_id, conexao)
    await _ler_logo(user_id, conexao)


async def mudar_agenda(
    db: AsyncSession,
    user_id: UUID,
    selecao: UUID,
    *,
    ler: bool | None,
    titulos: bool | None,
) -> None:
    conexao = await repo.mudar_selecao(db, user_id, selecao, ler=ler, titulos=titulos)
    if conexao is None:
        raise NaoEncontrado("calendar_not_found", "Essa agenda não existe mais.")
    if ler:
        await repo.adiantar(db, user_id, conexao)
        await _ler_logo(user_id, conexao)


async def definir_espelho(
    db: AsyncSession,
    user_id: UUID,
    conexao: UUID,
    *,
    ligado: bool,
    tirar_agenda: bool,
) -> None:
    """Liga, desliga ou retoma o envio para a agenda "Age"."""
    c = await _uma(db, user_id, conexao)
    if ligado:
        if google_oauth.ESPELHAR not in c.escopos:
            raise Conflito(
                "consent_needed", "Falta permitir no Google que o Age crie uma agenda."
            )
        if c.espelho_pausa:
            # Retomar é pôr de volta tudo que o Age tem. Se a agenda sumiu,
            # numa nova; se só esvaziou, na mesma.
            sumiu = c.espelho_pausa == "calendar_gone"
            await repo.guardar_agenda_do_espelho(
                db, user_id, conexao, None if sumiu else c.espelho_agenda
            )
    await repo.definir_espelho(db, user_id, conexao, ligado)
    if ligado:
        await _ler_logo(user_id, conexao)
    elif tirar_agenda and c.espelho_agenda:
        google = abrir(c)
        try:
            await google.apagar_agenda(c.espelho_agenda)
        except CalendarError as exc:
            if exc.http not in (404, 410):
                raise _google_fora() from exc
        finally:
            await google.aclose()
        await repo.guardar_agenda_do_espelho(db, user_id, conexao, None)


async def desconectar(
    db: AsyncSession, user_id: UUID, conexao: UUID, *, tirar_agenda: bool = False
) -> None:
    """Sai do Google e apaga a cópia daqui, mesmo que o Google não responda."""
    c = await _uma(db, user_id, conexao)
    try:
        google = abrir(c)
        try:
            if tirar_agenda and c.espelho_agenda:
                await google.apagar_agenda(c.espelho_agenda)
        finally:
            await google.aclose()
            await google_oauth.revogar(str(_decifrar(c)["refresh"]))
    except CalendarError as exc:
        log.warning("conexão %s saiu sem o Google confirmar: %s", c.id, descreve(exc))
    await repo.apagar(db, user_id, conexao)


async def desconectar_tudo(db: AsyncSession, user_id: UUID) -> None:
    for c in await repo.listar(db, user_id):
        await desconectar(db, user_id, c.id)
