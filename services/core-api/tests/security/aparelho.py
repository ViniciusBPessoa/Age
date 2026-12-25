"""Um aparelho de mentira, com chaves de verdade."""

from __future__ import annotations

import os

from cryptography.hazmat.primitives.asymmetric import ec

from app.adapters.push import _ponto, b64


def aparelho_de_teste(nome: str = "x") -> dict[str, str]:
    chave = ec.generate_private_key(ec.SECP256R1())
    return {
        "endpoint": f"https://fcm.googleapis.com/fcm/send/{nome}-{os.urandom(6).hex()}",
        "p256dh": b64(_ponto(chave.public_key())),
        "auth": b64(os.urandom(16)),
    }
