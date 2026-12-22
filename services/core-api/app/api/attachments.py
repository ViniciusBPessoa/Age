"""Upload de anexo para uma mensagem: imagem ou PDF (§5.1.1).

## Por que uma rota separada, e não o corpo do POST da mensagem

O anexo nasce ANTES da mensagem. A pessoa escolhe a imagem enquanto
ainda está escrevendo, vê a miniatura, pode trocá-la ou remover — e só
depois manda. Embutir os bytes no POST do envio obrigaria a esperar o
upload no clique de enviar, com a interface parada, e perderia tudo se
o envio falhasse.

Então: `POST /attachments` devolve um id, e `POST /messages` recebe a
lista de ids. Anexo que nunca é referenciado fica órfão, e é por isso
que a migration 0013 tem índice parcial para achá-lo.

## O limite de 5 MB e o BFF

O BFF (`app/api/[...path]/route.ts`) bufferiza todo POST em memória para
poder repetir o request após renovar o token, e o cabeçalho de lá avisa
que isso impõe "um limite de tamanho implícito". Com 5 MB o buffer é
aceitável — é da ordem de uma foto de celular, e o Node aguenta sem
suar. Por isso NÃO abri caminho de upload paralelo: seria infraestrutura
nova para resolver um problema que este limite já resolve.

Se um dia o limite subir para vídeo ou PDF de centenas de páginas, o
caminho certo é upload direto para object storage com URL assinada — e
aí o BFF sai da frente por completo, em vez de ser remendado.

## PDF vira TEXTO, e a tela diz isso

O modelo não aceita PDF. O texto é extraído aqui com `pypdf` e enviado
como texto; os bytes originais ficam guardados para a pessoa reabrir o
que mandou. PDF escaneado (foto das páginas) não tem texto para
extrair, e é recusado com uma frase que explica o que fazer — em vez de
ser aceito e silenciosamente não chegar ao modelo.

## O que é validado, e onde

O tipo vem dos BYTES (`services/imagem_recebida.py`), nunca do
`Content-Type` que o cliente mandou nem da extensão do arquivo. O
tamanho é checado antes do formato, porque é o que a pessoa pode
resolver. E a constraint da migration 0013 repete os dois limites no
banco: a rota dá a frase legível, a constraint garante a invariante.
"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, File, UploadFile, status
from fastapi.responses import Response
from pydantic import BaseModel

from app.core.config import get_settings
from app.core.deps import CurrentUser, DbSession
from app.core.rate_limit import enforce
from app.services.conversations import anexos
from app.services.imagem_recebida import TAMANHO_MAXIMO

router = APIRouter(prefix="/attachments", tags=["attachments"])


class AttachmentOut(BaseModel):
    id: UUID
    filename: str
    media_type: str
    size_bytes: int
    # Só em PDF. A tela mostra "12 páginas" e avisa quando o documento
    # foi cortado no teto — um anexo que virou outra coisa precisa
    # dizer isso, senão a pessoa supõe que o modelo viu o arquivo.
    page_count: int | None = None
    pages_read: int | None = None


@router.post(
    "",
    response_model=AttachmentOut,
    status_code=status.HTTP_201_CREATED,
    summary="Envia uma imagem para anexar a uma mensagem",
)
async def upload_attachment(
    db: DbSession,
    user: CurrentUser,
    file: UploadFile = File(...),
) -> AttachmentOut:
    await enforce(
        "upload",
        str(user.id),
        get_settings().rate_limit_upload_per_user,
        "Muitos arquivos em pouco tempo. Aguarde um momento.",
    )

    # `file.size` vem do cliente e pode mentir; o que vale é o que
    # chegou. Lê no máximo um byte além do limite: é o bastante para
    # `validar` recusar com a frase de tamanho, e um envio de 2 GB não
    # vira 2 GB na memória do processo antes de ser recusado.
    dados = await file.read(TAMANHO_MAXIMO + 1)
    guardado = await anexos.guardar(db, user.id, dados=dados, nome=file.filename)
    return AttachmentOut.model_validate(guardado, from_attributes=True)


@router.get(
    "/{attachment_id}/content",
    summary="Os bytes de um anexo, para a tela mostrar a imagem",
    response_class=Response,
)
async def attachment_content(
    attachment_id: UUID,
    db: DbSession,
    user: CurrentUser,
) -> Response:
    """Serve a imagem.

    Rota separada da listagem de mensagens de propósito: 4 fotos de
    5 MB viram ~27 MB em base64, e a listagem é chamada no `done` de
    TODO turno. Aqui cada imagem é uma requisição que o navegador
    cacheia como qualquer outra.

    A segurança é o `WHERE user_id`: o RLS já filtra, e a condição
    explícita faz o 404 vir no lugar de um 500 confuso. Um id de outra
    conta é 404, não 403 — "este anexo existe mas não é seu" é
    informação que não precisa ser dada.
    """
    dados, tipo = await anexos.conteudo(db, user.id, attachment_id)
    return Response(
        content=dados,
        media_type=tipo,
        headers={
            # `private`: a resposta depende do cookie de sessão, e um
            # cache compartilhado guardando isto entregaria a imagem de
            # uma conta para outra. O conteúdo é imutável — o id nunca
            # aponta para bytes diferentes —, então `immutable` poupa
            # revalidação enquanto a aba vive.
            "Cache-Control": "private, max-age=86400, immutable",
            # Nunca inline: um SVG malicioso servido inline executaria
            # script na origem da API. Não aceitamos SVG hoje, e este
            # header garante que aceitar um dia não vire um buraco.
            "Content-Disposition": "attachment",
            "X-Content-Type-Options": "nosniff",
        },
    )
