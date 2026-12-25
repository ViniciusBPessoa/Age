"""Notificação do navegador (Web Push): cifra, assina e entrega.

RFC 8291 (conteúdo) e RFC 8292 (quem envia). O conteúdo sai daqui cifrado
para o aparelho: o Google, a Mozilla ou a Apple entregam sem conseguir ler
o título do compromisso.

Feito com o `cryptography`, que o cofre já usa: são trinta linhas de
padrão publicado, conferidas contra o exemplo do próprio RFC.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import time
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from functools import lru_cache
from urllib.parse import urlsplit

import httpx
import jwt
from age_contracts.logs import descreve
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.core.config import get_settings
from app.domain.lembretes import endereco_aceito

log = logging.getLogger("core-api.push")

_ORDEM_P256 = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551
_TEMPO = httpx.Timeout(10.0)


class Entrega(StrEnum):
    OK = "ok"
    # O aparelho não existe mais, ou foi inscrito com outra chave nossa.
    ACABOU = "acabou"
    FALHOU = "falhou"


@dataclass(frozen=True)
class Aparelho:
    endpoint: str
    p256dh: str
    auth: str
    # A chave pública com que ele se inscreveu.
    chave: str


def b64(dado: bytes) -> str:
    return base64.urlsafe_b64encode(dado).rstrip(b"=").decode()


def de_b64(texto: str) -> bytes:
    return base64.urlsafe_b64decode(texto + "=" * (-len(texto) % 4))


def _ponto(chave: ec.EllipticCurvePublicKey) -> bytes:
    return chave.public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )


def _hkdf(tamanho: int, sal: bytes, info: bytes, segredo: bytes) -> bytes:
    return HKDF(hashes.SHA256(), tamanho, sal, info).derive(segredo)


@lru_cache(maxsize=4)
def _assinante(master_key: str) -> ec.EllipticCurvePrivateKey:
    """A chave que identifica este Age para o serviço de entrega.

    Derivada da `MASTER_KEY`, para ligar o recurso não pedir mais um
    segredo no `.env`. Trocada a mestra, a tela inscreve o aparelho de novo.
    """
    bruto = _hkdf(48, b"", b"age/web-push/v1", master_key.encode())
    numero = int.from_bytes(bruto, "big") % (_ORDEM_P256 - 1) + 1
    return ec.derive_private_key(numero, ec.SECP256R1())


def chave_publica() -> str:
    return b64(_ponto(_assinante(get_settings().master_key).public_key()))


def _chave_de(aparelho: Aparelho) -> ec.EllipticCurvePrivateKey | None:
    s = get_settings()
    for mestra in filter(None, (s.master_key, s.master_key_previous)):
        privada = _assinante(mestra)
        if b64(_ponto(privada.public_key())) == aparelho.chave:
            return privada
    return None


def cifrar(
    texto: bytes,
    p256dh: bytes,
    auth: bytes,
    *,
    sal: bytes | None = None,
    efemera: ec.EllipticCurvePrivateKey | None = None,
) -> bytes:
    """`aes128gcm` do RFC 8291. `sal` e `efemera` só para conferir o RFC."""
    sal = sal or os.urandom(16)
    efemera = efemera or ec.generate_private_key(ec.SECP256R1())
    nosso = _ponto(efemera.public_key())
    deles = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), p256dh)
    segredo = efemera.exchange(ec.ECDH(), deles)
    material = _hkdf(32, auth, b"WebPush: info\x00" + p256dh + nosso, segredo)
    chave = _hkdf(16, sal, b"Content-Encoding: aes128gcm\x00", material)
    nonce = _hkdf(12, sal, b"Content-Encoding: nonce\x00", material)
    cabecalho = sal + (4096).to_bytes(4, "big") + bytes([len(nosso)]) + nosso
    return cabecalho + AESGCM(chave).encrypt(nonce, texto + b"\x02", None)


def aparelho_valido(aparelho: Aparelho) -> bool:
    """Endereço de um serviço conhecido, e chaves que dão para usar."""
    try:
        cifrar(b"x", de_b64(aparelho.p256dh), de_b64(aparelho.auth))
        tamanho_certo = len(de_b64(aparelho.auth)) == 16
    except ValueError:
        return False
    return tamanho_certo and endereco_aceito(aparelho.endpoint)


async def enviar(
    aparelho: Aparelho,
    mensagem: Mapping[str, str],
    *,
    validade: int,
    transporte: httpx.AsyncBaseTransport | None = None,
) -> Entrega:
    """`validade` em segundos: lembrete atrasado não serve."""
    # De novo aqui, e não só ao gravar: é este código que faz o pedido.
    if not endereco_aceito(aparelho.endpoint):
        return Entrega.ACABOU
    privada = _chave_de(aparelho)
    if privada is None:
        return Entrega.ACABOU

    destino = urlsplit(aparelho.endpoint)
    assinatura = jwt.encode(
        {
            "aud": f"{destino.scheme}://{destino.netloc}",
            "exp": int(time.time()) + 3600,
            "sub": get_settings().push_contact,
        },
        privada,
        algorithm="ES256",
    )
    corpo = cifrar(
        json.dumps(dict(mensagem), ensure_ascii=False).encode(),
        de_b64(aparelho.p256dh),
        de_b64(aparelho.auth),
    )
    try:
        async with httpx.AsyncClient(
            timeout=_TEMPO, follow_redirects=False, transport=transporte
        ) as cliente:
            resposta = await cliente.post(
                aparelho.endpoint,
                content=corpo,
                headers={
                    "Authorization": f"vapid t={assinatura}, k={aparelho.chave}",
                    "Content-Encoding": "aes128gcm",
                    "Content-Type": "application/octet-stream",
                    "TTL": str(max(60, validade)),
                    "Urgency": "high",
                },
            )
    except httpx.HTTPError as exc:
        log.warning("entrega falhou: %s", descreve(exc))
        return Entrega.FALHOU

    if resposta.is_success:
        return Entrega.OK
    # O endereço do aparelho não vai para o log: quem o tem sabe onde avisar.
    log.warning("%s recusou a entrega (%s)", destino.hostname, resposta.status_code)
    return Entrega.ACABOU if resposta.status_code in (404, 410) else Entrega.FALHOU
