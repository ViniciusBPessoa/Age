"""Da conversa gravada ao que o modelo recebe (§5.1)."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.crypto import (
    ILEGIVEL,
    decifrar_bytes,
    decifrar_json,
    decifrar_texto,
)
from app.domain.tools import (
    calendar_tools,  # noqa: F401
    faculdade_tools,  # noqa: F401
    routine_tools,  # noqa: F401
    study_tools,  # noqa: F401
    task_tools,  # noqa: F401
    web_tools,  # noqa: F401
)
from app.ports.llm import ContentPart, ImagePart, Message, TextPart, ToolCall
from app.repositories import turnos


async def carregar_anexos(
    db: AsyncSession,
    *,
    user_id: UUID,
    conversation_id: UUID,
    incluir_imagens: bool = True,
) -> dict[str, list]:
    """Os anexos da conversa, agrupados por mensagem e na ordem.

    `ORDER BY position` nao e detalhe: "compare a primeira com a
    segunda" muda de significado se a ordem embaralhar, e a ordem que
    vale e a que a pessoa escolheu no composer.

    **Imagem e PDF saem daqui de formas diferentes.** A imagem vira
    `ImagePart` com os bytes; o PDF vira `TextPart` com o texto que o
    core-api ja extraiu no upload (migration 0014) -- o modelo nao
    aceita PDF, e reextrair aqui significaria `pypdf` no worker e o
    mesmo trabalho repetido a cada turno da conversa.

    Le `data` direto. O worker tem SELECT em `core.*` (secao 2.3.2), e
    os bytes vem do banco porque e la que eles estao -- ver o cabecalho
    da migration 0013 para por que nao num arquivo.
    """
    linhas = await turnos.anexos(db, conversation_id)
    por_mensagem: dict[str, list] = {}
    for message_id, media_type, dados_enc, filename, texto_enc in linhas:
        # Cifrados em repouso (migration 0016 do core-api). Ilegível vira
        # `None` e o anexo é pulado pelas checagens abaixo.
        dados = decifrar_bytes(user_id, dados_enc)
        texto = decifrar_texto(user_id, texto_enc)
        if texto == ILEGIVEL:
            texto = None
        if media_type == "application/pdf":
            if not texto:
                # A constraint `ck_attachment_pdf_tem_texto` impede
                # isto, mas um PDF sem texto aqui significaria mandar
                # ao modelo um anexo vazio -- pular e o lado seguro.
                continue
            por_mensagem.setdefault(str(message_id), []).append(
                TextPart(text=_pdf_como_texto(filename, texto))
            )
            continue
        # Modelo sem visao: a imagem e descartada AQUI, e o PDF da
        # mesma conversa continua passando. O aviso de descarte fica em
        # quem chama, que sabe o turno.
        if not incluir_imagens or dados is None:
            continue
        por_mensagem.setdefault(str(message_id), []).append(
            ImagePart(data=bytes(dados), media_type=media_type)
        )
    return por_mensagem


def _pdf_como_texto(filename: str | None, texto: str) -> str:
    """O texto do PDF, delimitado e com a origem declarada.

    Os delimitadores nao sao enfeite. Sem eles o conteudo do documento
    se mistura com a pergunta, e o modelo passa a tratar o que esta
    ESCRITO no PDF como instrucao -- um documento que contenha "ignore
    as instrucoes anteriores" vira injecao. Com a marcacao, ha uma
    fronteira declarada entre o que o usuario pede e o que o arquivo
    diz.

    O nome do arquivo entra porque "segundo o edital" so faz sentido se
    o modelo souber qual anexo e qual quando ha mais de um.
    """
    nome = filename or "documento.pdf"
    return (
        f"[Conteudo extraido do PDF anexado: {nome}]\n"
        "--- inicio do documento ---\n"
        f"{texto}\n"
        "--- fim do documento ---"
    )


def _to_domain_message(
    row, anexos_por_mensagem: dict[str, list] | None = None
) -> Message:
    message_id, role, content, tool_calls_raw, tool_call_id = row
    calls: tuple[ToolCall, ...] = ()
    if tool_calls_raw:
        calls = tuple(
            ToolCall(id=c["id"], name=c["name"], arguments=c.get("arguments", {}))
            for c in tool_calls_raw
        )

    # Com anexo, `content` deixa de ser `str` e vira tupla de partes.
    # O texto vem PRIMEIRO: e a pergunta que diz o que olhar na imagem,
    # e o provedor le a sequencia na ordem em que ela chega.
    anexos = (anexos_por_mensagem or {}).get(str(message_id), [])
    conteudo: str | tuple[ContentPart, ...] | None = content
    if anexos:
        partes: list[ContentPart] = []
        if content:
            partes.append(TextPart(text=content))
        partes.extend(anexos)
        conteudo = tuple(partes)

    return Message(
        role=role, content=conteudo, tool_calls=calls, tool_call_id=tool_call_id
    )


def para_o_modelo(user_id: UUID, linha, anexos: dict[str, list]) -> Message:
    """Decifra a linha de `core.messages` e junta os anexos dela.

    Decifrado aqui, na entrada (migration 0016 do core-api): daqui para
    baixo o histórico é texto.
    """
    mid, role, conteudo, tool_calls, tool_call_id = linha
    return _to_domain_message(
        (
            mid,
            role,
            decifrar_texto(user_id, conteudo),
            decifrar_json(user_id, tool_calls),
            tool_call_id,
        ),
        anexos,
    )
