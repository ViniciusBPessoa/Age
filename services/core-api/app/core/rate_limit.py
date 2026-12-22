"""Rate limit por janela deslizante, no Redis.

ARQUITETURA.md §7.0 ("rate limit por usuário, com `429` e
`Retry-After`; limite separado e mais baixo para rotas que disparam
LLM") e §9.1 ("por usuário e por IP").

**Por que janela deslizante e não contador por janela fixa.** O contador
fixo (`INCR` numa chave que expira a cada minuto) deixa passar o dobro
do limite na virada: 10 tentativas às 11:59:59 e 10 às 12:00:01 são 20
em dois segundos, e para força bruta de senha é justamente a rajada que
importa. Aqui cada tentativa é um membro de um `ZSET` com o timestamp
como score; a janela é consultada por intervalo, então não existe
virada.

O custo é um `ZSET` por sujeito em vez de um inteiro — alguns bytes por
chave, com expiração automática. Para o volume deste produto é
irrelevante, e o `ZREMRANGEBYSCORE` no início de cada chamada mantém o
conjunto do tamanho do limite, não do tráfego.

**Por que num pipeline e não em chamadas soltas.** As quatro operações
(limpar o que saiu da janela, contar, registrar, renovar o TTL) precisam
ser uma unidade: entre contar e registrar, duas requisições paralelas
leriam a mesma contagem e as duas passariam. `pipeline(transaction=True)`
embala num `MULTI/EXEC`, que o Redis executa sem intercalar.

**Falha do Redis não fecha a porta, nem a escancara.** Se o Redis cair, o
login continua funcionando, e o limite passa a ser contado na memória
deste processo. É pior que o Redis (cada processo conta o seu, e um
reinício zera), mas força bruta continua barrada. A queda é registrada em
log.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections import OrderedDict, deque
from dataclasses import dataclass

from age_contracts.logs import apelido, descreve
from fastapi import HTTPException, status

from app.core.config import get_settings
from app.core.redis import get_redis

log = logging.getLogger("core-api.rate_limit")


@dataclass(frozen=True)
class Limit:
    """Quantas vezes (`times`) em quantos segundos (`seconds`)."""

    times: int
    seconds: int

    def __post_init__(self) -> None:
        if self.times < 1 or self.seconds < 1:
            raise ValueError("limite precisa de times>=1 e seconds>=1")


@dataclass(frozen=True)
class Verdict:
    """Resultado de uma consulta ao limite.

    `retry_after` é inteiro e nunca zero quando bloqueado: o header
    `Retry-After` é em segundos, e "0" convidaria o cliente a repetir
    imediatamente — exatamente o que o limite quer evitar.
    """

    allowed: bool
    remaining: int
    retry_after: int


# ---------------------------------------------------------------
# Reserva local, para quando o Redis está fora
# ---------------------------------------------------------------
# Quantos sujeitos cabem na memória. Passou disso, sai o que está parado
# há mais tempo: quem varia o sujeito para encher a tabela não consegue
# derrubar o processo.
_MAXIMO_LOCAL = 20_000
_local: OrderedDict[str, deque[int]] = OrderedDict()

# Cada tentativa num Redis morto custa segundos, e um login faz várias.
_ESPERA_PELO_REDIS = 1.0
_PAUSA_APOS_QUEDA = 10.0
_queda: tuple[object, float] | None = None


def _redis_em_pausa(redis: object) -> bool:
    return (
        _queda is not None and _queda[0] is redis and time.monotonic() < _queda[1]
    )


def _registra_queda(redis: object) -> None:
    global _queda
    _queda = (redis, time.monotonic() + _PAUSA_APOS_QUEDA)


def _allow_local(key: str, limit: Limit, now_ms: int) -> Verdict:
    """A mesma janela deslizante, sem Redis."""
    janela = limit.seconds * 1000
    marcas = _local.pop(key, None)
    if marcas is None:
        # Uma a mais que o limite basta para decidir; o resto é memória
        # que o atacante controlaria.
        marcas = deque(maxlen=limit.times + 1)
    _local[key] = marcas
    while len(_local) > _MAXIMO_LOCAL:
        _local.popitem(last=False)

    while marcas and marcas[0] <= now_ms - janela:
        marcas.popleft()
    usadas = len(marcas)
    marcas.append(now_ms)
    if usadas < limit.times:
        return Verdict(
            allowed=True, remaining=limit.times - usadas - 1, retry_after=0
        )
    restante = (marcas[0] + janela - now_ms + 999) // 1000
    return Verdict(
        allowed=False,
        remaining=0,
        retry_after=max(1, min(limit.seconds, restante)),
    )


async def allow(bucket: str, subject: str, limit: Limit) -> Verdict:
    """Registra uma tentativa e diz se ela cabe no limite.

    `bucket` é o grupo ("login", "llm"), `subject` é quem está sendo
    limitado (um id de usuário, um IP, um e-mail). Os dois entram na
    chave, então limites diferentes sobre o mesmo sujeito não se
    misturam.

    **A tentativa bloqueada também é registrada**, e isso é deliberado:
    quem insiste depois do `429` empurra a janela para frente e demora
    mais a ser liberado. É o comportamento desejado contra força bruta,
    porque o atacante é justamente quem continua tentando — e o
    cliente legítimo respeita o `Retry-After` e não gasta tentativa.

    A consequência prática é que o `Retry-After` é medido a partir da
    tentativa mais antiga ainda na janela, não a partir da primeira que
    foi aceita.
    """
    key = f"rl:{bucket}:{subject}"
    now_ms = int(time.time() * 1000)
    window_ms = limit.seconds * 1000
    cutoff = now_ms - window_ms

    redis = get_redis()
    if _redis_em_pausa(redis):
        return _allow_local(key, limit, now_ms)

    try:
        pipe = redis.pipeline(transaction=True)
        pipe.zremrangebyscore(key, 0, cutoff)
        pipe.zcard(key)
        # Membro único por tentativa: duas no mesmo milissegundo têm o
        # mesmo score, e com membro igual a segunda sobrescreveria a
        # primeira em vez de contar.
        pipe.zadd(key, {f"{now_ms}-{time.monotonic_ns()}": now_ms})
        pipe.expire(key, limit.seconds + 1)
        # Para o `Retry-After`: quando bloqueado, o que libera vaga é a
        # tentativa mais ANTIGA da janela sair dela.
        pipe.zrange(key, 0, 0, withscores=True)
        async with asyncio.timeout(_ESPERA_PELO_REDIS):
            _, used, _, _, oldest = await pipe.execute()
    except Exception as exc:
        _registra_queda(redis)
        log.error(
            "rate limit indisponível no Redis (bucket=%s); contando na "
            "memória deste processo: %s",
            bucket,
            descreve(exc),
        )
        return _allow_local(key, limit, now_ms)

    # `used` é a contagem ANTES do `zadd` desta tentativa, então a
    # tentativa atual é a de número `used + 1`.
    if used < limit.times:
        return Verdict(
            allowed=True, remaining=limit.times - used - 1, retry_after=0
        )

    retry_after = limit.seconds
    if oldest:
        oldest_ms = int(oldest[0][1])
        # Ceil, não round: arredondar para baixo devolveria um horário
        # em que a vaga ainda não existe, e a repetição falharia de novo.
        restante = (oldest_ms + window_ms - now_ms + 999) // 1000
        retry_after = max(1, min(limit.seconds, restante))

    return Verdict(allowed=False, remaining=0, retry_after=retry_after)


async def reset(bucket: str, subject: str) -> None:
    """Zera a contagem. Usado no sucesso do login e nos testes.

    Sem isto, dez tentativas certas seguidas (trocar de dispositivo,
    testar a conta) bloqueariam como se fossem ataque. Quem acertou a
    senha provou que não é força bruta.
    """
    key = f"rl:{bucket}:{subject}"
    _local.pop(key, None)
    redis = get_redis()
    if _redis_em_pausa(redis):
        return
    try:
        async with asyncio.timeout(_ESPERA_PELO_REDIS):
            await redis.delete(key)
    except Exception as exc:
        _registra_queda(redis)
        log.warning("falha ao limpar rate limit %s: %s", bucket, descreve(exc))


def parse_limit(spec: str) -> Limit:
    """Lê `"5/900"` como 5 vezes em 900 segundos.

    Formato compacto porque vem de variável de ambiente, onde um objeto
    aninhado seria pior de escrever e de ler.
    """
    try:
        times, seconds = spec.split("/", 1)
        return Limit(times=int(times), seconds=int(seconds))
    except (ValueError, TypeError) as exc:
        raise ValueError(
            f'limite inválido: {spec!r}; esperado "vezes/segundos", ex. "5/900"'
        ) from exc


def too_many_requests(verdict: Verdict, message: str) -> HTTPException:
    """O `429` no formato de erro de §7.3, com `Retry-After`.

    `code` é estável (`rate_limited`) para o front mapear; `message` é o
    fallback em pt-BR e diz quanto esperar, porque "tente mais tarde"
    sem número é o tipo de aviso que não ajuda ninguém.
    """
    return HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        detail={
            "error": {
                "code": "rate_limited",
                "message": message,
                "details": {"retry_after_seconds": verdict.retry_after},
            }
        },
        headers={"Retry-After": str(verdict.retry_after)},
    )


async def enforce(
    bucket: str, subject: str, spec: str, message: str
) -> None:
    """Consulta o limite e levanta `429` se estourou.

    É o único ponto que as rotas chamam. Respeita
    `rate_limit_enabled=false`, que é como o smoke test e o CI rodam
    dezenas de logins de um IP só sem ter que desviar do caminho real.
    """
    settings = get_settings()
    if not settings.rate_limit_enabled:
        return

    verdict = await allow(bucket, subject, parse_limit(spec))
    if not verdict.allowed:
        # Log em `warning`: estouro de limite é sinal operacional, e
        # sem registro não há como notar um ataque em curso. O sujeito
        # vai como apelido: doze letras já eram um e-mail curto inteiro.
        log.warning(
            "rate limit estourado bucket=%s subject=%s retry_after=%ss",
            bucket,
            apelido(subject),
            verdict.retry_after,
        )
        raise too_many_requests(verdict, message)
