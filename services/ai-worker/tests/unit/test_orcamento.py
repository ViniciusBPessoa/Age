"""Um turno para antes de gastar sem limite.

O laço tinha teto de iterações e nada mais: uma iteração podia pedir cem
ferramentas, e cada volta relê a conversa inteira. Estes testes falham
sem `domain/orcamento.py` ligado no orquestrador.
"""

from __future__ import annotations

import os
from uuid import uuid4

os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://x@localhost/x")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
os.environ.setdefault("MASTER_KEY", "k" * 48)
os.environ.setdefault("SERVICE_JWT_SECRET", "s" * 48)

import pytest

from app.config import get_settings
from app.domain.orcamento import AVISO_CONSULTAS, AVISO_TAMANHO, AVISO_TEMPO, Orcamento
from app.domain.orchestrator import run_conversation_turn
from app.ports.llm import Chunk, Message, ModelCapabilities, Usage
from app.staging import MAXIMO_DE_PROPOSTAS, StagingBuilder

CAPS = ModelCapabilities(
    supports_tools=True,
    supports_parallel_tool_calls=True,
    supports_streaming=True,
    supports_system_role=True,
    supports_json_mode=True,
    context_window=1_000_000,
    max_output_tokens=1_000,
    cost_per_1m_input=1.0,
    cost_per_1m_output=1.0,
)


class Insaciavel:
    """Sempre pede mais ferramentas; nunca termina sozinho."""

    capabilities = CAPS

    def __init__(self, por_volta: int = 1, tokens: int = 10_000) -> None:
        self.por_volta, self.tokens, self.voltas = por_volta, tokens, 0
        self.recebidas: list[Message] = []

    async def stream(self, messages, tools=None, **_):
        self.voltas += 1
        self.recebidas = list(messages)
        for i in range(self.por_volta):
            yield Chunk(
                tool_call_delta={
                    "index": i,
                    "id": f"c{self.voltas}-{i}",
                    "function": {"name": "get_events", "arguments": "{}"},
                }
            )
        yield Chunk(
            usage=Usage(prompt_tokens=self.tokens, completion_tokens=0),
            finish_reason="tool_calls",
        )


async def _roda(provedor, orcamento, relogio=lambda: 0.0):
    executadas: list[str] = []

    async def executar(nome, _args):
        executadas.append(nome)
        return "{}"

    async def nada(*_):
        return None

    async def nao():
        return False

    resultado = await run_conversation_turn(
        provider=provedor,
        messages=[Message(role="user", content="oi")],
        tools=[],
        execute_tool=executar,
        emit_text=nada,
        emit_tool_start=nada,
        emit_tool_end=nada,
        is_cancelled=nao,
        orcamento=orcamento,
        relogio=relogio,
    )
    return resultado, executadas


@pytest.mark.asyncio
async def test_teto_de_tokens_encerra_com_aviso() -> None:
    p = Insaciavel(tokens=10_000)
    r, _ = await _roda(p, Orcamento(tokens=25_000))
    assert p.voltas == 3
    assert r.text.endswith(AVISO_TAMANHO)
    assert r.finish_reason == "length"
    assert r.usage.prompt_tokens == 30_000


@pytest.mark.asyncio
async def test_teto_de_custo_encerra_com_aviso() -> None:
    p = Insaciavel(tokens=100_000)  # US$ 0,10 por volta
    r, _ = await _roda(p, Orcamento(custo_usd=0.15))
    assert p.voltas == 2
    assert r.text.endswith(AVISO_TAMANHO)


@pytest.mark.asyncio
async def test_teto_de_tempo_nao_comeca_outra_volta() -> None:
    p = Insaciavel()
    agora = iter(range(0, 10_000, 100))
    r, _ = await _roda(p, Orcamento(segundos=250), relogio=lambda: next(agora))
    assert p.voltas < 4
    assert r.text.endswith(AVISO_TEMPO)


@pytest.mark.asyncio
async def test_ferramenta_acima_do_teto_nao_roda_mas_recebe_resposta() -> None:
    """Chamada sem resposta no histórico faz o provedor recusar o turno."""
    p = Insaciavel(por_volta=100)
    r, executadas = await _roda(p, Orcamento(chamadas_de_ferramenta=5))
    assert len(executadas) == 5 == r.tool_calls_made
    pedidos = {c.id for m in p.recebidas for c in m.tool_calls}
    respondidos = {m.tool_call_id for m in p.recebidas if m.role == "tool"}
    assert pedidos and pedidos == respondidos


@pytest.mark.asyncio
async def test_teto_de_voltas_continua_valendo() -> None:
    p = Insaciavel()
    r, _ = await _roda(p, Orcamento())
    assert p.voltas == 8
    assert r.text.endswith(AVISO_CONSULTAS)


def test_a_configuracao_corta_antes_do_arq() -> None:
    """Se o ARQ cortar primeiro, o turno fica em `running` para sempre."""
    s = get_settings()
    assert (
        s.turn_soft_deadline_seconds
        < s.turn_hard_deadline_seconds
        < s.turn_timeout_seconds
    )
    assert s.turn_max_tokens and s.turn_max_cost_usd and s.turn_max_tool_calls


def test_proposta_demais_vira_erro_para_o_modelo() -> None:
    b = StagingBuilder(user_id=uuid4(), conversation_id=uuid4())
    for _ in range(MAXIMO_DE_PROPOSTAS):
        b.stage_delete(event_id="e", reason="r")
    with pytest.raises(ValueError, match="propostas neste turno"):
        b.stage_delete(event_id="e", reason="r")
    assert len(b.items) == MAXIMO_DE_PROPOSTAS
