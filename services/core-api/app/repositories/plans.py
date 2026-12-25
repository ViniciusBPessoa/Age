"""Planos, itens e registro de desfazer: SQL e formato gravado (§5.7)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict
from datetime import date, datetime, timedelta
from uuid import UUID

from sqlalchemy import Row, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.plan_diff import (
    Conflict,
    ConflictKind,
    DiffItem,
    ItemStatus,
    Op,
    Plan,
    PlanStatus,
    Target,
)
from app.domain.registro import Registro
from app.ports.calendar import BlocoDeEstudo, Event, Flexibility, Prova, Serie
from app.ports.tasks import Priority, Task, TaskStatus


# ---------------------------------------------------------------
# Persistência
# ---------------------------------------------------------------
def _payload_json(value: Event | Task | Registro | None) -> dict | None:
    """Serializa o lado `before`/`after`, que pode ser evento OU tarefa.

    A chave `_kind` é o discriminador na volta. Sem ela, um `Task` sem
    prazo e um `Event` malformado seriam indistinguíveis na leitura, e
    o item voltaria do banco com o tipo errado — exatamente o que a
    validação de `DiffItem.__post_init__` passou a recusar.
    """
    if value is None:
        return None
    if isinstance(value, Task):
        return _task_json(value)
    if isinstance(value, Registro):
        return {"_kind": "record", **asdict(value)}
    return _event_json(value)


def _task_json(task: Task) -> dict:
    return {
        "_kind": "task",
        "id": task.id,
        "list_id": task.list_id,
        "title": task.title,
        "notes": task.notes,
        "due_date": task.due_date.isoformat() if task.due_date else None,
        "due_at": task.due_at.isoformat() if task.due_at else None,
        "status": task.status.value,
        "completed_at": (task.completed_at.isoformat() if task.completed_at else None),
        "priority": task.priority.value if task.priority else None,
        "labels": list(task.labels),
        "parent_id": task.parent_id,
        "recurrence": task.recurrence,
        "estimated_min": task.estimated_min,
        "position": task.position,
        "source": task.source,
        "etag": task.etag,
        "dropped_fields": list(task.dropped_fields),
    }


def task_from_json(raw: dict) -> Task:
    estimated = raw.get("estimated_min")
    return Task(
        id=raw.get("id"),
        list_id=raw.get("list_id") or "",
        title=raw.get("title") or "(sem título)",
        notes=raw.get("notes"),
        due_date=(date.fromisoformat(raw["due_date"]) if raw.get("due_date") else None),
        due_at=(datetime.fromisoformat(raw["due_at"]) if raw.get("due_at") else None),
        status=TaskStatus(raw.get("status", "open")),
        completed_at=(
            datetime.fromisoformat(raw["completed_at"])
            if raw.get("completed_at")
            else None
        ),
        priority=Priority(raw["priority"]) if raw.get("priority") else None,
        labels=tuple(raw.get("labels") or ()),
        parent_id=raw.get("parent_id"),
        recurrence=raw.get("recurrence"),
        estimated=timedelta(minutes=estimated) if estimated else None,
        position=raw.get("position"),
        source=raw.get("source"),
        etag=raw.get("etag"),
        dropped_fields=tuple(raw.get("dropped_fields") or ()),
    )


def payload_from_json(raw: dict | None) -> Event | Task | Registro | None:
    if not raw:
        return None
    if raw.get("_kind") == "task":
        return task_from_json(raw)
    if raw.get("_kind") == "record":
        return Registro(
            tool=raw["tool"],
            title=raw["title"],
            args=raw.get("args") or {},
            anterior=raw.get("anterior"),
        )
    return _event_from_json(raw)


def _event_json(event: Event | None) -> dict | None:
    if event is None:
        return None
    return {
        "id": event.id,
        "calendar_id": event.calendar_id,
        "title": event.title,
        "start": event.start.isoformat(),
        "end": event.end.isoformat(),
        "all_day": event.all_day,
        "description": event.description,
        "location": event.location,
        "recurrence": event.recurrence,
        "recurring_event_id": event.recurring_event_id,
        "flexibility": event.flexibility.value,
        "etag": event.etag,
        "source": event.source,
        "routine_id": event.routine_id,
        "color": event.color,
        **({"study": event.study.para_json()} if event.study else {}),
        **({"exam": event.exam.para_json()} if event.exam else {}),
        **({"serie": event.serie.para_json()} if event.serie else {}),
    }


def _event_from_json(raw: dict | None) -> Event | None:
    if not raw:
        return None
    return Event(
        id=raw.get("id"),
        calendar_id=raw.get("calendar_id") or "",
        title=raw.get("title") or "(sem título)",
        start=datetime.fromisoformat(raw["start"]),
        end=datetime.fromisoformat(raw["end"]),
        all_day=raw.get("all_day", False),
        description=raw.get("description"),
        location=raw.get("location"),
        recurrence=raw.get("recurrence"),
        recurring_event_id=raw.get("recurring_event_id"),
        flexibility=Flexibility(raw.get("flexibility", "fixed")),
        etag=raw.get("etag"),
        source=raw.get("source"),
        routine_id=raw.get("routine_id"),
        color=raw.get("color"),
        study=BlocoDeEstudo.de_json(raw.get("study")),
        exam=Prova.de_json(raw.get("exam")),
        serie=Serie.de_json(raw.get("serie")),
    )


async def persist_plan(db: AsyncSession, plan: Plan) -> None:
    await db.execute(
        text(
            """
            INSERT INTO core.plans
              (id, user_id, conversation_id, status, summary,
               created_at, expires_at)
            VALUES (:id, :uid, :cid, :status, :summary, :created, :expires)
            """
        ),
        {
            "id": str(plan.id),
            "uid": str(plan.user_id),
            "cid": str(plan.conversation_id) if plan.conversation_id else None,
            "status": plan.status.value,
            "summary": plan.summary,
            "created": plan.created_at,
            "expires": plan.expires_at,
        },
    )

    for item in plan.items:
        await db.execute(
            text(
                """
                INSERT INTO core.plan_items
                  (id, user_id, plan_id, target, op, target_ref,
                   before, after, reason, confidence, conflicts, links,
                   sequence, status, reorder_ids, event_refs)
                VALUES (:id, :uid, :pid, :target, :op, :ref,
                        CAST(:before AS json), CAST(:after AS json),
                        :reason, :conf, CAST(:conflicts AS json),
                        CAST(:links AS json), :seq, :status,
                        CAST(:reorder AS json), CAST(:event_refs AS json))
                """
            ),
            {
                "id": str(item.id),
                "uid": str(plan.user_id),
                "pid": str(plan.id),
                "target": item.target.value,
                "op": item.op.value,
                "ref": item.target_ref,
                "before": _json(_payload_json(item.before)),
                "after": _json(_payload_json(item.after)),
                "reason": item.reason,
                "conf": item.confidence,
                "conflicts": _json(
                    [
                        {
                            "kind": c.kind.value,
                            "message": c.message,
                            "severity": c.severity,
                        }
                        for c in item.conflicts
                    ]
                ),
                "links": _json([str(x) for x in item.links]),
                "seq": item.sequence,
                "status": item.status.value,
                "reorder": _json(list(item.reorder_ids)),
                # Lista de pares, não de ids: `(kind, id)`, porque o id
                # sozinho não diz em qual das duas tabelas de evento
                # procurar (ver a migração 0011).
                "event_refs": _json([[kind, ref] for kind, ref in item.event_refs]),
            },
        )


def _json(value) -> str | None:
    import json

    return json.dumps(value, ensure_ascii=False) if value is not None else None


async def load_plan(
    db: AsyncSession, user_id: UUID, plan_id: UUID, *, travar: bool = False
) -> Plan | None:
    """Carrega um plano do usuário.

    `travar=True` segura as linhas até o fim da transação: quem decide o
    plano (aplicar, rejeitar) precisa que ninguém decida ao mesmo tempo.
    """
    trava = "FOR UPDATE" if travar else ""
    row = (
        await db.execute(
            text(
                f"""
                SELECT conversation_id, origin_note, status, summary,
                       created_at, expires_at
                FROM core.plans WHERE id = :pid AND user_id = :uid
                {trava}
                """
            ),
            {"pid": str(plan_id), "uid": str(user_id)},
        )
    ).first()

    if row is None:
        return None

    plan = Plan(
        id=plan_id,
        user_id=user_id,
        conversation_id=row[0],
        origin_note=row[1],
        status=PlanStatus(row[2]),
        summary=row[3] or "",
        created_at=row[4],
        expires_at=row[5],
    )

    items = await db.execute(
        text(
            f"""
            SELECT id, target, op, target_ref, before, after, reason,
                   confidence, conflicts, links, sequence, status,
                   reorder_ids, event_refs
            FROM core.plan_items
            WHERE plan_id = :pid AND user_id = :uid
            ORDER BY sequence
            {trava}
            """
        ),
        {"pid": str(plan_id), "uid": str(user_id)},
    )

    for r in items.all():
        plan.items.append(
            DiffItem(
                id=r[0],
                target=Target(r[1]),
                op=Op(r[2]),
                target_ref=r[3],
                before=payload_from_json(r[4]),
                after=payload_from_json(r[5]),
                reason=r[6],
                confidence=r[7] or 1.0,
                conflicts=tuple(
                    Conflict(
                        kind=ConflictKind(c["kind"]),
                        message=c["message"],
                        severity=c.get("severity", "warning"),
                    )
                    for c in (r[8] or [])
                ),
                links=tuple(UUID(x) for x in (r[9] or [])),
                sequence=r[10],
                status=ItemStatus(r[11]),
                reorder_ids=tuple(r[12] or ()),
                event_refs=tuple((par[0], par[1]) for par in (r[13] or ())),
            )
        )

    return plan


async def mark_applied(db: AsyncSession, user_id: UUID, plan_id: UUID, result) -> None:
    await db.execute(
        text(
            """
            UPDATE core.plans
            SET status = :status, applied_at = now()
            WHERE id = :pid AND user_id = :uid
            """
        ),
        {
            "pid": str(plan_id),
            "uid": str(user_id),
            "status": result.status.value,
        },
    )

    for record in result.applied:
        await db.execute(
            text(
                """
                UPDATE core.plan_items
                SET status = 'applied', applied_ref = :ref, applied_at = now()
                WHERE id = :iid AND user_id = :uid
                """
            ),
            {
                "iid": str(record.item_id),
                "uid": str(user_id),
                "ref": record.applied_ref,
            },
        )

    for item_id, error in result.failed:
        await db.execute(
            text(
                """
                UPDATE core.plan_items
                SET status = 'failed', error = :err
                WHERE id = :iid AND user_id = :uid
                """
            ),
            {"iid": str(item_id), "uid": str(user_id), "err": error[:500]},
        )


async def mark_rejected(db: AsyncSession, user_id: UUID, plan_id: UUID) -> None:
    await db.execute(
        text(
            # Só o que ainda espera decisão: rejeitar depois de aplicar
            # marcava como rejeitado um plano que já está na agenda.
            "UPDATE core.plans SET status = 'rejected' "
            "WHERE id = :pid AND user_id = :uid AND status = 'proposed'"
        ),
        {"pid": str(plan_id), "uid": str(user_id)},
    )
    await db.execute(
        text(
            "UPDATE core.plan_items SET status = 'rejected' "
            "WHERE plan_id = :pid AND user_id = :uid AND status = 'pending' "
            "AND EXISTS (SELECT 1 FROM core.plans p WHERE p.id = :pid "
            "AND p.user_id = :uid AND p.status = 'rejected')"
        ),
        {"pid": str(plan_id), "uid": str(user_id)},
    )


async def record_undo_log(
    db: AsyncSession, user_id: UUID, plan_id: UUID, result
) -> None:
    """Snapshot do estado anterior, para o undo de 7 dias (§5.8)."""
    for record in result.applied:
        await db.execute(
            text(
                """
                INSERT INTO core.plan_undo_log
                  (user_id, plan_id, item_id, op, snapshot, applied_ref,
                   target)
                VALUES (:uid, :pid, :iid, :op, CAST(:snap AS json), :ref,
                        :target)
                """
            ),
            {
                "uid": str(user_id),
                "pid": str(plan_id),
                "iid": str(record.item_id),
                "op": record.op.value,
                "snap": _json(_payload_json(record.snapshot_before)),
                "ref": record.applied_ref,
                "target": record.target.value,
            },
        )


# ---------------------------------------------------------------
# Rascunhos do worker (`ai.plan_drafts`)
# ---------------------------------------------------------------
async def rascunhos_pendentes(db: AsyncSession, user_id: UUID) -> Sequence[Row]:
    rows = await db.execute(
        text(
            """
            SELECT id, turn_id, conversation_id, summary, items
            FROM ai.plan_drafts
            WHERE user_id = :uid AND promoted = false
            ORDER BY created_at
            FOR UPDATE SKIP LOCKED
            """
        ),
        {"uid": str(user_id)},
    )
    return rows.all()


async def encerrar_rascunho(
    db: AsyncSession, user_id: UUID, draft_id: UUID, plan_id: UUID | None = None
) -> None:
    """Sem `plan_id`, o rascunho não virou plano e não volta à fila."""
    await db.execute(
        text(
            """
            UPDATE ai.plan_drafts
            SET promoted = true, promoted_plan_id = :pid
            WHERE id = :did AND user_id = :uid
            """
        ),
        {
            "did": str(draft_id),
            "pid": str(plan_id) if plan_id else None,
            "uid": str(user_id),
        },
    )


# ---------------------------------------------------------------
# Revisão: listar, descartar e remarcar itens, desfazer
# ---------------------------------------------------------------
_FILTROS = {
    "proposed": "AND status = 'proposed'",
    "applied": "AND status IN ('applied','partially_applied')",
    "all": "",
}


async def ids_dos_planos(
    db: AsyncSession, user_id: UUID, filtro: str, limite: int
) -> list[UUID]:
    rows = await db.execute(
        text(
            f"""
            SELECT id FROM core.plans
            WHERE user_id = :uid {_FILTROS[filtro]}
            ORDER BY created_at DESC
            LIMIT :lim
            """
        ),
        {"uid": str(user_id), "lim": limite},
    )
    return [row[0] for row in rows.all()]


async def descartar_item(db: AsyncSession, user_id: UUID, item_id: UUID) -> bool:
    """`False` se o item não existe ou já foi decidido."""
    row = await db.execute(
        text(
            """
            UPDATE core.plan_items SET status = 'rejected'
            WHERE id = :iid AND user_id = :uid AND status = 'pending'
            RETURNING plan_id
            """
        ),
        {"iid": str(item_id), "uid": str(user_id)},
    )
    plan_id = row.scalar_one_or_none()
    if plan_id is None:
        return False

    # Plano sem nenhum item pendente não deve continuar `proposed`:
    # ficaria para sempre na lista de pendências e no contador da
    # agenda, pedindo uma aprovação que não tem mais o que aprovar.
    restantes = await db.execute(
        text(
            "SELECT count(*) FROM core.plan_items "
            "WHERE plan_id = :pid AND user_id = :uid AND status = 'pending'"
        ),
        {"pid": str(plan_id), "uid": str(user_id)},
    )
    if restantes.scalar_one() == 0:
        await db.execute(
            text(
                "UPDATE core.plans SET status = 'rejected' "
                "WHERE id = :pid AND user_id = :uid AND status = 'proposed'"
            ),
            {"pid": str(plan_id), "uid": str(user_id)},
        )
    return True


async def remarcar_item(
    db: AsyncSession, user_id: UUID, item_id: UUID, start: datetime, end: datetime
) -> bool:
    """`False` se o item não existe ou já foi decidido."""
    row = await db.execute(
        text(
            """
            UPDATE core.plan_items
            -- `CAST(... AS text)` e não `:start::text`: o `::` do cast
            -- colide com o marcador de parâmetro do SQLAlchemy, e o
            -- Postgres recebe a query com um `:` solto.
            SET after = jsonb_set(
                    jsonb_set(
                        CAST(after AS jsonb), '{start}',
                        to_jsonb(CAST(:start AS text))
                    ),
                    '{end}', to_jsonb(CAST(:end AS text))
                )
            WHERE id = :iid AND user_id = :uid
              AND status = 'pending' AND target = 'event'
              AND after IS NOT NULL
              -- O dia de uma aula que se repete vem da regra dela.
              AND CAST(after AS jsonb)->>'recurrence' IS NULL
            RETURNING id
            """
        ),
        {
            "iid": str(item_id),
            "uid": str(user_id),
            "start": start.isoformat(),
            "end": end.isoformat(),
        },
    )
    return row.scalar_one_or_none() is not None


async def a_desfazer(db: AsyncSession, user_id: UUID, plan_id: UUID) -> Sequence[Row]:
    rows = await db.execute(
        text(
            """
            SELECT item_id, op, snapshot, applied_ref, target
            FROM core.plan_undo_log
            WHERE plan_id = :pid AND user_id = :uid AND undone_at IS NULL
            ORDER BY created_at DESC
            -- Dois cliques em desfazer: o segundo espera e não acha nada,
            -- em vez de apagar o que o primeiro acabou de restaurar.
            FOR UPDATE
            """
        ),
        {"pid": str(plan_id), "uid": str(user_id)},
    )
    return rows.all()


async def marcar_desfeito(db: AsyncSession, user_id: UUID, plan_id: UUID) -> None:
    await db.execute(
        text(
            """
            UPDATE core.plan_undo_log SET undone_at = now()
            WHERE plan_id = :pid AND user_id = :uid AND undone_at IS NULL
            """
        ),
        {"pid": str(plan_id), "uid": str(user_id)},
    )
