"""A agenda e as propostas, para o worker (§3.4).

Ele lê a agenda por aqui em vez de ir ao banco: o Scheduler é regra
delicada, e em duas versões divergiria.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import bindparam, text

from app.api.calendar import _bad_window
from app.api.internal.auth import WorkerUser
from app.core.db import user_session
from app.core.limites import Instante, MapaPequeno
from app.domain.scheduler import find_free_slots, summarize_workload
from app.services.calendar_access import (
    load_policy,
    read_busy,
    read_events,
)
from app.services.plan_store import promote_drafts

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
        try:
            events = await read_events(db, user_id, start, end)
        except ValueError as exc:
            raise _bad_window(str(exc)) from exc

        return {
            "events": [
                {
                    "id": e.id,
                    "title": e.title,
                    "start": e.start.isoformat(),
                    "end": e.end.isoformat(),
                    "flexibility": e.flexibility.value,
                }
                for e in events
            ]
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

    from app.services.task_store import resolve_events

    async with user_session(user_id) as db:
        achados = await resolve_events(db, user_id, pedidos)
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
        try:
            busy = await read_busy(db, user_id, start, end)
        except ValueError as exc:
            raise _bad_window(str(exc)) from exc

        policy = await load_policy(db, user_id)
        slots = find_free_slots(
            busy=busy,
            window_start=start,
            window_end=end,
            duration=timedelta(minutes=duration_min),
            policy=policy,
            deadline=deadline,
            max_results=count,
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
        try:
            busy = await read_busy(db, user_id, start, end)
            events = await read_events(db, user_id, start, end)
        except ValueError as exc:
            raise _bad_window(str(exc)) from exc

        policy = await load_policy(db, user_id)
        per_day: dict = {}
        for event in events:
            day = event.start.astimezone(policy.tz).date()
            per_day[day] = per_day.get(day, 0) + 1

        loads = summarize_workload(busy, per_day, start, end, policy)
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
    """O que foi proposto e ainda espera aprovação, na janela.

    Existe por causa de um relato real: o usuário pediu um plano de
    estudo, viu 28 blocos na tela da agenda, perguntou ao Age "o que eu
    tenho hoje?" e ouviu "não achei nada".

    As duas respostas estavam certas cada uma por si. A tela mostra
    propostos com borda tracejada (o cabeçalho dizia "28 propostos"), e
    `/events` só devolve o que foi APLICADO, que é o correto para
    `find_free_slots`: horário proposto não está ocupado, senão o
    Scheduler recusaria encaixar qualquer coisa perto dele.

    O furo era o modelo não ter como enxergar a outra metade. Ele lia a
    agenda aplicada e concluía "vazio", sem saber que havia 28 itens
    pendurados esperando o usuário.

    Esta rota é SÓ leitura e deliberadamente separada de `/events`:
    misturar as duas fontes num endpoint só faria propostos contarem
    como ocupação e quebraria o agendamento (§5.3).
    """
    async with user_session(user_id) as db:
        await promote_drafts(db, user_id)

        rows = await db.execute(
            text(
                """
                SELECT pi.after, pi.op, p.id
                FROM core.plan_items pi
                JOIN core.plans p ON p.id = pi.plan_id
                WHERE p.user_id = :uid
                  AND p.status = 'proposed'
                  AND pi.status = 'pending'
                  AND pi.target = 'event'
                  AND pi.after IS NOT NULL
                ORDER BY pi.sequence
                """
            ),
            {"uid": str(user_id)},
        )

        itens: list[dict] = []
        planos: set[str] = set()
        for after, op, plan_id in rows.all():
            payload = after if isinstance(after, dict) else json.loads(after)
            inicio = payload.get("start")
            if not inicio:
                continue
            try:
                quando = datetime.fromisoformat(inicio)
            except ValueError:
                continue
            # Janela comparada com consciência de fuso: `start` vem com
            # offset, e comparar ingênuo levantaria TypeError.
            if quando < start or quando > end:
                continue
            planos.add(str(plan_id))
            itens.append(
                {
                    "title": payload.get("title"),
                    "start": inicio,
                    "end": payload.get("end"),
                    "op": op,
                }
            )

        return {
            "count": len(itens),
            "plan_count": len(planos),
            "items": itens[:50],
        }


@internal.post("/discard-proposals")
async def internal_discard_proposals(
    user_id: WorkerUser,
    body: MapaPequeno,
) -> dict:
    """Descarta propostas pendentes numa janela, pelo chat.

    Relato: "está lá como proposta, não posso mais alterar, não posso
    mais editar, que porra é essa". O usuário tinha razão: havia
    `propose_*` para criar e nada para desfazer antes de aprovar.

    Escrita que NÃO passa por plano, de propósito. A regra de §5.2 é
    que nada entra na agenda sem aprovação; descartar uma proposta não
    coloca nada na agenda, tira. Exigir um plano para rejeitar outro
    plano criaria uma escada sem fim, e o pior caso de um engano aqui é
    pedir ao Age que proponha de novo.
    """
    inicio = datetime.fromisoformat(body["start"])
    fim = datetime.fromisoformat(body["end"])
    titulo = (body.get("title_contains") or "").strip().lower()

    async with user_session(user_id) as db:
        await promote_drafts(db, user_id)

        rows = await db.execute(
            text(
                """
                SELECT pi.id, pi.after, pi.plan_id
                FROM core.plan_items pi
                JOIN core.plans p ON p.id = pi.plan_id
                WHERE p.user_id = :uid
                  AND p.status = 'proposed'
                  AND pi.status = 'pending'
                  AND pi.after IS NOT NULL
                """
            ),
            {"uid": str(user_id)},
        )

        alvos: list[tuple[str, str]] = []
        for item_id, after, _plan in rows.all():
            payload = after if isinstance(after, dict) else json.loads(after)
            bruto = payload.get("start")
            if not bruto:
                continue
            try:
                quando = datetime.fromisoformat(bruto)
            except ValueError:
                continue
            if quando < inicio or quando > fim:
                continue
            nome = payload.get("title") or ""
            if titulo and titulo not in nome.lower():
                continue
            alvos.append((str(item_id), nome))

        if not alvos:
            return {"discarded": 0, "items": []}

        # `IN (...)` com `expanding`, não `ANY(:ids)`: o asyncpg espera
        # uma LISTA Python para um array, e a literal do Postgres
        # (`'{a,b}'`) chega como str e estoura com "a sized iterable
        # container expected (got type 'str')". Foi exatamente o que
        # aconteceu no primeiro teste real desta rota.
        await db.execute(
            text(
                "UPDATE core.plan_items SET status = 'rejected' "
                "WHERE id IN :ids AND user_id = :uid"
            ).bindparams(bindparam("ids", expanding=True)),
            {
                "ids": [UUID(i) for i, _ in alvos],
                "uid": str(user_id),
            },
        )
        # Planos que ficaram sem nada pendente saem de `proposed`:
        # continuariam contando no cabeçalho da agenda pedindo uma
        # aprovação que não tem mais o que aprovar.
        await db.execute(
            text(
                """
                UPDATE core.plans p SET status = 'rejected'
                WHERE p.user_id = :uid AND p.status = 'proposed'
                  AND NOT EXISTS (
                      SELECT 1 FROM core.plan_items pi
                      WHERE pi.plan_id = p.id AND pi.status = 'pending'
                  )
                """
            ),
            {"uid": str(user_id)},
        )

        return {
            "discarded": len(alvos),
            "items": [nome for _, nome in alvos[:20]],
        }


@internal.post("/apply-proposals")
async def internal_apply_proposals(
    user_id: WorkerUser,
    body: MapaPequeno,
) -> dict:
    """Aplica propostas pendentes, pela conversa.

    Até aqui o Age só sabia PROPOR. Para confirmar era preciso clicar no
    cartão, e o relato foi que isso nunca funcionava: o cartão sumia, e
    a agenda, que mostra as propostas, não tinha botão de aprovar. Numa
    conversa fluida, "pode confirmar" tem de bastar.

    §13 da ARQUITETURA.md previu este dia em letras: "o poder existe,
    com um limite deliberado: ele propõe e o usuário aprova em um
    clique. Se isso incomodar na prática, a mudança é pequena e
    localizada [...] é um ajuste de política, não de arquitetura".

    **O princípio continua de pé.** Nada entra na agenda sem o usuário
    aprovar; o que muda é o canal da aprovação, de clique para palavra.
    As travas que mantêm isso verdadeiro:

    - o worker só chama esta rota com consentimento explícito no turno
      (a regra fica no prompt, e `test_apply_proposals.py` a cobra);
    - a janela limita o alcance ao que acabou de ser proposto, para que
      "pode" não alcance uma proposta esquecida de outro dia;
    - conflito bloqueante NÃO entra por palavra: volta como pergunta
      nomeando o choque, e o usuário decide sabendo qual é.

    Usa `aprovar_plano`, o mesmo caminho da rota pública: duplicar a
    ordem de aplicação, a revalidação e o registro de undo em duas
    versões seria a forma mais cara de divergir.
    """
    from app.domain.plan_executor import PlanExpired, RevalidationFailed
    from app.services.aprovacao import (
        PlanoJaDecidido,
        PlanoNaoEncontrado,
        PropostaMudou,
        aprovar_plano,
    )

    janela_inicio = body.get("start")
    janela_fim = body.get("end")
    titulo = (body.get("title_contains") or "").strip().lower()
    confirmar_bloqueante = bool(body.get("confirm_blocking"))

    async with user_session(user_id) as db:
        await promote_drafts(db, user_id)

        rows = await db.execute(
            text(
                """
                SELECT pi.id, pi.after, pi.plan_id
                FROM core.plan_items pi
                JOIN core.plans p ON p.id = pi.plan_id
                WHERE p.user_id = :uid
                  AND p.status = 'proposed'
                  AND pi.status = 'pending'
                """
            ),
            {"uid": str(user_id)},
        )

        # Agrupa por plano: `apply_plan` é por plano, e a janela de
        # undo também. Juntar itens de planos diferentes num pedido só
        # mentiria sobre atomicidade.
        por_plano: dict[str, list[UUID]] = {}
        nomes: list[str] = []
        for item_id, after, plan_id in rows.all():
            payload: dict = {}
            if after is not None:
                payload = after if isinstance(after, dict) else json.loads(after)

            # Item sem horário (tarefa, remoção) entra quando não há
            # filtro de janela: ele não tem como ser comparado a uma.
            bruto = payload.get("start")
            if janela_inicio and janela_fim:
                if not bruto:
                    continue
                try:
                    quando = datetime.fromisoformat(bruto)
                except ValueError:
                    continue
                if quando < datetime.fromisoformat(
                    janela_inicio
                ) or quando > datetime.fromisoformat(janela_fim):
                    continue

            nome = payload.get("title") or ""
            if titulo and titulo not in nome.lower():
                continue

            por_plano.setdefault(str(plan_id), []).append(item_id)
            if nome:
                nomes.append(nome)

        if not por_plano:
            return {
                "applied": 0,
                "items": [],
                "message": "Nada pendente para confirmar nessa janela.",
            }

        total = 0
        recusados: list[str] = []
        for plan_id, item_ids in por_plano.items():
            try:
                resultado = await aprovar_plano(
                    db,
                    user_id,
                    UUID(plan_id),
                    item_ids=item_ids,
                    confirm_blocking=confirmar_bloqueante,
                )
            except (PlanExpired, RevalidationFailed) as exc:
                recusados.append(str(exc))
                continue
            except (PlanoNaoEncontrado, PlanoJaDecidido, PropostaMudou):
                # Decidida pelo cartão neste mesmo instante.
                recusados.append("essa proposta já tinha sido decidida")
                continue

            # O motivo entra na lista venha ele de onde vier.
            #
            # Isto so olhava `refused_upfront`, e um item que falhou NO
            # MEIO da aplicacao (erro de escrita, por exemplo) saia com
            # a lista vazia: a resposta virava "Nada entrou: ", com dois
            # pontos e nada depois, e o Age nao tinha o que dizer a
            # pessoa. Foi exatamente o que apareceu no primeiro teste de
            # ponta a ponta desta rota.
            recusados.extend(motivo for _, motivo in resultado.failed)
            total += len(resultado.applied)

        return {
            "applied": total,
            "items": nomes[:20],
            "refused": recusados[:10],
            "message": _mensagem_do_apply(total, recusados),
        }


def _mensagem_do_apply(total: int, recusados: list[str]) -> str:
    """O que o Age vai dizer depois de confirmar pela conversa.

    Funcao nomeada porque a versao inline tinha um buraco que so
    apareceu no primeiro teste de ponta a ponta desta rota: com zero
    aplicados e `recusados` vazio, a mensagem saia "Nada entrou: ", com
    dois pontos e nada depois, e o Age nao tinha o que contar.

    Acontecia porque os motivos so eram coletados em recusa de pre-voo;
    um item que falhasse NO MEIO da aplicacao nao deixava rastro aqui.
    A coleta foi corrigida, e esta funcao garante que mesmo um caso nao
    previsto diga alguma coisa.
    """
    if total:
        return f"{total} item(ns) entraram na agenda."
    if recusados:
        return "Nada entrou: " + "; ".join(recusados[:3])
    return "Nada entrou, e o servidor nao disse por que."
