"""O que a pessoa lê quando o provedor de LLM falha.

Regra única: **nada do corpo da resposta do provedor chega à tela, ao
banco ou ao log**. O corpo é texto de terceiro. Pode trazer pedaço da
chave ("Incorrect API key provided: sk-ab...yz"), do pedido ou, quando o
endereço era escolhido pelo usuário, de um serviço interno.

As mensagens seguem §5.9.13: dizem o que aconteceu, o estado real e o
próximo passo.
"""

from __future__ import annotations

from app.ports.llm import LLMError

NAO_CONFIRMADA = (
    "O provedor não confirmou a chave agora. Confira se ela está ativa e "
    "verifique de novo."
)


def mensagem_amigavel(exc: LLMError) -> str:
    """Mensagem fixa por código de erro. Nunca `str(exc)`."""
    name = exc.provider or "o provedor"
    match exc.code:
        case "llm_auth_failed":
            return (
                f"A chave do {name} foi rejeitada. Confira em Configurações → Modelos."
            )
        case "llm_rate_limited":
            return (
                f"{name} limitou as requisições. Espere alguns segundos "
                "ou troque de modelo no seletor."
            )
        case "llm_timeout":
            return (
                f"{name} não respondeu. Tente de novo, ou troque de modelo "
                "— seu histórico é preservado."
            )
        case "llm_unavailable":
            return f"{name} está indisponível agora. Tente em instantes."
        case "llm_context_too_long":
            return (
                "A conversa ficou longa demais para este modelo. "
                "Comece uma conversa nova ou escolha um modelo com mais contexto."
            )
        case "llm_not_supported":
            return (
                "Este provedor não está disponível no Age. "
                "Escolha outro em Configurações → Modelos."
            )
        case "llm_malformed_tool_call":
            return "A resposta do modelo veio incompleta. Tente de novo."
        case _:
            return (
                f"{name} recusou este pedido. Tente de novo, ou troque de "
                "modelo no seletor."
            )
