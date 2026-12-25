"""A agenda e as propostas, para o worker (§3.4).

Ele lê a agenda por aqui em vez de ir ao banco: o Scheduler é regra
delicada, e em duas versões divergiria.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, status

from app.api.internal.auth import WorkerUser
from app.core.db import user_session
from app.core.limites import Instante, MapaPequeno
from app.services import calendar, propostas

# ---------------------------------------------------------------
# Interno: o worker lê a agenda por aqui (§3.4)
# ---------------------------------------------------------------
internal = APIRouter(prefix="/internal/calendar", tags=["internal"])


@internal.get("/events")
async def internal_events(
    user_id: WorkerUser,
    start: Instante = Query(...),
    end: Instante = Query(...),
) -> dict:
    # Sessão própria com `app.user_id` do usuário dono do job: a leitura
    # cruzada também passa por RLS (§4.2.3).
    async with user_session(user_id) as db:
        events = await calendar.eventos(db, user_id, start, end, para_modelo=True)
        return {
            "events": [
                {
                    "id": e.id,
                    "title": e.title,
                    "start": e.start.isoformat(),
                    "end": e.end.isoformat(),
                    "flexibility": e.flexibility.value,
                    **({"busy": False} if not e.ocupa else {}),
                    # Do Google: o Age lê e não mexe.
                    **({"external": True} if e.externo else {}),
                }
                for e in events
            ],
            # Há título escrito por outra pessoa: o turno passa a valer como
            # o que leu página ou arquivo, e só propõe (§9.4).
            "third_party_text": any(
                e.externo is not None and e.externo.de_outra_pessoa for e in events
            ),
        }


@internal.get("/resolve-events")
async def internal_resolve_events(
    user_id: WorkerUser,
    ids: str = Query(
        ..., max_length=20_000, description="ids separados por vírgula"
    ),
) -> dict:
    """Confere se cada bloco existe, é do usuário, e em qual tabela vive.

    Serve ao vínculo com bloco que JÁ ESTÁ na agenda (§5.7.1): o modelo
    pegou o id em `get_events` e quer dizer "esta tarefa cobre aquele
    bloco". Antes de empilhar a proposta, alguém tem de confirmar o id,
    e a ferramenta precisa poder DIZER ao usuário qual bloco não serviu.

    Por id e não por janela, diferente de `/events`: o bloco pode ter
    sido visto turnos atrás, e `_check_window` (§7.0) limita o tamanho
    da janela, o que tornaria um bloco distante impossível de conferir.

    Não distingue "não existe" de "não é seu": as duas respostas são
    `found: false`, porque distinguir daria ao worker um jeito de
    descobrir se um id existe na conta de outra pessoa. A separação real
    vem da RLS da sessão, não deste handler.
    """
    pedidos = [parte.strip() for parte in ids.split(",") if parte.strip()]
    if not pedidos:
        return {"events": []}
    # Teto para a consulta não virar varredura: nenhum pedido honesto
    # liga uma tarefa a cinquenta blocos.
    if len(pedidos) > 50:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "error": {
                    "code": "too_many_ids",
                    "message": "No máximo 50 blocos por consulta.",
                }
            },
        )

    async with user_session(user_id) as db:
        achados = await calendar.resolve_events(db, user_id, pedidos)
        return {
            "events": [
                {
                    "id": a.ref_id,
                    "kind": a.kind,
                    "title": a.title,
                    "start": a.start.isoformat() if a.start else None,
                    "end": a.end.isoformat() if a.end else None,
                    "found": a.found,
                }
                for a in achados
            ]
        }


@internal.get("/free-slots")
async def internal_free_slots(
    user_id: WorkerUser,
    start: Instante = Query(...),
    end: Instante = Query(...),
    duration_min: int = Query(..., ge=5, le=600),
    deadline: Instante | None = Query(default=None),
    count: int = Query(default=10, ge=1, le=50),
) -> dict:
    async with user_session(user_id) as db:
        slots = await calendar.horarios_livres(
            db,
            user_id,
            start,
            end,
            duration_min=duration_min,
            deadline=deadline,
            count=count,
        )
        return {
            "slots": [
                {
                    "start": s.start.isoformat(),
                    "end": s.end.isoformat(),
                    "score": s.score,
                    "reasons": list(s.reasons),
                }
                for s in slots
            ]
        }


@internal.get("/workload")
async def internal_workload(
    user_id: WorkerUser,
    start: Instante = Query(...),
    end: Instante = Query(...),
) -> dict:
    async with user_session(user_id) as db:
        loads, _ = await calendar.carga(db, user_id, start, end)
        return {
            "days": [
                {
                    "day": load.day.isoformat(),
                    "busy_hours": round(load.busy.total_seconds() / 3600, 2),
                    "event_count": load.event_count,
                    "over_limit": load.over_limit,
                }
                for load in loads
            ]
        }


@internal.get("/pending-proposals")
async def internal_pending_proposals(
    user_id: WorkerUser,
    start: Instante = Query(...),
    end: Instante = Query(...),
) -> dict:
    """O que foi proposto e ainda espera aprovação, na janela."""
    async with user_session(user_id) as db:
        return await propostas.listar_pendentes(db, user_id, start, end)


@internal.post("/discard-proposals")
async def internal_discard_proposals(user_id: WorkerUser, body: MapaPequeno) -> dict:
    """Descarta propostas pendentes numa janela, pelo chat."""
    async with user_session(user_id) as db:
        return await propostas.descartar(
            db,
            user_id,
            start=body["start"],
            end=body["end"],
            titulo=body.get("title_contains"),
        )


@internal.post("/apply-proposals")
async def internal_apply_proposals(user_id: WorkerUser, body: MapaPequeno) -> dict:
    """Aplica propostas pendentes, pela conversa."""
    async with user_session(user_id) as db:
        return await propostas.confirmar(
            db,
            user_id,
            start=body.get("start"),
            end=body.get("end"),
            titulo=body.get("title_contains"),
            confirm_blocking=bool(body.get("confirm_blocking")),
        )
