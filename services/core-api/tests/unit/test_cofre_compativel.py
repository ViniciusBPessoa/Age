"""O cofre do core-api e o do ai-worker leem o mesmo formato.

As duas cópias de `SecretBox` são duplicadas de propósito (ver o
cabeçalho de `ai-worker/app/crypto.py`). O risco de duplicar é uma
mudar e a outra não: o worker gravaria uma resposta que o core-api não
lê, e a conversa mostraria `[conteúdo ilegível]` sem erro nenhum.

Este arquivo existe IGUAL nos dois serviços, com os mesmos blobs. Os
blobs foram gerados uma vez pelo core-api; se qualquer uma das cópias
mudar o formato, o teste do lado que mudou falha.
"""

from __future__ import annotations

from app.core.crypto import DecryptionError, SecretBox

CHAVE = "k" * 40
CONTEXTO = "conv:00000000-0000-0000-0000-000000000001"

BLOB_TEXTO = bytes.fromhex(
    "0170218b6e71aa485da290b2e47dac28e707a2120caec8dd948d8d5a293b55c6c607cb33"
    "cd1b906ad1a3636f442ecfcf3a22a7b1b67459bac8be6bf153c03bf9476ebbc24f"
)
BLOB_BYTES = bytes.fromhex(
    "0115145089ac194cf5f6f769a346a5709cef16359566c13f2c33b14d9aabda1296ae47cc"
    "7452d7812e4be3be7017e223ff3f1b46042cfb1a0e936c4e59"
)


def test_texto_do_vetor_fixo() -> None:
    assert SecretBox(CHAVE).decrypt(BLOB_TEXTO, CONTEXTO) == "Olá, Age — vetor fixo"


def test_bytes_do_vetor_fixo() -> None:
    assert SecretBox(CHAVE).decrypt_bytes(BLOB_BYTES, CONTEXTO) == bytes(range(16))


def test_contexto_de_outra_conta_nao_abre() -> None:
    outro = "conv:00000000-0000-0000-0000-000000000002"
    try:
        SecretBox(CHAVE).decrypt(BLOB_TEXTO, outro)
    except DecryptionError:
        return
    raise AssertionError("o blob de uma conta abriu no contexto de outra")
