"""Conteúdo de conversa cifrado em repouso (migration 0016).

Contra o Postgres de verdade, pela API. O que se prova é o que importa
para quem tiver uma cópia do banco (um dump, um volume, um backup sem a
MASTER_KEY):

- o texto da mensagem NÃO está nos bytes gravados, e o anexo também não;
- a API continua devolvendo o texto e a imagem como eram;
- a busca por conteúdo continua achando a conversa;
- um blob de uma conta não abre no contexto de outra;
- com a MASTER_KEY errada a leitura vira aviso, não erro 500.
"""

from __future__ import annotations

import os
import struct
import uuid
import zlib
from collections.abc import AsyncIterator

import pytest
from sqlalchemy import text

pytestmark = pytest.mark.skipif(
    not os.getenv("MIGRATION_DATABASE_URL"),
    reason="precisa do Postgres e do Redis (make up)",
)

SENHA = "SenhaForte#2026"


@pytest.fixture(autouse=True)
async def _recursos_limpos() -> AsyncIterator[None]:
    from app.core.db import dispose_engine
    from app.core.redis import close_redis

    await dispose_engine()
    await close_redis()
    yield
    await dispose_engine()
    await close_redis()


def _cliente():
    from httpx import ASGITransport, AsyncClient

    from app.main import app

    app.dependency_overrides.clear()
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://t")


def _png() -> bytes:
    linhas = b"".join(b"\x00" + b"\x10\x20\x30" * 4 for _ in range(4))

    def chunk(tipo: bytes, dados: bytes) -> bytes:
        c = tipo + dados
        return struct.pack(">I", len(dados)) + c + struct.pack(">I", zlib.crc32(c))

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 4, 4, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(linhas))
        + chunk(b"IEND", b"")
    )


async def _conta(c) -> tuple[dict[str, str], uuid.UUID]:
    n = uuid.uuid4().int
    r = await c.post(
        "/api/v1/auth/register",
        json={
            "email": f"cifra-{uuid.uuid4().hex[:12]}@age.dev.br",
            "password": SENHA,
        },
        headers={"X-Forwarded-For": f"10.{n % 250}.{(n >> 8) % 250}.7"},
    )
    assert r.status_code == 201, r.text
    auth = {"Authorization": f"Bearer {r.json()['access_token']}"}
    me = await c.get("/api/v1/auth/me", headers=auth)
    return auth, uuid.UUID(me.json()["id"])


async def _bruto(user_id: uuid.UUID, sql: str, params: dict) -> list:
    """O que está gravado, sem passar pela API."""
    from app.core.db import user_session

    async with user_session(user_id) as db:
        return list((await db.execute(text(sql), params)).all())


async def _conversa_com(c, auth, frase: str) -> str:
    conv = (await c.post("/api/v1/conversations", json={}, headers=auth)).json()
    r = await c.post(
        f"/api/v1/conversations/{conv['id']}/messages",
        json={"content": frase, "client_turn_id": str(uuid.uuid4())},
        headers=auth,
    )
    assert r.status_code == 202, r.text
    return conv["id"]


async def test_mensagem_cifrada_no_banco_e_legivel_na_api() -> None:
    async with _cliente() as c:
        auth, uid = await _conta(c)
        frase = f"minha senha do banco e {uuid.uuid4().hex}"
        cid = await _conversa_com(c, auth, frase)

        (blob,) = (
            await _bruto(
                uid,
                "SELECT content_enc FROM core.messages "
                "WHERE conversation_id = :c AND role = 'user'",
                {"c": cid},
            )
        )[0]
        assert blob[:1] == b"\x01", "sem o byte de versão: não passou pelo cofre"
        assert frase.encode() not in blob
        assert b"senha do banco" not in blob

        msgs = (
            await c.get(f"/api/v1/conversations/{cid}/messages", headers=auth)
        ).json()
        assert [m["content"] for m in msgs["items"] if m["role"] == "user"] == [frase]


async def test_busca_acha_pelo_conteudo_cifrado() -> None:
    async with _cliente() as c:
        auth, _ = await _conta(c)
        marca = uuid.uuid4().hex[:10]
        alvo = await _conversa_com(c, auth, f"revisar Matrizes {marca} amanhã")
        await _conversa_com(c, auth, "outra conversa qualquer")

        r = await c.get(
            "/api/v1/conversations", params={"q": f"matrizes {marca}"}, headers=auth
        )
        assert [x["id"] for x in r.json()["items"]] == [alvo]


async def test_anexo_cifrado_no_banco_e_integro_no_download() -> None:
    async with _cliente() as c:
        auth, uid = await _conta(c)
        png = _png()
        r = await c.post(
            "/api/v1/attachments",
            files={"file": ("x.png", png, "image/png")},
            headers=auth,
        )
        assert r.status_code == 201, r.text
        aid = r.json()["id"]

        (blob,) = (
            await _bruto(
                uid,
                "SELECT data_enc FROM core.message_attachments WHERE id = :a",
                {"a": aid},
            )
        )[0]
        assert blob[:1] == b"\x01"
        assert png not in blob and b"IHDR" not in blob

        baixado = await c.get(f"/api/v1/attachments/{aid}/content", headers=auth)
        assert baixado.status_code == 200
        assert baixado.content == png


def test_blob_de_uma_conta_nao_abre_em_outra() -> None:
    from app.core.crypto import ILEGIVEL, cifrar_texto, decifrar_texto

    a, b = uuid.uuid4(), uuid.uuid4()
    blob = cifrar_texto(a, "só da conta A")
    assert decifrar_texto(a, blob) == "só da conta A"
    assert decifrar_texto(b, blob) == ILEGIVEL


def test_master_key_errada_vira_aviso_e_nao_erro(monkeypatch) -> None:
    from app.core import crypto

    uid = uuid.uuid4()
    blob = crypto.cifrar_texto(uid, "texto")
    anexo = crypto.cifrar_bytes(uid, b"bytes")

    outra = crypto.SecretBox("x" * 48)
    monkeypatch.setattr(crypto, "_cofre", lambda: outra)
    assert crypto.decifrar_texto(uid, blob) == crypto.ILEGIVEL
    assert crypto.decifrar_json(uid, blob) is None
    assert crypto.decifrar_bytes(uid, anexo) is None
