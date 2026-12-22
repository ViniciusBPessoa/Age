"""Um registro que precisa de aprovação.

ARQUITETURA.md §9.4. Marcar uma sessão feita ou guardar uma preferência
grava direto, porque é fato dito pela pessoa (§5.2). Quando a conversa
tem conteúdo de terceiros (página, PDF, imagem), o pedido pode ter vindo
de lá, e aí ele vira item de proposta como os outros.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass(frozen=True)
class Registro:
    tool: str
    # O que a pessoa lê no cartão. Montado a partir do banco e dos valores
    # que serão gravados, nunca de texto livre do modelo.
    title: str
    args: dict[str, Any] = field(default_factory=dict)
    # Como estava antes, para o desfazer. Preenchido ao aplicar.
    anterior: dict[str, Any] | None = None


class Registrador(Protocol):
    """Porta do executor para gravar e desfazer registros."""

    async def aplicar(self, registro: Registro) -> Registro:
        """Grava e devolve o registro com `anterior` preenchido."""
        ...

    async def desfazer(self, registro: Registro) -> None: ...
