"""Quanto um turno pode gastar antes de parar e devolver o que tem.

ARQUITETURA.md §5.1. O laço já parava em N iterações, mas uma iteração
não tem tamanho: o modelo pode pedir cem ferramentas de uma vez, e cada
volta relê a conversa inteira, PDF incluído. Aqui ficam os tetos do que
custa de verdade: tokens, dinheiro, chamadas de ferramenta e tempo.

Os tetos são conferidos ENTRE iterações. O turno que estoura termina com
o que já foi feito e um aviso, em vez de jogar fora o que foi pago.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.ports.llm import Usage

AVISO_CONSULTAS = (
    "Cheguei ao limite de consultas neste turno. "
    "Posso continuar se você me der mais contexto."
)
AVISO_TAMANHO = (
    "Este pedido ficou grande demais para uma resposta só. "
    "Parei aqui; peça a próxima parte e eu continuo."
)
AVISO_TEMPO = (
    "Este pedido estava demorando demais. "
    "Parei aqui; peça a próxima parte e eu continuo."
)


@dataclass(frozen=True)
class Orcamento:
    """Tetos de um turno. `None` em um campo é sem teto."""

    tokens: int | None = None
    custo_usd: float | None = None
    chamadas_de_ferramenta: int | None = None
    segundos: float | None = None

    def aviso(
        self, *, usage: Usage, custo_usd: float | None, segundos: float
    ) -> str | None:
        """A frase para encerrar o turno, ou `None` se ainda cabe."""
        if self.segundos is not None and segundos >= self.segundos:
            return AVISO_TEMPO
        gastos = usage.prompt_tokens + usage.completion_tokens
        if self.tokens is not None and gastos >= self.tokens:
            return AVISO_TAMANHO
        # Modelo sem preço conhecido tem custo `None`: aí vale o teto de
        # tokens, que não depende de tabela.
        if (
            self.custo_usd is not None
            and custo_usd is not None
            and custo_usd >= self.custo_usd
        ):
            return AVISO_TAMANHO
        return None

    def cabe_ferramenta(self, feitas: int) -> bool:
        return (
            self.chamadas_de_ferramenta is None or feitas < self.chamadas_de_ferramenta
        )
