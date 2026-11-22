"""Cifra e decifra o arquivo de backup do banco.

Roda dentro da imagem do core-api, que já tem `cryptography`, chamado
pelo `.\\age.ps1 backup` e `.\\age.ps1 restore`:

    python cifra_backup.py cifrar   <entrada> <saida>
    python cifra_backup.py decifrar <entrada> <saida>

A senha vem de `BACKUP_PASSPHRASE` no ambiente, nunca da linha de
comando (que aparece em `ps` e no histórico do shell).

Formato: `AGEBKP1\\n` ‖ salt(16) ‖ nonce(12) ‖ AES-256-GCM(dump).
A chave sai de scrypt(senha, salt). GCM autentica: um byte trocado no
arquivo faz o `decifrar` falhar inteiro, em vez de entregar ao
`pg_restore` um dump corrompido em silêncio.

Por que uma senha própria, e não a `MASTER_KEY`: são perdas diferentes.
Quem guarda o backup num serviço de nuvem não deveria, com isso,
guardar junto a chave das credenciais de LLM. E o backup sozinho, mesmo
decifrado, não abre as conversas: elas estão cifradas com a
`MASTER_KEY`, que precisa ser guardada à parte.
"""

from __future__ import annotations

import os
import sys

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

MAGIC = b"AGEBKP1\n"
_SALT = 16
_NONCE = 12


def _chave(senha: str, salt: bytes) -> bytes:
    return Scrypt(salt=salt, length=32, n=2**15, r=8, p=1).derive(senha.encode())


def cifrar(dado: bytes, senha: str) -> bytes:
    salt, nonce = os.urandom(_SALT), os.urandom(_NONCE)
    return MAGIC + salt + nonce + AESGCM(_chave(senha, salt)).encrypt(nonce, dado, MAGIC)


def decifrar(blob: bytes, senha: str) -> bytes:
    if not blob.startswith(MAGIC):
        raise SystemExit("arquivo nao e um backup cifrado do Age")
    corpo = blob[len(MAGIC) :]
    salt, nonce, ct = corpo[:_SALT], corpo[_SALT : _SALT + _NONCE], corpo[_SALT + _NONCE :]
    try:
        return AESGCM(_chave(senha, salt)).decrypt(nonce, ct, MAGIC)
    except Exception:
        raise SystemExit("nao decifrou: senha errada ou arquivo alterado") from None


def main() -> None:
    if len(sys.argv) != 4 or sys.argv[1] not in ("cifrar", "decifrar"):
        raise SystemExit(__doc__)
    senha = os.environ.get("BACKUP_PASSPHRASE", "")
    if len(senha) < 16:
        raise SystemExit("BACKUP_PASSPHRASE ausente ou curta (minimo 16)")
    acao, entrada, saida = sys.argv[1:]
    with open(entrada, "rb") as f:
        dado = f.read()
    resultado = cifrar(dado, senha) if acao == "cifrar" else decifrar(dado, senha)
    # Grava num temporário e troca no fim: um erro no meio não deixa um
    # arquivo de saída pela metade com cara de completo.
    tmp = saida + ".parcial"
    with open(tmp, "wb") as f:
        f.write(resultado)
    os.replace(tmp, saida)


if __name__ == "__main__":
    main()
