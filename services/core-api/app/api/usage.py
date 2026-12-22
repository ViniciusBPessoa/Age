"""Consumo de tokens e custo, por período (§12).

A medição existe desde o M1 — `ai.turn_usage` guarda tokens, custo,
modelo e turno a cada resposta —, mas nada a lia. `core.usage_log`, que
um comentário chamava de "o que a tela de custo lê", era write-only: a
tela não existia.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel

from app.core.deps import CurrentUser, DbSession
from app.core.limites import Instante
from app.services import usage

router = APIRouter(prefix="/usage", tags=["usage"])


# Teto de pontos devolvidos. A tela amarra o passo ao período, mas a
# rota é pública: sem isto, `?bucket=day` em dez anos devolve 3650
# linhas e um gráfico ilegível.
_MAX_PONTOS = 400


class UsageBucketOut(BaseModel):
    """Um ponto da série temporal, já no fuso da conta."""

    day: str
    prompt_tokens: int
    completion_tokens: int
    cached_prompt_tokens: int | None
    # `None` quando nenhum uso do período tinha preço conhecido, ou
    # quando não houve uso. Nunca `0.0`, que afirmaria gratuidade.
    estimated_cost_usd: float | None


class UsageByModelOut(BaseModel):
    provider_key: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    cached_prompt_tokens: int | None
    estimated_cost_usd: float | None
    turns: int


class UsageSummaryOut(BaseModel):
    period_start: datetime
    period_end: datetime
    bucket: Literal["day", "week", "month"]
    timezone: str
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    cached_prompt_tokens: int | None
    estimated_cost_usd: float | None
    turns: int
    # Decidido no servidor para que desligar seja um UPDATE, não um
    # deploy do front.
    show_cost: bool


class UsageReportOut(UsageSummaryOut):
    buckets: list[UsageBucketOut]
    by_model: list[UsageByModelOut]


def _opcional(valor: object) -> float | None:
    """`SUM` de coluna toda nula devolve `NULL`, e isso é informação."""
    return None if valor is None else float(valor)


def _inteiro_opcional(valor: object) -> int | None:
    return None if valor is None else int(valor)


@router.get("/summary", response_model=UsageReportOut)
async def usage_summary(
    user: CurrentUser,
    db: DbSession,
    start: Annotated[Instante | None, Query()] = None,
    end: Annotated[Instante | None, Query()] = None,
    bucket: Annotated[Literal["day", "week", "month"], Query()] = "day",
) -> UsageReportOut:
    """Tokens e custo do período, por dia e por modelo.

    Sem período, os últimos 30 dias — a janela que responde "quanto eu
    gastei este mês?" sem o usuário precisar escolher nada.
    """
    agora = datetime.now(UTC)
    fim = end or agora
    inicio = start or (fim - timedelta(days=30))

    if inicio >= fim:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="O início do período tem de vir antes do fim.",
        )

    dias = (fim - inicio).days + 1
    pontos = dias if bucket == "day" else dias // (7 if bucket == "week" else 28)
    if pontos > _MAX_PONTOS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"Período longo demais para o passo '{bucket}': daria "
                f"{pontos} pontos. Use um passo maior."
            ),
        )

    uso = await usage.consumo(db, user.id, inicio=inicio, fim=fim, bucket=bucket)
    totais = uso.totais
    pt, ct, cached, custo, turnos = totais if totais else (0, 0, None, None, 0)

    return UsageReportOut(
        period_start=uso.inicio,
        period_end=uso.fim,
        bucket=bucket,
        timezone=uso.fuso,
        prompt_tokens=int(pt),
        completion_tokens=int(ct),
        total_tokens=int(pt) + int(ct),
        cached_prompt_tokens=_inteiro_opcional(cached),
        estimated_cost_usd=_opcional(custo),
        turns=int(turnos),
        show_cost=uso.mostra_custo,
        buckets=[
            UsageBucketOut(
                day=linha[0],
                prompt_tokens=int(linha[1]),
                completion_tokens=int(linha[2]),
                cached_prompt_tokens=_inteiro_opcional(linha[3]),
                estimated_cost_usd=_opcional(linha[4]),
            )
            for linha in uso.serie
        ],
        by_model=[
            UsageByModelOut(
                provider_key=linha[0],
                model=linha[1],
                prompt_tokens=int(linha[2]),
                completion_tokens=int(linha[3]),
                cached_prompt_tokens=_inteiro_opcional(linha[4]),
                estimated_cost_usd=_opcional(linha[5]),
                turns=int(linha[6]),
            )
            for linha in uso.por_modelo
        ],
    )
