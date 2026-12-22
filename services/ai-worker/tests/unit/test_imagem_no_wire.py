"""A imagem atravessando o contrato: codificação e cache.

Reconhecer o formato é do core-api, que recebe o upload
(`tests/integration/test_anexo_de_imagem.py`).

Cada teste traz a sabotagem que precisa derrubá-lo.
"""

from __future__ import annotations

import base64
import struct
import zlib

from app.adapters.llm.openai_compatible import OpenAICompatibleProvider
from app.ports.llm import ImagePart, Message, TextPart


def png_bytes(lado: int = 4) -> bytes:
    """Um PNG real, montado à mão — sem depender de PIL no teste."""
    linhas = b"".join(b"\x00" + b"\xff\x00\x00" * lado for _ in range(lado))

    def chunk(tipo: bytes, dados: bytes) -> bytes:
        c = tipo + dados
        return struct.pack(">I", len(dados)) + c + struct.pack(">I", zlib.crc32(c))

    ihdr = struct.pack(">IIBBBBB", lado, lado, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(linhas))
        + chunk(b"IEND", b"")
    )


class TestCodificacao:
    def test_texto_puro_continua_string_no_wire(self) -> None:
        """Sabotagem: sempre devolver lista, mesmo para `str`.

        Passaria em qualquer teste de "a imagem chega", e invalidaria o
        cache de prompt de TODO request do projeto — o cache hit é 50x
        mais barato, então isto é dinheiro, não estilo.
        """
        out = OpenAICompatibleProvider._encode_messages(
            OpenAICompatibleProvider, [Message(role="user", content="oi")]
        )
        assert out[0]["content"] == "oi"
        assert isinstance(out[0]["content"], str)

    def test_imagem_vira_data_url_com_o_tipo_certo(self) -> None:
        """Sabotagem: fixar `image/png` no prefixo da data URL.

        O provedor detecta pelo conteúdo, então um prefixo errado
        funcionaria às vezes — e falharia só com JPEG, que é justamente
        o que sai de uma câmera.
        """
        dados = b"\xff\xd8\xff\xe0conteudo-falso-de-jpeg"
        msg = Message(
            role="user",
            content=(
                TextPart(text="o que é isto?"),
                ImagePart(data=dados, media_type="image/jpeg"),
            ),
        )
        out = OpenAICompatibleProvider._encode_messages(OpenAICompatibleProvider, [msg])
        partes = out[0]["content"]
        assert isinstance(partes, list)
        assert partes[0] == {"type": "text", "text": "o que é isto?"}
        url = partes[1]["image_url"]["url"]
        assert url.startswith("data:image/jpeg;base64,")
        # E os bytes voltam inteiros: um base64 de `str(dados)` ou com
        # padding comido passaria no `startswith` acima.
        assert base64.b64decode(url.split(",", 1)[1]) == dados

    def test_ordem_das_partes_e_preservada(self) -> None:
        """Sabotagem: montar as partes com as imagens antes do texto.

        "Compare estas duas" só faz sentido com a ordem que a pessoa
        escreveu; embaralhar muda a pergunta sem erro nenhum.
        """
        msg = Message(
            role="user",
            content=(
                TextPart(text="primeiro"),
                ImagePart(data=png_bytes(), media_type="image/png"),
                TextPart(text="ultimo"),
            ),
        )
        out = OpenAICompatibleProvider._encode_messages(OpenAICompatibleProvider, [msg])
        tipos = [p["type"] for p in out[0]["content"]]
        assert tipos == ["text", "image_url", "text"]
        assert out[0]["content"][2]["text"] == "ultimo"
