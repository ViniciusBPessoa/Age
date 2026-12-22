"""Guardar um arquivo enviado e amarrá-lo à mensagem que o usa."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.crypto import cifrar_bytes, cifrar_texto, decifrar_bytes
from app.core.erros import ConteudoRecusado, NaoEncontrado
from app.repositories import conversations as repo
from app.services.imagem_recebida import (
    MAXIMO_POR_MENSAGEM,
    ImagemRecusada,
    validar,
)
from app.services.pdf_recebido import PdfRecusado, extrair


@dataclass(frozen=True)
class AnexoGuardado:
    id: UUID
    filename: str
    media_type: str
    size_bytes: int
    page_count: int | None
    pages_read: int | None


async def guardar(
    db: AsyncSession, user_id: UUID, *, dados: bytes, nome: str | None
) -> AnexoGuardado:
    try:
        anexo = validar(dados)
    except ImagemRecusada as e:
        # `motivo` é escrito para quem está olhando a tela.
        raise ConteudoRecusado("imagem_recusada", e.motivo) from e

    # Nome só para exibir. Truncado porque é texto de origem externa e a
    # coluna não tem por que receber 4 KB de nome.
    nome = (nome or ("documento.pdf" if anexo.e_pdf else "imagem"))[:200]

    # O texto do PDF sai AQUI, não na hora de montar o prompt.
    #
    # PDF escaneado não tem texto nenhum, e descobrir isso no worker
    # faria a pessoa esperar um turno inteiro — já cobrado — para ouvir
    # "não entendi o anexo". Extraindo no upload, a recusa é imediata e
    # o arquivo ainda está na tela.
    texto: str | None = None
    paginas: int | None = None
    lidas: int | None = None
    if anexo.e_pdf:
        try:
            # Em outra thread: a extração é CPU pura, e no laço de eventos
            # um PDF lento deixava a API inteira esperando.
            pdf = await asyncio.to_thread(extrair, anexo.dados, nome=nome)
        except PdfRecusado as e:
            raise ConteudoRecusado("pdf_recusado", e.motivo) from e
        texto, paginas, lidas = pdf.texto, pdf.paginas, pdf.paginas_lidas

    attachment_id = uuid4()
    await repo.guardar_anexo(
        db,
        id=attachment_id,
        user_id=user_id,
        # Nasce sem mensagem: o envio é que amarra.
        message_id=None,
        conversation_id=None,
        filename=nome,
        media_type=anexo.media_type,
        size_bytes=anexo.tamanho,
        sha256=anexo.sha256,
        # Cifrados com o contexto da conta (migration 0016). O `sha256`
        # acima é do arquivo em claro e continua servindo à deduplicação;
        # ele não devolve o conteúdo.
        data_enc=cifrar_bytes(user_id, anexo.dados),
        extracted_text_enc=cifrar_texto(user_id, texto),
        page_count=paginas,
    )
    return AnexoGuardado(
        id=attachment_id,
        filename=nome,
        media_type=anexo.media_type,
        size_bytes=anexo.tamanho,
        page_count=paginas,
        pages_read=lidas,
    )


async def vincular_anexos(
    db: AsyncSession,
    *,
    user_id: UUID,
    attachment_ids: list[UUID],
    message_id: UUID,
    conversation_id: UUID,
) -> None:
    """Amarra anexos já enviados a uma mensagem que acabou de nascer.

    Chamado pelo envio da mensagem, dentro da MESMA transação: se o
    envio falhar, os anexos continuam órfãos e reutilizáveis, em vez de
    apontarem para uma mensagem que não existe.

    Recusa id que não é da conta (RLS já filtraria, mas o erro explícito
    diz o que aconteceu), id já usado em outra mensagem, e lista acima
    do limite. Um id repetido na mesma lista conta uma vez.
    """
    if not attachment_ids:
        return

    # `dict.fromkeys` preserva a ordem e remove repetido: a ordem é o
    # que a pessoa escolheu, e "compare a primeira com a segunda" só
    # faz sentido se ela sobreviver.
    unicos = list(dict.fromkeys(attachment_ids))
    if len(unicos) > MAXIMO_POR_MENSAGEM:
        raise ConteudoRecusado(
            "anexos_demais", f"No máximo {MAXIMO_POR_MENSAGEM} imagens por mensagem."
        )

    por_id = await repo.anexos_por_id(db, user_id, unicos)
    for anexo_id in unicos:
        anexo = por_id.get(anexo_id)
        if anexo is None:
            raise ConteudoRecusado(
                "anexo_desconhecido",
                "Um dos anexos não existe mais. Envie a imagem de novo.",
            )
        if anexo.message_id is not None:
            raise ConteudoRecusado(
                "anexo_ja_usado", "Este anexo já foi enviado em outra mensagem."
            )

    for posicao, anexo_id in enumerate(unicos):
        anexo = por_id[anexo_id]
        anexo.message_id = message_id
        anexo.conversation_id = conversation_id
        anexo.position = posicao


async def conteudo(
    db: AsyncSession, user_id: UUID, attachment_id: UUID
) -> tuple[bytes, str]:
    """Os bytes e o tipo. De outra conta, ou ilegível, é "não existe".

    Ilegível é MASTER_KEY trocada: para a tela o efeito é o mesmo, uma
    imagem que não carrega, e o log do cofre registra o motivo.
    """
    linha = (await repo.anexos_por_id(db, user_id, [attachment_id])).get(attachment_id)
    dados = decifrar_bytes(user_id, linha.data_enc) if linha is not None else None
    if linha is None or dados is None:
        raise NaoEncontrado("anexo_nao_encontrado", "Anexo não existe.")
    return dados, linha.media_type
