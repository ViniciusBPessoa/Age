"""Consumo por período, somado de `ai.turn_usage`.

**A fonte é `ai.turn_usage`, não `core.usage_log`.** As duas guardam o
mesmo uso, mas a primeira tem `turn_id` e `used_instance_key` e a
segunda não — ela é uma cópia estritamente mais pobre, feita para que o
schema do core tenha a trilha de auditoria. O core-api já lê
`ai.turn_usage` em `llm.py` (a soma da cota), pelo GRANT de leitura do
schema `ai`, então agregar a partir da fonte rica não custa nada e livra
o painel de depender de o dreno preguiçoso ter rodado.

Duas decisões de SQL decidem se o gráfico mente:

1. **`date_trunc` no fuso da conta.** Uso às 21h em São Paulo pertence
   àquele dia; truncar em UTC o empurraria para o seguinte, e a série
   inteira ficaria deslocada.
2. **`generate_series` para os dias sem uso.** Sem isso o gráfico
   comprime os vãos, e um fim de semana parado parece não ter
   existido — sete barras seguidas mentiriam sobre o ritmo da semana.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import Row, text
from sqlalchemy.ext.asyncio import AsyncSession

# `date_trunc` e `interval` recebem o passo como texto. O valor vem de
# um `Literal` do Pydantic, mas ele não entra na query direto: entra por
# este dicionário. Um `Literal` validado é defesa em outro arquivo, e
# basta alguém relaxar o tipo "para aceitar trimestre" para abrir
# injeção. Constante local não tem esse caminho.
_PASSOS = {
    "day": ("day", "1 day"),
    "week": ("week", "1 week"),
    "month": ("month", "1 month"),
}


async def serie(
    db: AsyncSession,
    user_id: UUID,
    inicio: datetime,
    fim: datetime,
    *,
    passo: str,
    tz: str,
) -> Sequence[Row]:
    passo_sql, intervalo = _PASSOS[passo]
    # Série temporal. `AT TIME ZONE :tz` converte o instante para a hora
    # local da conta ANTES de truncar, que é o que põe o uso das 21h no
    # dia certo. O LEFT JOIN com `generate_series` devolve os dias sem
    # uso, que a barra desenha como vão e não como ausência.
    return (
        await db.execute(
            text(
                f"""
                WITH dias AS (
                    SELECT generate_series(
                        date_trunc(
                            '{passo_sql}', (:inicio)::timestamptz AT TIME ZONE :tz
                        ),
                        date_trunc(
                            '{passo_sql}', (:fim)::timestamptz AT TIME ZONE :tz
                        ),
                        '{intervalo}'::interval
                    ) AS dia
                ),
                uso AS (
                    SELECT date_trunc(
                               '{passo_sql}', created_at AT TIME ZONE :tz
                           ) AS dia,
                           SUM(prompt_tokens)::bigint AS pt,
                           SUM(completion_tokens)::bigint AS ct,
                           SUM(cached_prompt_tokens)::bigint AS cached,
                           SUM(estimated_cost_usd) AS custo
                    FROM ai.turn_usage
                    WHERE user_id = :uid
                      AND created_at >= :inicio
                      AND created_at < :fim
                    GROUP BY 1
                )
                SELECT to_char(d.dia, 'YYYY-MM-DD'),
                       COALESCE(u.pt, 0), COALESCE(u.ct, 0),
                       u.cached, u.custo
                FROM dias d
                LEFT JOIN uso u ON u.dia = d.dia
                ORDER BY d.dia
                """
            ),
            {"uid": str(user_id), "inicio": inicio, "fim": fim, "tz": tz},
        )
    ).all()


async def por_modelo(
    db: AsyncSession,
    user_id: UUID,
    inicio: datetime,
    fim: datetime,
) -> Sequence[Row]:
    return (
        await db.execute(
            text(
                """
                SELECT provider_key, model,
                       SUM(prompt_tokens)::bigint,
                       SUM(completion_tokens)::bigint,
                       SUM(cached_prompt_tokens)::bigint,
                       SUM(estimated_cost_usd),
                       COUNT(*)::bigint
                FROM ai.turn_usage
                WHERE user_id = :uid
                  AND created_at >= :inicio
                  AND created_at < :fim
                GROUP BY provider_key, model
                ORDER BY SUM(prompt_tokens) DESC
                """
            ),
            {"uid": str(user_id), "inicio": inicio, "fim": fim},
        )
    ).all()


async def totais(
    db: AsyncSession,
    user_id: UUID,
    inicio: datetime,
    fim: datetime,
) -> Row | None:
    return (
        await db.execute(
            text(
                """
                SELECT COALESCE(SUM(prompt_tokens), 0)::bigint,
                       COALESCE(SUM(completion_tokens), 0)::bigint,
                       SUM(cached_prompt_tokens)::bigint,
                       SUM(estimated_cost_usd),
                       COUNT(*)::bigint
                FROM ai.turn_usage
                WHERE user_id = :uid
                  AND created_at >= :inicio
                  AND created_at < :fim
                """
            ),
            {"uid": str(user_id), "inicio": inicio, "fim": fim},
        )
    ).first()


async def gasto_da_casa_no_mes(db: AsyncSession, user_id: UUID) -> float:
    """O que a conta gastou no mês com a chave da instância, em USD."""
    linha = (
        await db.execute(
            text(
                """
                SELECT COALESCE(SUM(estimated_cost_usd), 0)
                FROM ai.turn_usage
                WHERE user_id = :uid
                  AND used_instance_key = true
                  AND created_at >= date_trunc('month', now())
                """
            ),
            {"uid": str(user_id)},
        )
    ).first()
    return float(linha[0]) if linha else 0.0


async def cota_mensal(db: AsyncSession, user_id: UUID) -> float | None:
    linha = (
        await db.execute(
            text("SELECT monthly_quota_usd FROM core.users WHERE id = :uid"),
            {"uid": str(user_id)},
        )
    ).first()
    # 0 no banco significa ilimitado, igual a NULL (migration 0010).
    return float(linha[0]) if linha and linha[0] else None
