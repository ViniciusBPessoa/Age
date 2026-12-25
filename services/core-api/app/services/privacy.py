"""Exportar, contar e apagar os dados da conta (§6.2.5 e §9.6)."""

from __future__ import annotations

import logging
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.crypto import decifrar_texto
from app.core.erros import Conflito, ConteudoRecusado
from app.repositories import conexoes as externas
from app.repositories import privacy as repo
from app.repositories import provas
from app.services import conexoes

log = logging.getLogger("core-api.privacy")

UNDO_WINDOW = timedelta(days=30)

# Os três avisos de §6.2.5 e §9.6, num lugar só. A UI os mostra na
# tela; o texto vive aqui para não divergir entre a tela e a resposta
# da API — e para que mudá-lo seja uma decisão, não um descuido.
LIMIT_LLM = (
    "O que já foi enviado ao provedor de LLM não volta. Apagar aqui "
    "apaga do Age; o que o DeepSeek, o OpenAI ou o Gemini retiveram "
    "segue a política deles."
)
LIMIT_BACKUP = (
    "Backup do banco tem retenção própria. A conversa sai do sistema "
    "ativo imediatamente, mas pode persistir em backup cifrado até o "
    "ciclo de retenção expirar."
)
LIMIT_EXTERNAL_EVENTS = (
    "Eventos que o Age criou no seu calendário externo não são "
    "apagados. Eles são seus, estão na sua agenda, e removê-los seria "
    "destrutivo — se quiser tirar, dá para fazer antes, pela lista "
    "abaixo."
)


@dataclass(frozen=True)
class Contagens:
    conversations: int
    messages: int
    events: int
    tasks: int
    routines: int
    study_subjects: int
    plans: int
    focus_sessions: int


async def contar(db: AsyncSession, user_id: UUID) -> Contagens:
    return Contagens(*await repo.contagens(db, user_id))


@dataclass(frozen=True)
class Previa:
    apaga: Contagens
    preserva: list[str]
    eventos_fora: int


def _ficam(counts: Contagens) -> list[str]:
    ficam = [
        f"{counts.events} eventos na sua agenda",
        f"{counts.tasks} tarefas",
        f"{counts.routines} rotinas",
    ]
    if counts.focus_sessions:
        ficam.append(f"{counts.focus_sessions} registros de foco do Pomodoro")
    return ficam


async def previa_da_exclusao(db: AsyncSession, user_id: UUID, escopo: str) -> Previa:
    """O que vai sair e o que vai ficar, antes de confirmar."""
    counts = await contar(db, user_id)
    external = await repo.eventos_criados_fora(db, user_id)

    if escopo == "history":
        return Previa(
            apaga=replace(
                counts,
                events=0,
                tasks=0,
                routines=0,
                study_subjects=0,
                plans=0,
                focus_sessions=0,
            ),
            preserva=[
                *_ficam(counts),
                f"{counts.study_subjects} assuntos de estudo",
                "tudo que foi aplicado a partir de um plano",
            ],
            eventos_fora=external,
        )

    preserva = []
    if external:
        preserva.append(
            f"{external} eventos que o Age criou no seu calendário "
            "externo (veja o aviso abaixo)"
        )
    return Previa(apaga=counts, preserva=preserva, eventos_fora=external)


async def exportar(db: AsyncSession, user_id: UUID) -> dict:
    """Tudo em JSON, com as conversas decifradas."""
    out: dict = {
        "exported_at": datetime.now(UTC).isoformat(),
        "account": {},
        "conversations": [],
        "events": [],
        "tasks": [],
        "routines": [],
        "study": [],
        "exams": [],
        "google_connections": [],
        "google_events": [],
        "focus": [],
        "limits": {
            "llm": LIMIT_LLM,
            "backup": LIMIT_BACKUP,
        },
    }

    account = await repo.conta(db, user_id)
    if account:
        out["account"] = {
            "email": account[0],
            "name": account[1],
            "timezone": account[2],
            "locale": account[3],
            "created_at": account[4].isoformat(),
        }

    # Conversas e mensagens em duas consultas, montadas aqui: o conteúdo
    # está cifrado (migration 0016), então o `json_agg` no banco, que era
    # como isto se montava, exportaria os blobs em vez do texto.
    conversations = await repo.conversas(db, user_id)
    messages = await repo.mensagens(db, user_id)
    por_conversa: dict = {}
    for cid, role, blob, created_at in messages:
        por_conversa.setdefault(cid, []).append(
            {
                "role": role,
                "content": decifrar_texto(user_id, blob),
                "created_at": created_at.isoformat(),
            }
        )
    out["conversations"] = [
        {
            "id": str(r[0]),
            "title": r[1],
            "created_at": r[2].isoformat(),
            "messages": por_conversa.get(r[0], []),
        }
        for r in conversations
    ]

    events = await repo.eventos(db, user_id)
    out["events"] = [
        {
            "title": r[0],
            "start": r[1].isoformat(),
            "end": r[2].isoformat(),
            "flexibility": r[3],
            "created_by_age": r[4],
        }
        for r in events
    ]

    tasks = await repo.tarefas(db, user_id)
    out["tasks"] = [
        {
            "title": r[0],
            "notes": r[1],
            "due_date": r[2].isoformat() if r[2] else None,
            "due_at": r[3].isoformat() if r[3] else None,
            "status": r[4],
            "completed_at": r[5].isoformat() if r[5] else None,
            "priority": r[6],
            "estimated_min": r[7],
        }
        for r in tasks
    ]

    routines = await repo.rotinas(db, user_id)
    out["routines"] = [
        {
            "title": r[0],
            "rrule": r[1],
            "duration_min": r[2],
            "target_per_week": r[3],
            "started_at": r[4].isoformat(),
            "paused_at": r[5].isoformat() if r[5] else None,
            "ended_at": r[6].isoformat() if r[6] else None,
            "occurrences": r[7],
        }
        for r in routines
    ]

    study = await repo.estudo(db, user_id)
    out["study"] = [
        {
            "name": r[0],
            "deadline": r[1].isoformat() if r[1] else None,
            "status": r[2],
            "topics": r[3],
        }
        for r in study
    ]

    out["exams"] = [
        {
            "subject": r.subject,
            "weight": float(r.weight) if r.weight is not None else None,
            "start": r.start_at.isoformat(),
            "end": r.end_at.isoformat(),
        }
        for r in await provas.listar(db, user_id)
    ]

    # Sem a credencial, que não é dado da pessoa: é a chave da porta dela.
    out["google_connections"] = [
        {
            "account": v.conexao.conta,
            "calendars": [
                {
                    "name": a.name,
                    "read": a.read_enabled,
                    "titles_to_assistant": a.send_titles_to_llm,
                }
                for a in v.agendas
            ],
        }
        for v in await conexoes.listar(db, user_id)
    ]
    out["google_events"] = [
        {
            "title": r.title,
            "start": r.start_at.isoformat(),
            "end": r.end_at.isoformat(),
            "location": r.location,
            "calendar": r.name,
        }
        for r in await externas.tudo_copiado(db, user_id)
    ]

    out["focus"] = [
        {
            "item_type": r[0],
            "item_title": r[1],
            "start": r[2].isoformat(),
            "end": r[3].isoformat(),
            "seconds": r[4],
            "completed": r[5],
        }
        for r in await repo.focos(db, user_id)
    ]

    return out


async def apagar_historico(db: AsyncSession, user_id: UUID) -> tuple[int, list[str]]:
    """Quantas conversas saíram e o que continua como estava."""
    apagadas = await repo.apagar_conversas(db, user_id)
    return apagadas, _ficam(await contar(db, user_id))


async def encerrar_conta(
    db: AsyncSession,
    user_id: UUID,
    *,
    email_digitado: str,
    ciente_dos_eventos_fora: bool,
) -> int:
    """Marca a conta para exclusão. Devolve os eventos que ficam lá fora."""
    conta = await repo.conta(db, user_id)
    if conta is None or email_digitado.strip().lower() != conta.email.strip().lower():
        raise ConteudoRecusado(
            "invalid_input",
            "Digite o e-mail da conta para confirmar. Isso existe "
            "para um clique acidental não apagar tudo.",
        )

    external = await repo.eventos_criados_fora(db, user_id)
    if external and not ciente_dos_eventos_fora:
        raise Conflito(
            "external_events_need_acknowledgement",
            LIMIT_EXTERNAL_EVENTS,
            detalhes={"external_events_created": external},
        )

    # Agora, e não no expurgo: conta encerrada não guarda chave do Google.
    await conexoes.desconectar_tudo(db, user_id)
    await repo.encerrar_conta(db, user_id)
    log.info("conta %s marcada para exclusão", user_id)
    return external
