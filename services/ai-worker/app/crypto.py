"""Cofre de segredos — espelho do módulo do core-api.

O worker precisa DECIFRAR a credencial de LLM para chamar o provedor
(§3.4: só ele fala com modelos). Cifrar credencial continua sendo do
core-api. Conteúdo de conversa o worker também CIFRA: é ele quem grava
a resposta do modelo em `ai.turn_outputs` (ver o fim do arquivo).

As duas cópias precisam produzir e ler o mesmo formato. Quem garante é
o vetor fixo em `tests/unit/test_cofre_compativel.py`, que existe nos
dois serviços com o MESMO blob.

Este arquivo é duplicado de propósito: movê-lo para `age-contracts`
faria o pacote compartilhado crescer para além de tipos de fronteira,
que é o sinal de que a linha de corte entre serviços está errada (§2.5).

ARQUITETURA.md §4.3. Duas decisões que importam:

1. **AAD por contexto.** O GCM aceita dados autenticados adicionais, e
   usamos `f"llm:{user_id}"` como contexto. Isso significa que um blob
   cifrado para um usuário NÃO descriptografa no contexto de outro —
   mesmo que alguém consiga mover a linha entre contas no banco.

2. **Salt por registro.** A chave de cifra é derivada da `MASTER_KEY` via
   HKDF com salt aleatório por segredo, guardado junto do ciphertext.
   Sem isso, todos os segredos compartilhariam a mesma chave derivada.

Perder a `MASTER_KEY` significa perder todos os segredos. Não há
recuperação, e isso é dito ao usuário no onboarding.
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.config import get_settings

_log = logging.getLogger("ai-worker.crypto")

_SALT_LEN = 16
_NONCE_LEN = 12
_KEY_LEN = 32  # AES-256
_VERSION = b"\x01"  # permite rotacionar o esquema sem ambiguidade


class DecryptionError(Exception):
    """Falha ao decifrar: chave errada, contexto errado ou dado corrompido."""


@dataclass(frozen=True)
class SecretBox:
    """Cifra e decifra segredos com uma chave mestra."""

    master_key: str

    def _derive(self, salt: bytes, context: str) -> bytes:
        hkdf = HKDF(
            algorithm=hashes.SHA256(),
            length=_KEY_LEN,
            salt=salt,
            info=context.encode("utf-8"),
        )
        return hkdf.derive(self.master_key.encode("utf-8"))

    def encrypt(self, plaintext: str, context: str) -> bytes:
        return self.encrypt_bytes(plaintext.encode("utf-8"), context)

    def decrypt(self, data: bytes, context: str) -> str:
        return self.decrypt_bytes(data, context).decode("utf-8")

    def encrypt_bytes(self, plaintext: bytes, context: str) -> bytes:
        """Formato: versão(1) ‖ salt(16) ‖ nonce(12) ‖ ciphertext+tag."""
        salt = os.urandom(_SALT_LEN)
        nonce = os.urandom(_NONCE_LEN)
        key = self._derive(salt, context)
        blob = AESGCM(key).encrypt(
            nonce,
            plaintext,
            context.encode("utf-8"),  # AAD: amarra o ciphertext ao contexto
        )
        return _VERSION + salt + nonce + blob

    def decrypt_bytes(self, data: bytes, context: str) -> bytes:
        if len(data) < 1 + _SALT_LEN + _NONCE_LEN:
            raise DecryptionError("blob truncado")
        if data[:1] != _VERSION:
            raise DecryptionError(f"versão de cifra não suportada: {data[:1]!r}")

        offset = 1
        salt = data[offset : offset + _SALT_LEN]
        offset += _SALT_LEN
        nonce = data[offset : offset + _NONCE_LEN]
        offset += _NONCE_LEN
        blob = data[offset:]

        key = self._derive(salt, context)
        try:
            plain = AESGCM(key).decrypt(nonce, blob, context.encode("utf-8"))
        except Exception as exc:
            # Mensagem deliberadamente vaga: distinguir "chave errada" de
            # "contexto errado" daria informação a quem estiver sondando.
            raise DecryptionError("não foi possível decifrar o segredo") from exc
        return plain


def llm_context(user_id: object) -> str:
    """Contexto de cifra para credencial de LLM."""
    return f"llm:{user_id}"


def oauth_context(user_id: object, provider: str) -> str:
    """Contexto de cifra para token OAuth de calendário ou tarefas."""
    return f"oauth:{provider}:{user_id}"


# ---------------------------------------------------------------
# Conteúdo de conversa em repouso
# ---------------------------------------------------------------
# Mensagens, saídas de turno e anexos ficam cifrados no banco, com o
# mesmo contexto por conta (`conv:<user_id>`). Um contexto só, e não um
# por tabela, porque o dreno (`turn_sync`) copia `ai.turn_outputs` para
# `core.messages` em SQL puro: com o mesmo contexto o blob atravessa sem
# ser decifrado no caminho.
#
# Ler e não conseguir decifrar (MASTER_KEY trocada, linha corrompida)
# NÃO derruba a tela: o texto vira `ILEGIVEL` e o resto da conversa
# aparece. Uma mensagem ruim não pode esconder as outras 200.

ILEGIVEL = "[conteúdo ilegível: cifrado com outra MASTER_KEY]"


def conversa_context(user_id: object) -> str:
    return f"conv:{user_id}"


@lru_cache(maxsize=4)
def _box(master_key: str) -> SecretBox:
    return SecretBox(master_key)


def _cofre() -> SecretBox:
    return _box(get_settings().master_key)


def cifrar_texto(user_id: object, texto: str | None) -> bytes | None:
    if texto is None:
        return None
    return _cofre().encrypt(texto, conversa_context(user_id))


def decifrar_texto(user_id: object, blob: bytes | None) -> str | None:
    if blob is None:
        return None
    try:
        return _cofre().decrypt(bytes(blob), conversa_context(user_id))
    except DecryptionError:
        _log.warning("conteudo de conversa ilegivel user=%s", user_id)
        return ILEGIVEL


def cifrar_json(user_id: object, valor: Any) -> bytes | None:
    if valor is None:
        return None
    return cifrar_texto(user_id, json.dumps(valor, ensure_ascii=False))


def decifrar_json(user_id: object, blob: bytes | None) -> Any:
    """JSON ilegível vira `None`: melhor sem as fontes que sem a mensagem."""
    texto = decifrar_texto(user_id, blob)
    if texto is None or texto == ILEGIVEL:
        return None
    return json.loads(texto)


def cifrar_bytes(user_id: object, dados: bytes | None) -> bytes | None:
    if dados is None:
        return None
    return _cofre().encrypt_bytes(bytes(dados), conversa_context(user_id))


def decifrar_bytes(user_id: object, blob: bytes | None) -> bytes | None:
    """Anexo ilegível vira `None`, que quem chama trata como ausente."""
    if blob is None:
        return None
    try:
        return _cofre().decrypt_bytes(bytes(blob), conversa_context(user_id))
    except DecryptionError:
        _log.warning("anexo ilegivel user=%s", user_id)
        return None
