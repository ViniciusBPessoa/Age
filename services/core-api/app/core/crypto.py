"""O cofre, com a chave deste serviço.

A cifra vive em `packages/age-cofre` e é a mesma nos dois serviços
(ARQUITETURA.md §2.5). Aqui só se diz de onde vem a `MASTER_KEY`.
"""

from __future__ import annotations

import logging
from functools import lru_cache

from age_cofre import (
    ILEGIVEL,
    CofreDeConversas,
    DecryptionError,
    SecretBox,
    conversa_context,
    llm_context,
    oauth_context,
)

from app.core.config import get_settings

__all__ = [
    "ILEGIVEL",
    "DecryptionError",
    "SecretBox",
    "cifrar_bytes",
    "cifrar_json",
    "cifrar_texto",
    "conversa_context",
    "decifrar_bytes",
    "decifrar_json",
    "decifrar_texto",
    "llm_context",
    "oauth_context",
]


@lru_cache(maxsize=4)
def _box(master_key: str) -> SecretBox:
    return SecretBox(master_key)


def _cofre() -> SecretBox:
    return _box(get_settings().master_key)


_conversas = CofreDeConversas(lambda: _cofre(), logging.getLogger("core-api.crypto"))

cifrar_texto = _conversas.cifrar_texto
decifrar_texto = _conversas.decifrar_texto
cifrar_json = _conversas.cifrar_json
decifrar_json = _conversas.decifrar_json
cifrar_bytes = _conversas.cifrar_bytes
decifrar_bytes = _conversas.decifrar_bytes
