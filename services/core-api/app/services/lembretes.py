"""Lembrete antes do compromisso (§5.12).

Exceção pedida pela pessoa à regra de §1.2: o Age continua sem cobrar, sem
puxar conversa e sem avisar nada por conta própria. Nasce desligado, e só
diz o que ela mesma marcou.
"""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from age_contracts.logs import descreve
from sqlalchemy import Row
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.push import (
    Aparelho,
    Entrega,
    aparelho_valido,
    chave_publica,
    enviar,
)
from app.core.crypto import cifrar_json, decifrar_json
from app.core.db import system_session, user_session
from app.core.erros import Conflito, NaoEncontrado, PedidoInvalido
from app.repositories import lembretes as repo

log = logging.getLogger("core-api.lembretes")

MAXIMO_DE_APARELHOS = 10


@dataclass(frozen=True)
class Situacao:
    minutos: int | None
    chave_publica: str
    aparelhos: list[Row]


async def ver(db: AsyncSession, user_id: UUID) -> Situacao:
    chave = chave_publica()
    return Situacao(
        minutos=await repo.minutos(db, user_id),
        chave_publica=chave,
        # Inscrito com a chave antiga não recebe: a tela oferece religar.
        aparelhos=[
            a for a in await repo.aparelhos(db, user_id) if a.server_key == chave
        ],
    )


async def definir(db: AsyncSession, user_id: UUID, antes: int | None) -> None:
    await repo.definir(db, user_id, antes)


async def ligar_aparelho(
    db: AsyncSession,
    user_id: UUID,
    *,
    sessao: UUID,
    endpoint: str,
    p256dh: str,
    auth: str,
    rotulo: str | None,
) -> None:
    chave = chave_publica()
    aparelho = Aparelho(endpoint=endpoint, p256dh=p256dh, auth=auth, chave=chave)
    if not aparelho_valido(aparelho):
        raise PedidoInvalido(
            "push_not_supported",
            "Este navegador usa um serviço de notificação que o Age não conhece.",
        )
    await repo.tirar_deslogados(db, user_id)
    marca = hashlib.sha256(endpoint.encode()).hexdigest()
    atuais = await repo.aparelhos(db, user_id)
    if len(atuais) >= MAXIMO_DE_APARELHOS and marca not in {
        a.endpoint_hash for a in atuais
    }:
        raise Conflito(
            "too_many_devices",
            f"No máximo {MAXIMO_DE_APARELHOS} aparelhos. Tire um da lista antes.",
        )
    inscricao = cifrar_json(
        user_id, {"endpoint": endpoint, "p256dh": p256dh, "auth": auth}
    )
    assert inscricao is not None
    await repo.guardar_aparelho(
        db,
        user_id,
        sessao=sessao,
        endpoint_hash=marca,
        inscricao=inscricao,
        chave=chave,
        rotulo=rotulo,
    )


async def tirar_aparelho(db: AsyncSession, user_id: UUID, aparelho: UUID) -> None:
    if not await repo.tirar_aparelho(db, user_id, aparelho):
        raise NaoEncontrado("device_not_found", "Esse aparelho não está na lista.")


def _abrir(user_id: UUID, linha: Row) -> Aparelho | None:
    dados = decifrar_json(user_id, linha.subscription_enc)
    if not isinstance(dados, dict):
        return None
    return Aparelho(**dados, chave=linha.server_key)


async def _entregar(
    user_id: UUID, linhas: list[Row], mensagem: dict[str, str], validade: int
) -> tuple[int, list[UUID]]:
    """Quantos receberam, e quais aparelhos não existem mais."""
    chegaram, mortos = 0, []
    for linha in linhas:
        aparelho = _abrir(user_id, linha)
        entrega = (
            await enviar(aparelho, mensagem, validade=validade)
            if aparelho
            else Entrega.ACABOU
        )
        if entrega == Entrega.OK:
            chegaram += 1
        elif entrega == Entrega.ACABOU:
            mortos.append(linha.id)
    return chegaram, mortos


async def testar(db: AsyncSession, user_id: UUID) -> int:
    """Manda um aviso agora, para a pessoa ver se chega."""
    linhas = list(await repo.aparelhos(db, user_id))
    if not linhas:
        raise PedidoInvalido("no_devices", "Ligue os lembretes neste aparelho antes.")
    chegaram, mortos = await _entregar(
        user_id,
        linhas,
        {
            "title": "Lembretes ligados",
            "body": "É assim que o Age avisa antes de um compromisso.",
            "tag": "teste",
            "url": "/settings",
        },
        validade=60,
    )
    for morto in mortos:
        await repo.tirar_aparelho(db, user_id, morto)
    return chegaram


# ---------------------------------------------------------------
# O que o core-worker roda a cada minuto
# ---------------------------------------------------------------
async def varrer(agora: datetime | None = None) -> int:
    """Avisa o que está chegando, em todas as contas que ligaram."""
    async with system_session() as db:
        contas = await repo.contas_com_lembrete(db)
    enviados = 0
    for user_id in contas:
        try:
            enviados += await _da_conta(user_id, agora or datetime.now(UTC))
        except Exception as exc:  # noqa: BLE001
            # Uma conta com defeito não pode calar as outras.
            log.warning("lembretes da conta %s falharam: %s", user_id, descreve(exc))
    return enviados


async def _da_conta(user_id: UUID, agora: datetime) -> int:
    # Três transações curtas, e nenhuma aberta durante a entrega: o serviço
    # de notificação pode demorar dez segundos para responder.
    async with user_session(user_id) as db:
        conta = await repo.conta(db, user_id)
        linhas = list(await repo.aparelhos(db, user_id)) if conta else []
        if conta is None or not linhas:
            return 0
        devidos = await repo.pegar_devidos(
            db, user_id, agora=agora, ate=agora + timedelta(minutes=conta.minutos)
        )
        if devidos:
            await repo.esquecer_antigos(db, user_id)

    enviados = 0
    for lembrete in devidos:
        chegaram, mortos = await _entregar(
            user_id,
            linhas,
            lembrete.mensagem(agora, ZoneInfo(conta.fuso)),
            validade=int((lembrete.inicio - agora).total_seconds()),
        )
        enviados += chegaram
        linhas = [x for x in linhas if x.id not in mortos]
        if chegaram and not mortos:
            continue
        async with user_session(user_id) as db:
            for morto in mortos:
                await repo.tirar_aparelho(db, user_id, morto)
            if not chegaram:
                await repo.devolver(db, user_id, lembrete)
    return enviados
