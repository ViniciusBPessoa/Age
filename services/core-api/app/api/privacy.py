"""Exportação, exclusão e os limites honestos.

ARQUITETURA.md §6.2.5 e §9.6. Esta é a tela em que o produto tem de
dizer a verdade sobre o que NÃO consegue fazer, e as frases estão no
código porque são conteúdo, não decoração:

- **O que já foi enviado ao provedor de LLM não volta.** Apagar aqui
  apaga do Age; o que o DeepSeek ou o OpenAI retiveram segue a política
  deles. Prometer o contrário seria mentira.
- **Backup tem retenção própria.** A conversa sai do sistema ativo na
  hora, mas pode persistir em backup cifrado até o ciclo expirar.
- **Eventos criados em provedor externo não são apagados.** São do
  usuário, estão na agenda dele, e apagá-los ao excluir a conta seria
  destrutivo.

Omitir qualquer uma delas vira quebra de confiança quando o usuário
descobre sozinho — que é pior que o limite em si.

Três níveis de exclusão, com escopos distintos (§9.6):

| Ação | Apaga | Preserva |
|---|---|---|
| Apagar conversa | o diálogo daquela conversa | eventos, tarefas, planos |
| Apagar histórico | todos os diálogos | tudo que foi aplicado |
| Apagar conta | tudo no Age | eventos em provedor externo |

Janela de 30 dias para desfazer nos três.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from app.core.deps import CurrentUser, DbSession
from app.services import privacy
from app.services.privacy import (
    LIMIT_BACKUP,
    LIMIT_EXTERNAL_EVENTS,
    LIMIT_LLM,
    UNDO_WINDOW,
)

router = APIRouter(prefix="/privacy", tags=["privacy"])

class LimitsOut(BaseModel):
    llm: str
    backup: str
    external_events: str
    undo_window_days: int


class ExportCounts(BaseModel):
    conversations: int
    messages: int
    events: int
    tasks: int
    routines: int
    study_subjects: int
    plans: int
    focus_sessions: int


class DeletionPreviewOut(BaseModel):
    """O que vai sair e o que vai ficar, antes de confirmar.

    Mostrar isto antes é o que diferencia uma exclusão informada de um
    clique em "apagar tudo" seguido de arrependimento. Os números são
    reais, não estimados.
    """

    scope: str
    will_delete: ExportCounts
    will_preserve: list[str]
    limits: LimitsOut
    undo_until: datetime
    external_events_created: int


def _limites() -> LimitsOut:
    return LimitsOut(
        llm=LIMIT_LLM,
        backup=LIMIT_BACKUP,
        external_events=LIMIT_EXTERNAL_EVENTS,
        undo_window_days=UNDO_WINDOW.days,
    )


@router.get("/limits", response_model=LimitsOut)
async def limits(user: CurrentUser) -> LimitsOut:
    """Os limites honestos, para a tela mostrar sem repetir texto."""
    return _limites()


@router.get("/deletion-preview", response_model=DeletionPreviewOut)
async def deletion_preview(
    user: CurrentUser,
    db: DbSession,
    scope: Annotated[str, Query(pattern="^(history|account)$")] = "history",
) -> DeletionPreviewOut:
    previa = await privacy.previa_da_exclusao(db, user.id, scope)
    return DeletionPreviewOut(
        scope=scope,
        will_delete=ExportCounts.model_validate(previa.apaga, from_attributes=True),
        will_preserve=previa.preserva,
        limits=_limites(),
        undo_until=datetime.now(UTC) + UNDO_WINDOW,
        external_events_created=previa.eventos_fora,
    )


@router.get("/export")
async def export_data(user: CurrentUser, db: DbSession) -> dict:
    """Exportação completa em JSON (§9.6).

    Inclui as conversas. Nenhum dado é usado para treinar nada, e o
    export existe para que isso seja verificável — não só afirmado.
    """
    return await privacy.exportar(db, user.id)


class DeleteHistoryOut(BaseModel):
    conversations_deleted: int
    undo_until: datetime
    preserved: list[str]
    limits: LimitsOut
    message: str


@router.post("/delete-history", response_model=DeleteHistoryOut)
async def delete_history(user: CurrentUser, db: DbSession) -> DeleteHistoryOut:
    """Apaga todos os diálogos, preserva o que foi aplicado (§6.2.5).

    Soft delete, com a janela de 30 dias. O job de expurgo faz o resto
    — e é ele que torna a janela real em vez de promessa.
    """
    count, ficam = await privacy.apagar_historico(db, user.id)
    return DeleteHistoryOut(
        conversations_deleted=count,
        undo_until=datetime.now(UTC) + UNDO_WINDOW,
        preserved=ficam,
        limits=_limites(),
        message=(
            f"{count} conversas apagadas. Sua agenda, tarefas e rotinas "
            f"continuam como estavam. Dá para desfazer por "
            f"{UNDO_WINDOW.days} dias."
        ),
    )


class DeleteAccountIn(BaseModel):
    """Confirmação por digitação, não por checkbox.

    Apagar a conta é a ação mais destrutiva do produto, e um clique
    acidental não deve bastar. Digitar o próprio e-mail é o padrão que
    o usuário já conhece de outros serviços.
    """

    confirm_email: str = Field(min_length=3, max_length=320)
    understood_external_events: bool = False


class DeleteAccountOut(BaseModel):
    scheduled: bool
    purge_at: datetime
    external_events_kept: int
    limits: LimitsOut
    message: str


@router.post("/delete-account", response_model=DeleteAccountOut)
async def delete_account(
    payload: DeleteAccountIn, user: CurrentUser, db: DbSession
) -> DeleteAccountOut:
    """Agenda a exclusão da conta, com janela de 30 dias (§9.6).

    Não apaga na hora, de propósito: a janela de desfazer é o que
    transforma um arrependimento em um clique, e não em um ticket de
    suporte que não tem solução.
    """
    external = await privacy.encerrar_conta(
        db,
        user.id,
        email_digitado=payload.confirm_email,
        ciente_dos_eventos_fora=payload.understood_external_events,
    )

    purge_at = datetime.now(UTC) + UNDO_WINDOW
    return DeleteAccountOut(
        scheduled=True,
        purge_at=purge_at,
        external_events_kept=external,
        limits=_limites(),
        message=(
            f"Conta encerrada. O expurgo definitivo acontece em "
            f"{purge_at:%d/%m/%Y}; até lá, entrar de novo desfaz. "
            + (
                f"Os {external} eventos que eu criei no seu calendário "
                "externo continuam lá."
                if external
                else ""
            )
        ),
    )
