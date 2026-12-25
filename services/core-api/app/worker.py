"""core-worker: o que o core-api faz sem ninguém pedir.

Mesma imagem e mesmas camadas, em outro processo. Não é o ai-worker porque
aquele lê página da internet e arquivo, e não grava em `core`: agenda,
aparelho e credencial ficam longe dele (§3.4).

    arq app.worker.WorkerSettings
"""

from __future__ import annotations

import logging
from uuid import UUID

from arq import cron, func
from arq.connections import RedisSettings

from app.core import tracing
from app.core.config import get_settings
from app.core.db import dispose_engine
from app.services import lembretes, sincronizacao

tracing.configure_logging(logging.INFO)
log = logging.getLogger("core-worker")

# O mesmo tempo que a conexão fica reservada.
_LEITURA = int(sincronizacao.VEZ.total_seconds())


async def avisar(ctx: dict) -> int:
    enviados = await lembretes.varrer()
    if enviados:
        log.info("%d lembretes entregues", enviados)
    return enviados


async def ler_google(ctx: dict) -> int:
    lidas = await sincronizacao.varrer()
    if lidas:
        log.info("%d conexões do Google lidas", lidas)
    return lidas


async def ler_conexao(ctx: dict, user_id: str, conexao: str) -> bool:
    """Alguém acabou de conectar, ou apertou "Ler agora"."""
    return await sincronizacao.ler(UUID(user_id), UUID(conexao))


async def encerrar(ctx: dict) -> None:
    await dispose_engine()


class WorkerSettings:
    # Fila própria: na do ai-worker, um pegaria o trabalho do outro.
    queue_name = "age:core"
    functions = [func(ler_conexao, timeout=_LEITURA, keep_result=0)]
    cron_jobs = [
        cron(avisar, second=0, timeout=55, keep_result=0),
        # Rodadas de minutos seguidos podem conviver: a conexão que uma
        # pegou, a outra não vê.
        cron(ler_google, second=20, timeout=_LEITURA, keep_result=0),
    ]
    on_shutdown = encerrar
    redis_settings = RedisSettings.from_dsn(str(get_settings().redis_url))
    max_jobs = 12
    max_tries = 1
    health_check_interval = 30
