"""Validação de anexo recebido: pelos BYTES, nunca pelo que o cliente diz.

Imagem e PDF. O tipo sai da assinatura binária, e o que acontece
depois difere: imagem vai ao modelo como imagem, PDF tem o texto
extraído em `pdf_recebido.py` e vai como texto.

Só o core-api valida: ele recebe o upload, e o worker lê do banco o que
já passou por aqui.

## Por que validar no upload

Porque o erro precisa chegar ao usuário ANTES de a mensagem ser enviada.
Checado só no turno, a pessoa anexaria o arquivo, escreveria a pergunta,
mandaria, esperaria — e receberia "não entendi o anexo" de um turno já
cobrado. No upload isso vira uma recusa imediata, com o arquivo ainda na
tela.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Literal

MediaType = Literal[
    "image/jpeg",
    "image/png",
    "image/gif",
    "image/webp",
    "application/pdf",
]

# 5 MB. Igual ao CHECK da migration 0013: a rota recusa com uma frase
# útil, a constraint garante que nenhum outro caminho escape.
TAMANHO_MAXIMO = 5 * 1024 * 1024
# Quantas imagens cabem numa mensagem. A API do provedor aceita 600;
# o limite aqui é de interface — 4 miniaturas cabem no composer sem
# virar lista com rolagem, e 600 anexos num turno é outro produto.
MAXIMO_POR_MENSAGEM = 4

_ASSINATURAS: tuple[tuple[bytes, MediaType], ...] = (
    (b"\xff\xd8\xff", "image/jpeg"),
    # O PDF entra por aqui, mas segue um caminho diferente: a imagem vai
    # para o modelo como imagem, o PDF vai como TEXTO EXTRAIDO
    # (`pdf_recebido.py`). O modelo nao aceita PDF.
    (b"%PDF-", "application/pdf"),
    (b"\x89PNG\r\n\x1a\x0a", "image/png"),
    (b"GIF87a", "image/gif"),
    (b"GIF89a", "image/gif"),
)


@dataclass(frozen=True)
class ImagemValida:
    """Um anexo aceito: imagem OU PDF.

    O nome ficou de quando so havia imagem. Renomear tocaria a rota, os
    testes e o historico de tres commits para ganhar uma palavra -- e o
    campo `media_type` ja diz o que e.
    """

    dados: bytes
    media_type: MediaType
    sha256: str
    tamanho: int

    @property
    def e_pdf(self) -> bool:
        return self.media_type == "application/pdf"


class ImagemRecusada(Exception):
    """Recusa com motivo legível, para a rota devolver ao usuário.

    A mensagem é escrita para quem anexou o arquivo, não para log: quem
    vê isto está olhando a tela com a imagem do lado.
    """

    def __init__(self, motivo: str) -> None:
        self.motivo = motivo
        super().__init__(motivo)


def detectar_media_type(dados: bytes) -> MediaType | None:
    """O tipo real dos bytes, ou `None` se não for imagem reconhecida."""
    if len(dados) < 4:
        return None
    for assinatura, tipo in _ASSINATURAS:
        if dados.startswith(assinatura):
            return tipo
    # WebP precisa de "RIFF" E dos bytes 8-12: WAV e AVI também são
    # contêineres RIFF, e aceitar o prefixo sozinho mandaria áudio para
    # um endpoint de imagem.
    if dados[:4] == b"RIFF" and dados[8:12] == b"WEBP":
        return "image/webp"
    return None


def validar(dados: bytes) -> ImagemValida:
    """Valida e descreve, ou levanta `ImagemRecusada`.

    A ordem importa: tamanho antes de formato. Um arquivo de 40 MB que
    não é imagem deve ouvir sobre o tamanho, porque é o que a pessoa
    pode resolver — e porque ler a assinatura de um arquivo enorme para
    então reclamar do tamanho é trabalho jogado fora.
    """
    if not dados:
        raise ImagemRecusada("O arquivo está vazio.")
    if len(dados) > TAMANHO_MAXIMO:
        mb = len(dados) / 1024 / 1024
        raise ImagemRecusada(
            f"A imagem tem {mb:.1f} MB e o limite é 5 MB. "
            "Tente reduzir a resolução antes de enviar."
        )
    tipo = detectar_media_type(dados)
    if tipo is None:
        raise ImagemRecusada(
            "Não reconheci este arquivo. Aceito imagem (JPEG, PNG, GIF, "
            "WebP) e PDF."
        )
    return ImagemValida(
        dados=dados,
        media_type=tipo,
        sha256=hashlib.sha256(dados).hexdigest(),
        tamanho=len(dados),
    )
