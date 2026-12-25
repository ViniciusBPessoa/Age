"""Rotas de conversa e de mensagem (§6.2)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Query, status
from pydantic import BaseModel, Field, ValidationError

from app.core.config import get_settings
from app.core.deps import CurrentUser, DbSession
from app.core.limites import Cursor
from app.core.rate_limit import enforce
from app.services.conversations import gestao, mensagens

router = APIRouter(tags=["conversations"])


# ---------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------
class ConversationOut(BaseModel):
    id: UUID
    title: str | None
    title_is_auto: bool
    provider_key: str | None
    model: str | None
    # Nullable: `None` significa "herda da conta" (§5.7.2). Um default
    # não-nulo faria a camada 2 vencer a camada 1 por acidente.
    target_default: str
    pinned_at: datetime | None
    archived_at: datetime | None
    last_message_at: datetime | None
    message_count: int
    created_at: datetime
    # §8.1: quantos eventos e tarefas esta conversa colocou na vida da
    # pessoa. É o que diferencia "conversa que resolveu algo" de
    # "conversa que não foi pra frente" ao olhar a lista meses depois —
    # sem isto a sidebar é uma pilha de títulos.
    applied_events: int = 0
    applied_tasks: int = 0


class ConversationList(BaseModel):
    items: list[ConversationOut]
    next_cursor: str | None = None


class CreateConversation(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    provider_key: str | None = Field(default=None, max_length=50)
    model: str | None = Field(default=None, max_length=100)


class UpdateConversation(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    provider_key: str | None = Field(default=None, max_length=50)
    model: str | None = Field(default=None, max_length=100)
    target_default: Literal["event", "task", "both", "ask"] | None = None


class AnexoOut(BaseModel):
    """Um anexo de mensagem, SEM os bytes.

    A lista de mensagens nao carrega imagem: 4 fotos de 5 MB viram ~27
    MB em base64, num endpoint que o chat chama no `done` de TODO turno.
    O cliente recebe o id e busca cada imagem por
    `GET /attachments/{id}/content`, que o navegador cacheia como
    qualquer imagem.
    """

    id: UUID
    filename: str
    media_type: str
    size_bytes: int
    # Só em PDF. A tela mostra "12 páginas" sem reabrir o arquivo.
    page_count: int | None = None


class FonteOut(BaseModel):
    """Uma página que a busca na web usou (§5.1.3)."""

    titulo: str
    url: str
    site: str | None = None
    confiavel: bool = True


def _fontes_de(tool_calls) -> list[FonteOut]:
    """As fontes gravadas em `tool_calls`, se houver.

    A coluna serve a dois conteúdos e eles são discriminados pela
    FORMA, não por um campo de tipo: as chamadas de ferramenta são uma
    LISTA; as fontes, um dicionário com a chave `fontes`. Uma mensagem
    antiga, ou de outro formato, devolve lista vazia em vez de quebrar
    a conversa inteira.
    """
    if not isinstance(tool_calls, dict):
        return []
    brutas = tool_calls.get("fontes")
    if not isinstance(brutas, list):
        return []
    out: list[FonteOut] = []
    for b in brutas:
        if not isinstance(b, dict) or not b.get("url"):
            continue
        try:
            out.append(FonteOut(**b))
        except ValidationError:
            # Fonte malformada não derruba a leitura das outras.
            continue
    return out


class MessageOut(BaseModel):
    id: UUID
    role: str
    content: str | None
    provider_key: str | None
    model: str | None
    # Os tokens já estavam no banco desde o M1 e eram descartados aqui
    # na serialização. O custo é do PAR (pergunta + resposta) e fica na
    # resposta, porque o provedor cobra o prompt inteiro — que já inclui
    # a pergunta. Mensagem do usuário vem com os três em `null`.
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    estimated_cost_usd: float | None = None
    # Vazio na esmagadora maioria das mensagens.
    attachments: list[AnexoOut] = Field(default_factory=list)
    # As páginas que a busca na web usou (§5.1.3), para a lista de
    # fontes sobreviver ao F5. Vem da coluna `tool_calls`, que o dreno
    # já copia — ver `_fontes_de`.
    fontes: list[FonteOut] = Field(default_factory=list)
    created_at: datetime


class MessageList(BaseModel):
    items: list[MessageOut]
    next_cursor: str | None = None
    # A última mensagem ainda espera resposta: a tela religa neste stream.
    pending_turn_id: UUID | None = None


class SendMessage(BaseModel):
    content: str = Field(min_length=1, max_length=8000)
    # Idempotência no envio: duplo-clique não custa dois turnos (§5.1).
    client_turn_id: UUID | None = None
    # Ids devolvidos por POST /attachments. Vazio no caso comum.
    #
    # `content` segue obrigatorio mesmo com anexo: imagem sem
    # pergunta faz o modelo adivinhar o que se quer dela, e a
    # resposta vira descricao generica. A tela sugere uma pergunta
    # em vez de deixar enviar vazio.
    #
    # `max_length` repete o limite de `MAXIMO_POR_MENSAGEM`: aqui o
    # pydantic recusa antes de abrir transacao, e `vincular_anexos`
    # recusa de novo porque e ele que fala com o banco.
    attachment_ids: list[UUID] = Field(default_factory=list, max_length=4)

    # Botao "pesquisa aprofundada" do composer (§5.1.3).
    #
    # Vive na MENSAGEM, nao na conversa: ligar para uma pergunta e
    # deixar ligado faria toda mensagem seguinte ler o conteudo das
    # paginas (~6.500 tokens contra ~1.200), sem a pessoa ter pedido.
    deep_search: bool = False


class TurnAccepted(BaseModel):
    turn_id: UUID
    message_id: UUID
    stream_url: str


def _saida(conversa) -> ConversationOut:
    return ConversationOut.model_validate(conversa, from_attributes=True)


# ---------------------------------------------------------------
# Conversas
# ---------------------------------------------------------------
@router.get("/conversations")
async def list_conversations(
    user: CurrentUser,
    db: DbSession,
    filter: Literal["active", "archived", "trash"] = "active",
    q: str | None = Query(default=None, max_length=200),
    limit: int = Query(default=50, ge=1, le=100),
    cursor: Cursor | None = None,
) -> ConversationList:
    """Lista para a sidebar (§8.1)."""
    pagina = await gestao.listar(
        db, user.id, filtro=filter, q=q, limite=limit, cursor=cursor
    )
    itens = []
    for conversa in pagina.conversas:
        eventos, tarefas = pagina.aplicados.get(conversa.id, (0, 0))
        itens.append(
            _saida(conversa).model_copy(
                update={"applied_events": eventos, "applied_tasks": tarefas}
            )
        )
    return ConversationList(items=itens, next_cursor=pagina.proximo)


@router.post("/conversations", status_code=status.HTTP_201_CREATED)
async def create_conversation(
    body: CreateConversation, user: CurrentUser, db: DbSession
) -> ConversationOut:
    return _saida(await gestao.criar(db, user.id, **body.model_dump()))


@router.get("/conversations/{conversation_id}")
async def get_conversation(
    conversation_id: UUID, user: CurrentUser, db: DbSession
) -> ConversationOut:
    return _saida(await gestao.abrir(db, user.id, conversation_id))


@router.patch("/conversations/{conversation_id}")
async def update_conversation(
    conversation_id: UUID,
    body: UpdateConversation,
    user: CurrentUser,
    db: DbSession,
) -> ConversationOut:
    campos = body.model_dump(exclude_none=True)
    return _saida(await gestao.alterar(db, user.id, conversation_id, campos))


@router.post("/conversations/{conversation_id}/archive", status_code=204)
async def archive(conversation_id: UUID, user: CurrentUser, db: DbSession) -> None:
    await gestao.arquivar(db, user.id, conversation_id, sim=True)


@router.post("/conversations/{conversation_id}/unarchive", status_code=204)
async def unarchive(conversation_id: UUID, user: CurrentUser, db: DbSession) -> None:
    await gestao.arquivar(db, user.id, conversation_id, sim=False)


@router.post("/conversations/{conversation_id}/pin", status_code=204)
async def pin(conversation_id: UUID, user: CurrentUser, db: DbSession) -> None:
    await gestao.fixar(db, user.id, conversation_id, sim=True)


@router.post("/conversations/{conversation_id}/unpin", status_code=204)
async def unpin(conversation_id: UUID, user: CurrentUser, db: DbSession) -> None:
    await gestao.fixar(db, user.id, conversation_id, sim=False)


@router.delete("/conversations/{conversation_id}", status_code=204)
async def delete_conversation(
    conversation_id: UUID, user: CurrentUser, db: DbSession
) -> None:
    """Soft delete, com janela de 30 dias (§6.2.4)."""
    await gestao.apagar(db, user.id, conversation_id)


@router.post("/conversations/{conversation_id}/restore", status_code=204)
async def restore(conversation_id: UUID, user: CurrentUser, db: DbSession) -> None:
    await gestao.restaurar(db, user.id, conversation_id)


@router.post("/conversations/{conversation_id}/fork", status_code=201)
async def fork_conversation(
    conversation_id: UUID,
    user: CurrentUser,
    db: DbSession,
    up_to_message_id: UUID | None = None,
) -> ConversationOut:
    """Ramifica a partir de uma mensagem (§8.1)."""
    return _saida(
        await gestao.ramificar(db, user.id, conversation_id, up_to_message_id)
    )


# ---------------------------------------------------------------
# Mensagens
# ---------------------------------------------------------------
@router.get("/conversations/{conversation_id}/messages")
async def list_messages(
    conversation_id: UUID,
    user: CurrentUser,
    db: DbSession,
    limit: int = Query(default=100, ge=1, le=200),
    cursor: Cursor | None = None,
) -> MessageList:
    pagina = await mensagens.listar(
        db, user.id, conversation_id, limite=limit, cursor=cursor
    )
    return MessageList(
        items=[
            MessageOut(
                id=m.linha.id,
                role=m.linha.role,
                content=m.texto,
                provider_key=m.linha.provider_key,
                model=m.linha.model,
                prompt_tokens=m.linha.prompt_tokens,
                completion_tokens=m.linha.completion_tokens,
                estimated_cost_usd=m.linha.estimated_cost_usd,
                attachments=[
                    AnexoOut(
                        id=x.id,
                        filename=x.filename,
                        media_type=x.media_type,
                        size_bytes=x.size_bytes,
                        page_count=x.page_count,
                    )
                    for x in m.anexos
                ],
                fontes=_fontes_de(m.tool_calls),
                created_at=m.linha.created_at,
            )
            for m in pagina.itens
        ],
        next_cursor=pagina.proximo,
        pending_turn_id=pagina.turno_sem_resposta,
    )


@router.delete(
    "/conversations/{conversation_id}/messages/{message_id}", status_code=204
)
async def delete_message(
    conversation_id: UUID, message_id: UUID, user: CurrentUser, db: DbSession
) -> None:
    await mensagens.apagar(db, user.id, conversation_id, message_id)


@router.post("/conversations/{conversation_id}/messages", status_code=202)
async def send_message(
    conversation_id: UUID,
    body: SendMessage,
    user: CurrentUser,
    db: DbSession,
) -> TurnAccepted:
    """Persiste a mensagem, enfileira o turno e responde na hora.

    Não espera o modelo: é o ponto central da separação por perfil de
    execução (§2.3). A resposta chega em milissegundos mesmo que o turno
    leve minutos.

    **O limite mais importante do sistema** (§2219: "limite separado e
    mais baixo para rotas que disparam LLM"). Cada chamada aceita aqui
    enfileira um turno que vai gastar token de uma chave de API real e
    ocupar o worker por até 5 minutos. É a única rota em que estourar o
    limite custa dinheiro ao usuário, e a resposta 202 imediata esconde
    isso: o cliente não sente a demora que normalmente freia um laço.

    Limitado por usuário, não por IP: o custo segue a chave, que é da
    conta.
    """
    await enforce(
        "llm:turn",
        str(user.id),
        get_settings().rate_limit_llm_per_user,
        "Muitas mensagens em pouco tempo. Aguarde um momento antes de "
        "enviar a próxima.",
    )
    envio = await mensagens.enviar(
        db,
        user.id,
        conversation_id,
        texto=body.content,
        client_turn_id=body.client_turn_id,
        attachment_ids=body.attachment_ids,
        deep_search=body.deep_search,
    )
    return TurnAccepted(
        turn_id=envio.turn_id,
        message_id=envio.message_id,
        stream_url=f"/api/v1/turns/{envio.turn_id}/stream",
    )
