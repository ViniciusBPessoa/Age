"""Listar, criar, arquivar, apagar e ramificar conversas (§6.2)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.crypto import decifrar_texto
from app.core.erros import NaoEncontrado, PedidoInvalido
from app.models import Conversation
from app.repositories import conversations as repo
from app.services.turn_sync import (
    apply_pending_titles,
    apply_title_suggestion,
    drain_turn_outputs,
)


def ler_cursor(cursor: str | None) -> datetime | None:
    if not cursor:
        return None
    try:
        return datetime.fromisoformat(cursor)
    except ValueError as exc:
        raise PedidoInvalido("invalid_cursor", "Cursor inválido.") from exc


async def carregar(
    db: AsyncSession, user_id: UUID, conversation_id: UUID, *, apagada: bool = False
) -> Conversation:
    conversa = await repo.buscar(db, user_id, conversation_id, apagada=apagada)
    if conversa is None:
        raise NaoEncontrado("conversation_not_found", "Conversa não encontrada.")
    return conversa


# Quantas mensagens recentes a busca decifra. O banco não busca em texto
# cifrado, então a busca por conteúdo decifra na aplicação, e isto é o
# teto do custo: medido em 15 µs por mensagem no container do core-api,
# 5.000 ficam em ~80 ms. Mensagem mais antiga que isso só é achada pelo
# título.
_BUSCA_MAX_MENSAGENS = 5000


async def _conversas_com_texto(
    db: AsyncSession, user_id: UUID, q: str
) -> set[UUID]:
    """Conversas com alguma mensagem que contém TODAS as palavras de `q`.

    Sem diferença de maiúscula. Equivale ao `plainto_tsquery('simple')`
    de antes, exceto que casa pedaço de palavra ("calc" acha "cálculo"
    não, "calc" acha "calculo" sim): a busca antiga, por token inteiro,
    era mais estreita que o que as pessoas digitam.
    """
    termos = [t.casefold() for t in q.split() if t]
    if not termos:
        return set()
    achadas: set[UUID] = set()
    recentes = await repo.textos_recentes(db, user_id, _BUSCA_MAX_MENSAGENS)
    for conversation_id, blob in recentes:
        if conversation_id in achadas:
            continue
        texto = (decifrar_texto(user_id, blob) or "").casefold()
        if all(t in texto for t in termos):
            achadas.add(conversation_id)
    return achadas


@dataclass(frozen=True)
class Pagina:
    conversas: list[Conversation]
    # `(eventos, tarefas)` que cada conversa pôs na vida da pessoa.
    aplicados: dict[UUID, tuple[int, int]]
    proximo: str | None


async def listar(
    db: AsyncSession,
    user_id: UUID,
    *,
    filtro: Literal["active", "archived", "trash"],
    q: str | None,
    limite: int,
    cursor: str | None,
) -> Pagina:
    """Lista para a sidebar (§8.1).

    Paginação por cursor, não offset: a lista muda enquanto é paginada
    (§7.0).
    """
    # O worker grava a resposta em `ai.turn_outputs` porque não pode
    # escrever em `core` (§2.3.2). Drenar na leitura garante que a
    # sidebar nunca mostre contagem defasada.
    await drain_turn_outputs(db, user_id)
    # Pelo mesmo motivo, o titulo sugerido precisa ser aplicado aqui: a
    # versao por conversa so roda ao abrir uma, e quem acabou de mandar
    # a primeira mensagem esta olhando justamente para a lista.
    await apply_pending_titles(db, user_id)

    # Busca por título OU conteúdo das mensagens (§8.1). O conteúdo está
    # cifrado (migration 0016), então essa metade roda aqui.
    busca = (q, await _conversas_com_texto(db, user_id, q)) if q else None
    linhas = await repo.listar(
        db,
        user_id,
        filtro=filtro,
        titulo_ou_ids=busca,
        antes_de=ler_cursor(cursor),
        limite=limite + 1,
    )
    pagina = linhas[:limite]
    return Pagina(
        conversas=pagina,
        aplicados=await repo.itens_aplicados(db, user_id, [c.id for c in pagina]),
        proximo=(
            pagina[-1].created_at.isoformat()
            if len(linhas) > limite and pagina
            else None
        ),
    )


async def criar(
    db: AsyncSession,
    user_id: UUID,
    *,
    title: str | None,
    provider_key: str | None,
    model: str | None,
) -> Conversation:
    return await repo.criar(
        db,
        id=uuid4(),
        user_id=user_id,
        title=title,
        title_is_auto=title is None,
        provider_key=provider_key,
        model=model,
    )


async def abrir(
    db: AsyncSession, user_id: UUID, conversation_id: UUID
) -> Conversation:
    """A conversa com o que o worker já produziu para ela."""
    await carregar(db, user_id, conversation_id)
    await drain_turn_outputs(db, user_id, conversation_id)
    await apply_title_suggestion(db, user_id, conversation_id)
    return await carregar(db, user_id, conversation_id)


async def alterar(
    db: AsyncSession, user_id: UUID, conversation_id: UUID, campos: dict[str, Any]
) -> Conversation:
    await carregar(db, user_id, conversation_id)
    campos = dict(campos)

    # Renomear manualmente desliga o título automático para sempre
    # (§6.2.2): o gerado nunca sobrescreve escolha humana.
    if "title" in campos:
        campos["title_is_auto"] = False

    if campos:
        await repo.alterar(
            db, user_id, conversation_id, **campos, updated_at=datetime.now(UTC)
        )
    return await carregar(db, user_id, conversation_id)


async def arquivar(
    db: AsyncSession, user_id: UUID, conversation_id: UUID, *, sim: bool
) -> None:
    await carregar(db, user_id, conversation_id)
    quando = datetime.now(UTC) if sim else None
    await repo.alterar(db, user_id, conversation_id, archived_at=quando)


async def fixar(
    db: AsyncSession, user_id: UUID, conversation_id: UUID, *, sim: bool
) -> None:
    await carregar(db, user_id, conversation_id)
    quando = datetime.now(UTC) if sim else None
    await repo.alterar(db, user_id, conversation_id, pinned_at=quando)


async def apagar(db: AsyncSession, user_id: UUID, conversation_id: UUID) -> None:
    """Soft delete, com janela de 30 dias (§6.2.4).

    Não apaga na hora por três razões: arrepender-se é comum; um turno
    pode estar rodando no worker e violaria FK; e o audit_log ficaria
    apontando para nada.

    O que esta rota NÃO faz: tocar eventos, tarefas ou planos que a
    conversa criou. Eles foram aprovados pelo usuário (§6.2.3).
    """
    await carregar(db, user_id, conversation_id)
    await repo.alterar(
        db, user_id, conversation_id, deleted_at=datetime.now(UTC), pinned_at=None
    )


async def restaurar(db: AsyncSession, user_id: UUID, conversation_id: UUID) -> None:
    await carregar(db, user_id, conversation_id, apagada=True)
    await repo.alterar(db, user_id, conversation_id, deleted_at=None)


async def ramificar(
    db: AsyncSession,
    user_id: UUID,
    conversation_id: UUID,
    ate_a_mensagem: UUID | None,
) -> Conversation:
    """Ramifica a partir de uma mensagem (§8.1).

    Equivale a editar mensagem antiga nos outros produtos, mas preserva
    as duas versões em vez de sobrescrever — útil quando um plano foi
    para um lado e você quer tentar outro.
    """
    origem = await carregar(db, user_id, conversation_id)
    ramo = uuid4()
    await repo.criar(
        db,
        id=ramo,
        user_id=user_id,
        title=f"{origem.title or 'Conversa'} (ramo)",
        title_is_auto=False,
        provider_key=origem.provider_key,
        model=origem.model,
        target_default=origem.target_default,
    )

    ate = None
    if ate_a_mensagem is not None:
        ate = await repo.hora_da_mensagem(db, user_id, ate_a_mensagem)
    originais = await repo.mensagens(db, user_id, conversation_id, ate=ate)
    repo.copiar_mensagens(
        db,
        (
            {
                "id": uuid4(),
                "user_id": user_id,
                "conversation_id": ramo,
                "role": m.role,
                # Mesma conta, mesmo contexto de cifra: o blob vale como
                # está no ramo novo, sem decifrar e cifrar de novo.
                "content_enc": m.content_enc,
                "tool_calls_enc": m.tool_calls_enc,
                "tool_call_id": m.tool_call_id,
                "provider_key": m.provider_key,
                "model": m.model,
            }
            for m in originais
        ),
    )
    await repo.alterar(
        db,
        user_id,
        ramo,
        message_count=len(originais),
        last_message_at=originais[-1].created_at if originais else None,
    )
    return await carregar(db, user_id, ramo)
