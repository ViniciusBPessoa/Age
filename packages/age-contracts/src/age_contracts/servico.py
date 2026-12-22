"""O token que um serviço apresenta ao outro.

Os dois lados precisam concordar em cada campo, então a forma vive aqui.
Assinar e conferir a assinatura fica em cada serviço, que é quem tem a
biblioteca de JWT e as chaves.

O usuário vai DENTRO do token (`sub`). Antes ele vinha num cabeçalho ao
lado: um token qualquer de serviço, capturado num log, lia a conta de
qualquer pessoa trocando o cabeçalho.
"""

from __future__ import annotations

import hashlib
import hmac
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

CORE_API = "core-api"
AI_WORKER = "ai-worker"

VALIDADE_SEGUNDOS = 60
# Relógios de dois containers na mesma máquina; não precisa de mais.
TOLERANCIA_SEGUNDOS = 5
CLAIMS_OBRIGATORIAS = ("iss", "aud", "iat", "exp")


class TokenDeServicoInvalido(Exception):
    """O token está assinado, mas não serve para esta chamada."""


def chave_da_direcao(propria: str, raiz: str, *, emissor: str, destino: str) -> str:
    """A chave que assina `emissor` -> `destino`.

    `propria` é a variável de ambiente da direção. Vazia, a chave é
    derivada da raiz: cada direção continua com a sua, e o `.env` de quem
    já usa o Age não precisa mudar para o app subir.
    """
    if propria:
        return propria
    rotulo = f"age/servico/v1/{emissor}>{destino}".encode()
    return hmac.new(raiz.encode(), rotulo, hashlib.sha256).hexdigest()


def claims_de_servico(
    *, emissor: str, destino: str, user_id: UUID | None = None
) -> dict[str, Any]:
    agora = int(datetime.now(UTC).timestamp())
    claims: dict[str, Any] = {
        "iss": emissor,
        "aud": destino,
        "typ": "service",
        "iat": agora,
        "exp": agora + VALIDADE_SEGUNDOS,
    }
    if user_id is not None:
        claims["sub"] = str(user_id)
    return claims


def conferir_claims(claims: dict[str, Any]) -> UUID | None:
    """O que a biblioteca de JWT não confere. Devolve o usuário, se houver.

    Assinatura, `iss`, `aud` e `exp` já foram conferidos por quem chama.
    """
    if claims.get("typ") != "service":
        raise TokenDeServicoInvalido("tipo inesperado")
    # `exp` é escolhido por quem assina. Um token de um ano passaria só
    # por não ter vencido.
    if claims["exp"] - claims["iat"] > VALIDADE_SEGUNDOS:
        raise TokenDeServicoInvalido("validade longa demais")
    if "sub" not in claims:
        return None
    try:
        return UUID(claims["sub"])
    except ValueError as exc:
        raise TokenDeServicoInvalido("usuário malformado") from exc
