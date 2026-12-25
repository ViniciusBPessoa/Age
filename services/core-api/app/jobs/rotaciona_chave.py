"""Troca a MASTER_KEY sem perder nada: regrava todo segredo na chave atual.

    .\\age.ps1 rotate-key

Com `MASTER_KEY` nova e `MASTER_KEY_PREVIOUS` antiga no `.env`, os
serviços já leem os dois e gravam no novo. Este job converte o que ficou
para trás, para a antiga poder sair do `.env`.

Pode ser interrompido e rodado de novo quantas vezes for: cada lote é uma
transação, e o id da chave dentro do blob diz o que já foi feito. Pode
rodar com o app no ar: a gravação só acontece se a linha ainda for a que
foi lida.

Roda no `migrate-core`, com a credencial do dono das tabelas, porque
mexe nos dois schemas. O RLS vale também para ele, então o trabalho é
feito conta por conta (§4.2.1).
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from uuid import UUID

from age_cofre import (
    DecryptionError,
    SecretBox,
    conversa_context,
    llm_context,
    oauth_context,
)
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine

_NENHUMA_CONTA = ""


@dataclass(frozen=True)
class Coluna:
    tabela: str
    nome: str
    contexto: Callable[[UUID, str], str]
    # Só as conexões externas têm provedor no contexto da cifra.
    provedor: str = "''"
    lote: int = 100

    def __str__(self) -> str:
        return f"{self.tabela}.{self.nome}"


def _conversa(uid: UUID, _provedor: str) -> str:
    return conversa_context(uid)


# Toda coluna cifrada do banco. `tests/integration/test_rotacao_de_chave.py`
# compara esta lista com as colunas `bytea` que existem de verdade.
COLUNAS = (
    Coluna("core.llm_credentials", "encrypted_api_key", lambda u, _: llm_context(u)),
    Coluna(
        "core.calendar_connections",
        "encrypted_credentials",
        oauth_context,
        provedor="provider_key",
    ),
    Coluna(
        "core.task_connections",
        "encrypted_credentials",
        oauth_context,
        provedor="provider_key",
    ),
    Coluna("core.messages", "content_enc", _conversa),
    Coluna("core.messages", "tool_calls_enc", _conversa),
    # Até 5 MB por linha.
    Coluna("core.message_attachments", "data_enc", _conversa, lote=5),
    Coluna("core.message_attachments", "extracted_text_enc", _conversa, lote=20),
    Coluna("core.push_devices", "subscription_enc", _conversa),
    Coluna("ai.turn_outputs", "content_enc", _conversa),
    Coluna("ai.turn_outputs", "tool_calls_enc", _conversa),
)


@dataclass
class Contagem:
    total: int = 0
    pendentes: int = 0
    convertidas: int = 0
    mudaram: int = 0
    ilegiveis: list[str] = field(default_factory=list)
    restam: int = 0


async def _como(conn: AsyncConnection, user_id: str) -> None:
    await conn.execute(
        text("SELECT set_config('app.user_id', :u, true)"), {"u": user_id}
    )


async def _conta(
    engine: AsyncEngine, contas: list[UUID], coluna: Coluna, box: SecretBox
) -> tuple[int, int]:
    total = pendentes = 0
    async with engine.begin() as conn:
        for uid in contas:
            await _como(conn, str(uid))
            linha = (
                await conn.execute(
                    text(
                        f"SELECT count({coluna.nome}), count(*) FILTER (WHERE "  # noqa: S608
                        f"substring({coluna.nome} from 1 for :n) <> :p) "
                        f"FROM {coluna.tabela} WHERE user_id = :u"
                    ),
                    {"n": len(box.prefixo_atual), "p": box.prefixo_atual, "u": uid},
                )
            ).one()
            total += linha[0]
            pendentes += linha[1]
    return total, pendentes


async def _converte_conta(
    engine: AsyncEngine, uid: UUID, coluna: Coluna, box: SecretBox, c: Contagem
) -> None:
    ultimo = UUID(int=0)
    while True:
        async with engine.begin() as conn:
            await _como(conn, str(uid))
            linhas = (
                await conn.execute(
                    text(
                        f"SELECT id, {coluna.nome}, {coluna.provedor} "  # noqa: S608
                        f"FROM {coluna.tabela} WHERE user_id = :u AND id > :ultimo "
                        f"AND substring({coluna.nome} from 1 for :n) <> :p "
                        "ORDER BY id LIMIT :lote"
                    ),
                    {
                        "u": uid,
                        "ultimo": ultimo,
                        "n": len(box.prefixo_atual),
                        "p": box.prefixo_atual,
                        "lote": coluna.lote,
                    },
                )
            ).all()
            if not linhas:
                return
            for lid, velho, provedor in linhas:
                ultimo = lid
                try:
                    novo = box.recifrar(bytes(velho), coluna.contexto(uid, provedor))
                except DecryptionError:
                    # Fica como está. Já não abria antes da troca.
                    c.ilegiveis.append(f"{coluna} id={lid}")
                    continue
                feito = await conn.execute(
                    text(
                        f"UPDATE {coluna.tabela} SET {coluna.nome} = :novo "  # noqa: S608
                        f"WHERE id = :id AND {coluna.nome} = :velho"
                    ),
                    {"novo": novo, "id": lid, "velho": bytes(velho)},
                )
                if feito.rowcount == 1:
                    c.convertidas += 1
                else:
                    c.mudaram += 1


async def todas_as_contas(engine: AsyncEngine) -> list[UUID]:
    """Desativadas também: os dados delas continuam no banco."""
    async with engine.begin() as conn:
        await _como(conn, _NENHUMA_CONTA)
        return list((await conn.execute(text("SELECT id FROM core.users"))).scalars())


async def rotaciona(
    engine: AsyncEngine,
    contas: list[UUID],
    box: SecretBox,
    *,
    so_conferir: bool = False,
) -> dict[str, Contagem]:
    resultado: dict[str, Contagem] = {}
    for coluna in COLUNAS:
        c = Contagem()
        c.total, c.pendentes = await _conta(engine, contas, coluna, box)
        if c.pendentes and not so_conferir:
            for uid in contas:
                await _converte_conta(engine, uid, coluna, box, c)
        _, c.restam = await _conta(engine, contas, coluna, box)
        resultado[str(coluna)] = c
    return resultado


def _imprime(resultado: dict[str, Contagem], so_conferir: bool) -> int:
    print(f"{'coluna':46} {'total':>7} {'faltavam':>9} {'feitas':>7} {'restam':>7}")
    for nome, c in resultado.items():
        print(
            f"{nome:46} {c.total:>7} {c.pendentes:>9} {c.convertidas:>7} {c.restam:>7}"
        )
    ilegiveis = [i for c in resultado.values() for i in c.ilegiveis]
    restam = sum(c.restam for c in resultado.values()) - len(ilegiveis)
    if ilegiveis:
        print(f"\n{len(ilegiveis)} não abrem com nenhuma das duas chaves:")
        for item in ilegiveis[:20]:
            print("  ", item)
        print("Já estavam assim antes; a chave antiga não ajuda.")
    if so_conferir:
        print("\nSó conferência: nada foi gravado.")
        return 0
    if restam:
        print(f"\nAinda faltam {restam}. Rode de novo.")
        return 1
    print("\nTudo na chave atual. MASTER_KEY_PREVIOUS já pode sair do .env.")
    return 0


async def _principal(so_conferir: bool) -> int:
    atual = os.environ.get("MASTER_KEY", "")
    anterior = os.environ.get("MASTER_KEY_PREVIOUS", "")
    if len(atual) < 32 or len(anterior) < 32 or atual == anterior:
        print(
            "Defina no .env a MASTER_KEY nova e a antiga em MASTER_KEY_PREVIOUS "
            "(diferentes, com 32 caracteres ou mais).",
            file=sys.stderr,
        )
        return 2
    engine = create_async_engine(os.environ["MIGRATION_DATABASE_URL"])
    try:
        resultado = await rotaciona(
            engine,
            await todas_as_contas(engine),
            SecretBox(atual, anterior),
            so_conferir=so_conferir,
        )
    finally:
        await engine.dispose()
    return _imprime(resultado, so_conferir)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="Regrava os segredos na MASTER_KEY atual.")
    p.add_argument("--conferir", action="store_true", help="só conta, não grava")
    sys.exit(asyncio.run(_principal(p.parse_args().conferir)))
