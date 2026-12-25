"""Ler e enviar mensagens. Enviar é o que cria um turno (§5.1)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from age_contracts import CONTRACT_VERSION, JobName
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.crypto import cifrar_texto, decifrar_json, decifrar_texto
from app.core.erros import Conflito
from app.core.redis import get_arq
from app.core.tracing import current_trace_id
from app.core.turnos import devolver_vaga, ocupar_vaga
from app.models import Message, MessageAttachment
from app.repositories import conversations as repo
from app.repositories.turn_sync import apply_title_suggestion, drain_turn_outputs
from app.services.conversations.anexos import vincular_anexos
from app.services.conversations.gestao import carregar, ler_cursor
from app.services.conversations.turnos import sem_resposta
from app.services.plan_store import promote_drafts


@dataclass(frozen=True)
class MensagemLida:
    linha: Message
    texto: str | None
    # Chamadas de ferramenta (lista) ou fontes da busca (dicionário).
    tool_calls: Any
    anexos: list[MessageAttachment]


@dataclass(frozen=True)
class PaginaDeMensagens:
    itens: list[MensagemLida]
    proximo: str | None
    # O turno que ainda não respondeu a última mensagem, se houver.
    turno_sem_resposta: UUID | None


async def listar(
    db: AsyncSession,
    user_id: UUID,
    conversation_id: UUID,
    *,
    limite: int,
    cursor: str | None,
) -> PaginaDeMensagens:
    await carregar(db, user_id, conversation_id)

    # Copia o que o worker produziu e aplica o título sugerido (§6.2.2).
    await drain_turn_outputs(db, user_id, conversation_id)
    await apply_title_suggestion(db, user_id, conversation_id)

    # Promove rascunhos de plano aqui também, e não só no `GET /plans`.
    #
    # A promoção era preguiçosa de um jeito que dependia do RELÓGIO DO
    # NAVEGADOR: a tela buscava `/plans` ao receber o evento `plan`, e
    # se essa busca chegasse antes do rascunho ser gravado, nada mais
    # buscava e a proposta ficava invisível para sempre.
    #
    # Medido na conta do usuário: busca às 20:24:12.77, rascunho às
    # 20:24:15 — 2,2 s de diferença, e o `promoted` ficou `false` até
    # eu ir ver. Três rascunhos estavam presos assim.
    #
    # Esta rota é chamada no `done` de todo turno, então promover aqui
    # tira o navegador da equação: quando a resposta aparece na tela, o
    # plano já existe.
    await promote_drafts(db, user_id)

    linhas = await repo.mensagens(
        db,
        user_id,
        conversation_id,
        depois_de=ler_cursor(cursor),
        limite=limite + 1,
    )
    pagina = linhas[:limite]
    anexos = await repo.anexos_das_mensagens(db, user_id, [m.id for m in pagina])
    lidas = [
        MensagemLida(
            linha=m,
            # Decifrado aqui, na saída: o resto do caminho não vê texto.
            texto=decifrar_texto(user_id, m.content_enc),
            tool_calls=decifrar_json(user_id, m.tool_calls_enc),
            anexos=anexos.get(m.id, []),
        )
        for m in pagina
    ]
    proximo = (
        pagina[-1].created_at.isoformat() if len(linhas) > limite and pagina else None
    )
    # Só a última página termina na última mensagem da conversa.
    ultima = pagina[-1] if pagina and proximo is None else None
    return PaginaDeMensagens(lidas, proximo, await sem_resposta(db, user_id, ultima))


async def apagar(
    db: AsyncSession, user_id: UUID, conversation_id: UUID, message_id: UUID
) -> None:
    await carregar(db, user_id, conversation_id)
    await repo.apagar_mensagem(
        db, user_id, conversation_id, message_id, datetime.now(UTC)
    )


@dataclass(frozen=True)
class Envio:
    turn_id: UUID
    message_id: UUID


async def enviar(
    db: AsyncSession,
    user_id: UUID,
    conversation_id: UUID,
    *,
    texto: str,
    client_turn_id: UUID | None,
    attachment_ids: list[UUID],
    deep_search: bool,
) -> Envio:
    """Persiste a mensagem e enfileira o turno. Não espera o modelo (§2.3)."""
    conversa = await carregar(db, user_id, conversation_id)
    turn_id = client_turn_id or uuid4()

    # Idempotência no envio (§5.1). A guarda vive em `core.messages`,
    # não em `ai.turns`: aquela linha só existe depois que o worker
    # consome o job, e entre dois POSTs de um duplo-clique ainda não
    # existe — os dois passavam. Quem arbitra corrida é o banco, no
    # recurso que ESTA operação cria.
    if client_turn_id is not None:
        ja_enviada = await repo.mensagem_do_turno(db, user_id, turn_id)
        if ja_enviada is not None:
            return Envio(turn_id, ja_enviada)

    message_id = uuid4()
    # Antes de enfileirar: se o índice único acusar duplicata, queremos
    # saber ANTES de o worker gastar tokens.
    inserida = await repo.inserir_mensagem(
        db,
        id=message_id,
        user_id=user_id,
        conversation_id=conversation_id,
        role="user",
        content_enc=cifrar_texto(user_id, texto),
        # Sempre, mesmo quando o cliente não mandou: é por aqui que se
        # sabe de quem é o turno antes de o worker criar a linha dele.
        client_turn_id=turn_id,
    )
    if not inserida:
        existente = await repo.mensagem_do_turno(db, user_id, turn_id)
        if existente is None:
            # O índice é único entre todas as contas: o id é de um turno
            # de outra pessoa, e devolver sucesso fingiria que é deste.
            raise Conflito("turn_id_in_use", "Não consegui enviar. Tente de novo.")
        return Envio(turn_id, existente)

    # Na MESMA transacao do INSERT da mensagem: se o envio falhar, os
    # anexos continuam orfaos e reutilizaveis, em vez de apontarem para
    # uma mensagem que nao existe. E DEPOIS da guarda de duplicata, para
    # nao amarrar anexo a uma mensagem que o indice unico recusou.
    await vincular_anexos(
        db,
        user_id=user_id,
        attachment_ids=attachment_ids,
        message_id=message_id,
        conversation_id=conversation_id,
    )

    primeira_troca = conversa.message_count == 0
    sem_titulo = conversa.title is None
    await repo.registrar_envio(db, user_id, conversation_id, datetime.now(UTC))
    # A linha em `ai.turns` é criada pelo WORKER ao consumir, não aqui:
    # `core-api` só tem SELECT no schema `ai` (§2.3.2), e furar essa
    # fronteira para ganhar conveniência é exatamente como ela apodrece.
    # A idempotência do envio é garantida pelo `_job_id` do ARQ, que
    # recusa job duplicado com o mesmo id.
    await _enfileirar(
        user_id,
        conversation_id,
        Envio(turn_id, message_id),
        deep_search=deep_search,
        com_titulo=primeira_troca and sem_titulo,
    )
    return Envio(turn_id, message_id)


async def _enfileirar(
    user_id: UUID,
    conversation_id: UUID,
    envio: Envio,
    *,
    deep_search: bool,
    com_titulo: bool,
) -> None:
    # Do contexto, não do header: `TraceMiddleware` já sanitizou o valor
    # e gerou um quando a requisição chegou sem nenhum. Ler o header
    # cru faria o job viajar com `None` em toda chamada que não passa
    # pelo BFF — smoke test, `curl`, `/docs` — que são justamente as que
    # alguém roda para depurar.
    trace_id = current_trace_id()

    # Por último, com a mensagem já no banco mas ainda sem commit: se não
    # couber, o 429 desfaz tudo e nenhum caminho de erro acima segura vaga.
    await ocupar_vaga(user_id, envio.turn_id, get_settings().max_concurrent_turns)

    arq = await get_arq()
    try:
        await arq.enqueue_job(
            JobName.RUN_TURN,
            {
                "contract_version": CONTRACT_VERSION,
                "turn_id": str(envio.turn_id),
                "conversation_id": str(conversation_id),
                "user_id": str(user_id),
                "message_id": str(envio.message_id),
                "trace_id": trace_id,
                "deep_search": deep_search,
            },
            _job_id=f"turn:{envio.turn_id}",
        )
    except Exception:
        await devolver_vaga(user_id, envio.turn_id)
        raise

    # Título depois da primeira troca (§6.2.2). Job separado e de baixa
    # prioridade: falhar não afeta a conversa.
    if com_titulo:
        await arq.enqueue_job(
            JobName.TITLE_CONVERSATION,
            {
                "contract_version": CONTRACT_VERSION,
                "conversation_id": str(conversation_id),
                "user_id": str(user_id),
                "trace_id": trace_id,
            },
            _job_id=f"title:{conversation_id}",
            _defer_by=3,  # dá tempo de a resposta começar
        )
