"""O cofre do Age: cifra credenciais e conversas em repouso.

Um código só para os dois serviços. O core-api cifra a chave de API e o
ai-worker a decifra; os dois cifram e leem conversa. Eram duas cópias,
mantidas iguais por um teste.

Aqui não entra configuração nem banco: a chave chega por parâmetro, e
quem sabe de onde ela vem é o `crypto.py` de cada serviço.

ARQUITETURA.md §4.3. Duas decisões que importam:

1. **AAD por contexto.** O GCM aceita dados autenticados adicionais, e
   usamos `f"llm:{user_id}"` como contexto. Isso significa que um blob
   cifrado para um usuário NÃO descriptografa no contexto de outro —
   mesmo que alguém consiga mover a linha entre contas no banco.

2. **Salt por registro.** A chave de cifra é derivada da `MASTER_KEY` via
   HKDF com salt aleatório por segredo, guardado junto do ciphertext.
   Sem isso, todos os segredos compartilhariam a mesma chave derivada.

Perder a `MASTER_KEY` significa perder todos os segredos. Não há
recuperação, e isso é dito ao usuário no onboarding. Trocá-la é outra
coisa: `SecretBox` lê com a atual e a anterior, e
`core-api/app/jobs/rotaciona_chave.py` regrava tudo na atual.
"""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

_SALT_LEN = 16
_NONCE_LEN = 12
_ID_LEN = 8
_KEY_LEN = 32  # AES-256

# O primeiro byte diz o formato.
#
#   v1: versão ‖ salt ‖ nonce ‖ ciphertext+tag
#   v2: versão ‖ id da chave ‖ salt ‖ nonce ‖ ciphertext+tag
_V1 = b"\x01"
_V2 = b"\x02"


class DecryptionError(Exception):
    """Falha ao decifrar: chave errada, contexto errado ou dado corrompido."""


def id_da_chave(master_key: str) -> bytes:
    """Oito bytes que identificam a chave sem revelar nada dela."""
    return HKDF(
        algorithm=hashes.SHA256(),
        length=_ID_LEN,
        salt=None,
        info=b"age/cofre/id-da-chave/v1",
    ).derive(master_key.encode("utf-8"))


@dataclass(frozen=True)
class SecretBox:
    """Cifra e decifra segredos com uma chave mestra.

    `anterior` é a `MASTER_KEY` que está saindo. Com ela definida, o que
    foi cifrado com a antiga continua legível e tudo que é gravado passa
    a levar o id da chave (v2). Sem ela, grava v1, o formato de sempre:
    quem nunca trocou de chave pode voltar para uma versão antiga do Age
    e ler tudo.
    """

    master_key: str
    anterior: str = ""

    def _derive(self, master_key: str, salt: bytes, context: str) -> bytes:
        hkdf = HKDF(
            algorithm=hashes.SHA256(),
            length=_KEY_LEN,
            salt=salt,
            info=context.encode("utf-8"),
        )
        return hkdf.derive(master_key.encode("utf-8"))

    def encrypt(self, plaintext: str, context: str) -> bytes:
        return self.encrypt_bytes(plaintext.encode("utf-8"), context)

    def decrypt(self, data: bytes, context: str) -> str:
        return self.decrypt_bytes(data, context).decode("utf-8")

    def encrypt_bytes(self, plaintext: bytes, context: str) -> bytes:
        cabecalho = self.prefixo_atual if self.anterior else _V1
        return self._cifra(cabecalho, plaintext, context)

    def _cifra(self, cabecalho: bytes, plaintext: bytes, context: str) -> bytes:
        salt = os.urandom(_SALT_LEN)
        nonce = os.urandom(_NONCE_LEN)
        key = self._derive(self.master_key, salt, context)
        # AAD: amarra o ciphertext ao contexto. O v2 inclui o cabeçalho,
        # para o id da chave não poder ser trocado sem ninguém notar.
        aad = context.encode("utf-8")
        if cabecalho != _V1:
            aad = cabecalho + aad
        return cabecalho + salt + nonce + AESGCM(key).encrypt(nonce, plaintext, aad)

    def decrypt_bytes(self, data: bytes, context: str) -> bytes:
        versao = data[:1]
        aad = context.encode("utf-8")
        if versao == _V1:
            # O v1 não diz com qual chave foi cifrado: tenta as duas.
            chaves = [k for k in (self.master_key, self.anterior) if k]
            offset = 1
        elif versao == _V2:
            offset = 1 + _ID_LEN
            quem = data[1:offset]
            chaves = [
                k
                for k in (self.master_key, self.anterior)
                if k and id_da_chave(k) == quem
            ]
            aad = data[:offset] + aad
        else:
            raise DecryptionError(f"versão de cifra não suportada: {versao!r}")

        if len(data) < offset + _SALT_LEN + _NONCE_LEN:
            raise DecryptionError("blob truncado")
        salt = data[offset : offset + _SALT_LEN]
        offset += _SALT_LEN
        nonce = data[offset : offset + _NONCE_LEN]
        blob = data[offset + _NONCE_LEN :]

        for chave in chaves:
            try:
                return AESGCM(self._derive(chave, salt, context)).decrypt(
                    nonce, blob, aad
                )
            except InvalidTag:
                continue
        # Mensagem deliberadamente vaga: distinguir "chave errada" de
        # "contexto errado" daria informação a quem estiver sondando.
        raise DecryptionError("não foi possível decifrar o segredo")

    @property
    def prefixo_atual(self) -> bytes:
        """O começo de todo blob que já está na chave atual.

        Só o v2 consegue afirmar isto; v1 sempre precisa ser refeito.
        """
        return _V2 + id_da_chave(self.master_key)

    def recifrar(self, data: bytes, context: str) -> bytes:
        """O mesmo conteúdo, na chave atual e com o id dela.

        Confere antes de devolver: quem chama vai jogar o original fora.
        """
        claro = self.decrypt_bytes(data, context)
        novo = self._cifra(self.prefixo_atual, claro, context)
        if self.decrypt_bytes(novo, context) != claro:
            raise DecryptionError("a recifra não confere com o original")
        return novo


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


class CofreDeConversas:
    """Cifra e lê o conteúdo de conversa de uma conta.

    `cofre` é uma função, e não um `SecretBox` pronto: a chave vem da
    configuração, que só existe depois de o serviço subir.
    """

    def __init__(self, cofre: Callable[[], SecretBox], log: logging.Logger) -> None:
        self._cofre = cofre
        self._log = log

    def cifrar_texto(self, user_id: object, texto: str | None) -> bytes | None:
        if texto is None:
            return None
        return self._cofre().encrypt(texto, conversa_context(user_id))

    def decifrar_texto(self, user_id: object, blob: bytes | None) -> str | None:
        if blob is None:
            return None
        try:
            return self._cofre().decrypt(bytes(blob), conversa_context(user_id))
        except DecryptionError:
            self._log.warning("conteudo de conversa ilegivel user=%s", user_id)
            return ILEGIVEL

    def cifrar_json(self, user_id: object, valor: Any) -> bytes | None:
        if valor is None:
            return None
        return self.cifrar_texto(user_id, json.dumps(valor, ensure_ascii=False))

    def decifrar_json(self, user_id: object, blob: bytes | None) -> Any:
        """JSON ilegível vira `None`: melhor sem as fontes que sem a mensagem."""
        texto = self.decifrar_texto(user_id, blob)
        if texto is None or texto == ILEGIVEL:
            return None
        return json.loads(texto)

    def cifrar_bytes(self, user_id: object, dados: bytes | None) -> bytes | None:
        if dados is None:
            return None
        return self._cofre().encrypt_bytes(bytes(dados), conversa_context(user_id))

    def decifrar_bytes(self, user_id: object, blob: bytes | None) -> bytes | None:
        """Anexo ilegível vira `None`, que quem chama trata como ausente."""
        if blob is None:
            return None
        try:
            return self._cofre().decrypt_bytes(bytes(blob), conversa_context(user_id))
        except DecryptionError:
            self._log.warning("anexo ilegivel user=%s", user_id)
            return None
