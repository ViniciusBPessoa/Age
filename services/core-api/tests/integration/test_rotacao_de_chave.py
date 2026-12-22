"""A troca da MASTER_KEY converte tudo, retoma e não estraga nada."""

from __future__ import annotations

import os
import uuid
from contextlib import asynccontextmanager

import pytest
from age_cofre import SecretBox, conversa_context, llm_context, oauth_context
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import get_settings
from app.jobs import rotaciona_chave as job
from tests.security.test_seguranca_api import (  # noqa: F401
    _cliente,
    _conta,
    _recursos_limpos,
)

pytestmark = pytest.mark.skipif(
    not os.getenv("MIGRATION_DATABASE_URL"), reason="precisa do dono das tabelas"
)


@pytest.fixture
async def dono():
    engine = create_async_engine(os.environ["MIGRATION_DATABASE_URL"])
    yield engine
    await engine.dispose()


async def _sql(engine, uid, comando: str, **kw):
    async with engine.begin() as conn:
        await job._como(conn, str(uid))
        r = await conn.execute(text(comando), {"u": uid, **kw})
        return r.all() if r.returns_rows else None


async def _semeia(engine) -> uuid.UUID:
    """Uma conta com um segredo em cada coluna cifrada."""
    velha = SecretBox(get_settings().master_key)
    async with _cliente() as c:
        auth = await _conta(c)
        uid = uuid.UUID((await c.get("/api/v1/auth/me", headers=auth)).json()["id"])
        conv = (await c.post("/api/v1/conversations", json={}, headers=auth)).json()
    ctx = conversa_context(uid)
    cid = uuid.UUID(conv["id"])
    for i in range(5):
        await _sql(
            engine,
            uid,
            "INSERT INTO core.messages (id, user_id, conversation_id, role, "
            "content_enc, tool_calls_enc) VALUES (:id, :u, :c, 'user', :t, :j)",
            id=uuid.uuid4(),
            c=cid,
            t=velha.encrypt(f"mensagem {i}", ctx),
            j=velha.encrypt("{}", ctx) if i == 0 else None,
        )
    await _sql(
        engine,
        uid,
        "INSERT INTO core.message_attachments (id, user_id, filename, media_type, "
        "size_bytes, sha256, data_enc, extracted_text_enc, page_count) VALUES "
        "(:id, :u, 'a.pdf', 'application/pdf', 3, :sha, :d, :e, 1)",
        id=uuid.uuid4(),
        sha="0" * 64,
        d=velha.encrypt_bytes(b"pdf", ctx),
        e=velha.encrypt("texto do pdf", ctx),
    )
    await _sql(
        engine,
        uid,
        "INSERT INTO core.llm_credentials (id, user_id, provider_key, "
        "encrypted_api_key, key_last4) VALUES (:id, :u, 'mock', :k, '0001')",
        id=uuid.uuid4(),
        k=velha.encrypt("sk-0001", llm_context(uid)),
    )
    for tabela in ("calendar_connections", "task_connections"):
        await _sql(
            engine,
            uid,
            f"INSERT INTO core.{tabela} (user_id, provider_key, "  # noqa: S608
            "encrypted_credentials) VALUES (:u, 'google', :k)",
            k=velha.encrypt("token", oauth_context(uid, "google")),
        )
    return uid


def _caixas():
    velha = get_settings().master_key
    nova = "nova-" + uuid.uuid4().hex + uuid.uuid4().hex
    return SecretBox(nova, velha), SecretBox(nova)


async def test_a_lista_cobre_toda_coluna_cifrada_do_banco(dono) -> None:
    async with dono.connect() as conn:
        no_banco = {
            f"{s}.{t}.{c}"
            for s, t, c in await conn.execute(
                text(
                    "SELECT n.nspname, c.relname, a.attname FROM pg_attribute a "
                    "JOIN pg_class c ON c.oid = a.attrelid "
                    "JOIN pg_namespace n ON n.oid = c.relnamespace "
                    "WHERE a.atttypid = 'bytea'::regtype AND c.relkind = 'r' "
                    "AND NOT a.attisdropped AND n.nspname IN ('core', 'ai')"
                )
            )
        }
    assert no_banco == {str(c) for c in job.COLUNAS}


async def test_converte_tudo_e_a_chave_antiga_pode_sair(dono) -> None:
    uid = await _semeia(dono)
    troca, so_nova = _caixas()

    ensaio = await job.rotaciona(dono, [uid], troca, so_conferir=True)
    assert ensaio["core.messages.content_enc"].pendentes == 5
    assert ensaio["core.messages.content_enc"].convertidas == 0

    r = await job.rotaciona(dono, [uid], troca)
    for nome, c in r.items():
        assert (c.convertidas, c.restam, c.ilegiveis) == (c.total, 0, []), nome
    assert sum(c.total for c in r.values()) == 11
    assert job._imprime(r, False) == 0

    ctx = conversa_context(uid)
    textos = await _sql(
        dono, uid, "SELECT content_enc FROM core.messages WHERE user_id = :u"
    )
    assert sorted(so_nova.decrypt(bytes(t[0]), ctx) for t in textos) == [
        f"mensagem {i}" for i in range(5)
    ]
    chave = await _sql(
        dono, uid, "SELECT encrypted_api_key FROM core.llm_credentials"
    )
    assert so_nova.decrypt(bytes(chave[0][0]), llm_context(uid)) == "sk-0001"

    de_novo = await job.rotaciona(dono, [uid], troca)
    assert sum(c.convertidas for c in de_novo.values()) == 0


async def test_interrompida_no_meio_continua_de_onde_parou(dono, monkeypatch) -> None:
    uid = await _semeia(dono)
    troca, so_nova = _caixas()
    monkeypatch.setattr(
        job,
        "COLUNAS",
        [
            job.Coluna(c.tabela, c.nome, c.contexto, c.provedor, lote=2)
            for c in job.COLUNAS
        ],
    )

    original, chamadas = SecretBox.recifrar, []

    def cai_na_setima(self, data, context):
        chamadas.append(1)
        if len(chamadas) == 7:
            raise KeyboardInterrupt
        return original(self, data, context)

    monkeypatch.setattr(SecretBox, "recifrar", cai_na_setima)
    with pytest.raises(KeyboardInterrupt):
        await job.rotaciona(dono, [uid], troca)
    monkeypatch.setattr(SecretBox, "recifrar", original)

    meio = await job.rotaciona(dono, [uid], troca, so_conferir=True)
    faltam = sum(c.pendentes for c in meio.values())
    assert 0 < faltam < 11

    fim = await job.rotaciona(dono, [uid], troca)
    assert sum(c.convertidas for c in fim.values()) == faltam
    assert sum(c.restam for c in fim.values()) == 0


async def test_segredo_que_ja_nao_abria_fica_e_e_contado(dono) -> None:
    uid = await _semeia(dono)
    troca, _ = _caixas()
    perdido = SecretBox("x" * 40).encrypt("?", conversa_context(uid))
    await _sql(
        dono,
        uid,
        "UPDATE core.messages SET content_enc = :p WHERE id = "
        "(SELECT id FROM core.messages WHERE user_id = :u LIMIT 1)",
        p=perdido,
    )
    r = await job.rotaciona(dono, [uid], troca)
    c = r["core.messages.content_enc"]
    assert (c.total, c.convertidas, c.restam, len(c.ilegiveis)) == (5, 4, 1, 1)
    assert job._imprime(r, False) == 0
    linhas = await _sql(
        dono, uid, "SELECT content_enc FROM core.messages WHERE user_id = :u"
    )
    assert perdido in {bytes(x[0]) for x in linhas}


async def test_linha_alterada_durante_a_troca_nao_e_sobrescrita(
    dono, monkeypatch
) -> None:
    """O app continua no ar: o que ele gravou por último é o que vale."""
    uid = await _semeia(dono)
    troca, _ = _caixas()
    alvo = job.Coluna("core.messages", "content_enc", job._conversa, lote=1)
    monkeypatch.setattr(job, "COLUNAS", [alvo])

    class Conexao:
        """Troca a linha entre a leitura e a gravação do job."""

        def __init__(self, conn) -> None:
            self._conn = conn

        async def execute(self, comando, params=None):
            if str(comando).startswith("UPDATE") and not Conexao.feito:
                Conexao.feito = True
                await self._conn.execute(
                    text("UPDATE core.messages SET content_enc = :n WHERE id = :id"),
                    {
                        "n": troca.encrypt("editada", conversa_context(uid)),
                        "id": params["id"],
                    },
                )
            return await self._conn.execute(comando, params)

    Conexao.feito = False

    class Motor:
        @asynccontextmanager
        async def begin(self):
            async with dono.begin() as conn:
                yield Conexao(conn)

    r = (await job.rotaciona(Motor(), [uid], troca))[str(alvo)]
    assert (r.mudaram, r.convertidas, r.restam) == (1, 4, 0)
    linhas = await _sql(
        dono, uid, "SELECT content_enc FROM core.messages WHERE user_id = :u"
    )
    ctx = conversa_context(uid)
    assert "editada" in {troca.decrypt(bytes(x[0]), ctx) for x in linhas}
