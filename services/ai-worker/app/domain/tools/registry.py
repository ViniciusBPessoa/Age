"""Registro e despacho de ferramentas.

ARQUITETURA.md §5.2. O despacho é por nome, vindo de um registro — não
há `if name == "get_events"` no orquestrador.

As ferramentas de ESCRITA não recebem acesso ao provedor de calendário.
Isso não é descuido: é o que torna estruturalmente impossível uma tool
de escrita tocar a agenda. Ela só pode chamar o `PlanBuilder`.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any
from uuid import UUID

from age_contracts.logs import descreve

from app.ports.llm import ToolSpec

log = logging.getLogger("ai-worker.tools")


class ToolCategory(StrEnum):
    READ = "read"
    WRITE = "write"
    RECORD = "record"


@dataclass
class ToolContext:
    """O que uma ferramenta pode acessar.

    `plan_builder` é um objeto opaco aqui para o núcleo do worker não
    importar o domínio do core-api: as tools de escrita o recebem já
    construído pelo chamador.
    """

    user_id: UUID
    conversation_id: UUID
    timezone: str
    # Leitura de agenda: callback injetado, não acesso direto ao banco.
    read_calendar: Callable[..., Awaitable[Any]] | None = None
    plan_builder: Any | None = None
    preferences: dict[str, Any] = field(default_factory=dict)
    # Busca na web: mesmo padrão de injeção do `read_calendar` — a tool
    # fica pura e o cliente HTTP mora fora do domínio (§5.10).
    search_web: Callable[..., Awaitable[Any]] | None = None
    # Orçamento de busca, decidido pelo BOTÃO da pessoa e não pelo
    # modelo: aprofundado lê o conteúdo das páginas (~6.500 tokens
    # contra ~1.200). Deixar o modelo escolher seria deixá-lo gastar.
    deep_search: bool = False
    # Este turno tem texto de terceiros no contexto: página da web, PDF
    # ou imagem. `run_turn` liga pelos anexos; `execute_tool`, quando uma
    # tool de web roda. Nunca volta a `False`: o que foi lido continua
    # lido até o fim do turno.
    leu_conteudo_externo: bool = False
    # As ferramentas oferecidas ao modelo neste turno. Pedido de qualquer
    # outra é negado, exista ela ou não. `None` = sem lista (testes).
    oferecidas: frozenset[str] | None = None


ToolHandler = Callable[[ToolContext, dict], Awaitable[dict]]


@dataclass(frozen=True)
class RegisteredTool:
    name: str
    description: str
    parameters: dict
    category: ToolCategory
    handler: ToolHandler


_REGISTRY: dict[str, RegisteredTool] = {}


def register_tool(
    *,
    name: str,
    description: str,
    parameters: dict,
    category: ToolCategory,
) -> Callable[[ToolHandler], ToolHandler]:
    def decorator(handler: ToolHandler) -> ToolHandler:
        if name in _REGISTRY:
            raise ValueError(f"ferramenta '{name}' já registrada")
        _REGISTRY[name] = RegisteredTool(
            name=name,
            description=description,
            parameters=parameters,
            category=category,
            handler=handler,
        )
        return handler

    return decorator


# Ferramentas que dependem da API de busca do provedor (§5.1.3). Ficam
# numa constante, e não num `if nome.startswith("web_")`: o prefixo é
# convenção de nome, e uma tool nova chamada `web_hook` entraria na
# regra sem querer.
TOOLS_DE_WEB = frozenset({"web_search", "web_fetch"})


# Aprovam propostas pendentes por palavra. Num turno que leu conteúdo de
# fora, a "palavra" pode ser do documento, não da pessoa.
TOOLS_QUE_APROVAM = frozenset({"apply_proposals"})

_SO_PELO_CARTAO = {
    "error": "aprovacao_so_pelo_cartao",
    "instruction": (
        "Esta conversa tem conteúdo de fora (página, PDF ou imagem), então "
        "a aprovação é só pelo cartão da proposta. Nada foi aplicado. Diga "
        "isso à pessoa e peça que ela aprove no cartão."
    ),
}


def _propor_registro(name: str, arguments: dict, ctx: ToolContext) -> dict:
    """Uma gravação direta vira item de proposta, para a pessoa aprovar.

    Vale para TODA tool `RECORD`, não para uma lista de nomes: tool nova
    desta categoria já nasce coberta. Os argumentos são validados pelo
    core-api, que monta o texto do cartão a partir do que está no banco,
    não do que o modelo escreveu.
    """
    if ctx.plan_builder is None:
        return {"error": "não é possível registrar isso neste turno"}
    item_id = ctx.plan_builder.stage_record(tool=name, args=arguments)
    return {
        "staged": True,
        "diff_item_id": item_id,
        "instruction": (
            "NÃO foi gravado. Como esta conversa tem conteúdo de fora "
            "(página, PDF ou imagem), virou proposta: a pessoa aprova no "
            "cartão. Diga que está esperando a aprovação dela; nunca diga "
            "que salvou ou registrou."
        ),
    }


def build_tool_specs(
    *,
    include_write: bool = True,
    include_record: bool = True,
    include_web: bool = True,
) -> list[ToolSpec]:
    """Especificações para enviar ao modelo.

    `include_write=False` serve a um caso real: num turno em que o
    usuário só fez uma pergunta, oferecer tools de escrita convida o
    modelo a propor mudança que ninguém pediu (§5.9).
    """
    specs: list[ToolSpec] = []
    for tool in _REGISTRY.values():
        if tool.category == ToolCategory.WRITE and not include_write:
            continue
        if tool.category == ToolCategory.RECORD and not include_record:
            continue
        # Provedor sem busca na web não recebe as tools de busca: elas
        # falhariam em toda chamada, e o modelo tentaria de novo.
        if tool.name in TOOLS_DE_WEB and not include_web:
            continue
        specs.append(
            ToolSpec(
                name=tool.name,
                description=tool.description,
                parameters=tool.parameters,
            )
        )
    return sorted(specs, key=lambda s: s.name)


async def execute_tool(
    name: str, arguments: dict, context: ToolContext
) -> str:
    """Decide se pode, executa e devolve JSON para o modelo.

    A decisão é código, não prompt. Um PDF pode convencer o modelo a
    chamar `save_preference`; não pode convencer esta função.

    O resultado é sempre string JSON porque é o que vai no `content` de
    uma mensagem `role="tool"`. Erro de ferramenta volta como dado, não
    como exceção: o modelo pode tentar outro caminho (§5.1).
    """
    tool = _REGISTRY.get(name)
    if tool is None or (
        context.oferecidas is not None and name not in context.oferecidas
    ):
        log.warning("ferramenta negada: %s", name if tool else "(desconhecida)")
        return json.dumps(
            {"error": "essa ferramenta não existe neste turno"}, ensure_ascii=False
        )

    try:
        if name in TOOLS_DE_WEB:
            # Antes de executar: se a leitura falhar no meio, melhor pedir
            # aprovação à toa que confiar no que já entrou.
            context.leu_conteudo_externo = True
        if context.leu_conteudo_externo:
            if tool.category == ToolCategory.RECORD:
                return json.dumps(
                    _propor_registro(name, arguments, context), ensure_ascii=False
                )
            if name in TOOLS_QUE_APROVAM:
                return json.dumps(_SO_PELO_CARTAO, ensure_ascii=False)
        result = await tool.handler(context, arguments)
    except Exception as exc:  # noqa: BLE001
        log.warning("ferramenta %s falhou: %s", name, descreve(exc))
        return json.dumps({"error": str(exc)}, ensure_ascii=False)

    return json.dumps(result, ensure_ascii=False, default=str)


def tool_category(name: str) -> ToolCategory | None:
    tool = _REGISTRY.get(name)
    return tool.category if tool else None


def registered_names() -> list[str]:
    return sorted(_REGISTRY)
