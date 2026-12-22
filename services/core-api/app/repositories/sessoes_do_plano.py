"""Assunto, tópicos e sessões que nascem da aprovação de um plano (§5.5)."""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Row, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.estudo_antigo import ItemAntigo
from app.domain.nomes import chave
from app.ports.calendar import BlocoDeEstudo
from app.repositories.resultado import linhas_afetadas
from app.repositories.study import concluir_topico, de_pe


async def um_por_vez(db: AsyncSession, user_id: UUID) -> None:
    """Duas aprovações juntas criariam duas vezes o mesmo assunto.

    `NO KEY`: a trava comum esperaria pelos eventos que a outra aprovação
    acabou de gravar, e uma esperaria pela outra para sempre.
    """
    await db.execute(
        text("SELECT 1 FROM core.users WHERE id = :uid FOR NO KEY UPDATE"),
        {"uid": str(user_id)},
    )


# ---------------------------------------------------------------
# Criar
# ---------------------------------------------------------------
async def achar_assunto(db: AsyncSession, user_id: UUID, nome: str) -> Row | None:
    """`(id, deadline)`. Com mais de um, o que está em andamento e é novo."""
    rows = await db.execute(
        text(
            """
            SELECT id, deadline, name FROM core.study_subjects
            WHERE user_id = :uid
            ORDER BY (status = 'active') DESC, created_at DESC, id
            """
        ),
        {"uid": str(user_id)},
    )
    return next((r for r in rows.all() if chave(r.name) == chave(nome)), None)


async def criar_assunto(
    db: AsyncSession, user_id: UUID, plan_id: UUID, bloco: BlocoDeEstudo
) -> UUID:
    return (
        await db.execute(
            text(
                "INSERT INTO core.study_subjects (user_id, name, deadline, plan_id) "
                "VALUES (:uid, :nome, :prazo, :pid) RETURNING id"
            ),
            {
                "uid": str(user_id),
                "nome": bloco.assunto,
                "prazo": bloco.prazo,
                "pid": str(plan_id),
            },
        )
    ).scalar_one()


async def atualizar_assunto(
    db: AsyncSession, user_id: UUID, assunto: UUID, prazo: datetime | None
) -> None:
    """Reabre, adota o prazo novo e refaz o total pelos tópicos que tem."""
    await db.execute(
        text(
            """
            UPDATE core.study_subjects a
            SET status = 'active',
                deadline = COALESCE(CAST(:prazo AS timestamptz), a.deadline),
                total_estimated_min = (
                    SELECT sum(t.estimated_min) FROM core.study_topics t
                    WHERE t.subject_id = a.id)
            WHERE a.id = :id AND a.user_id = :uid
            """
        ),
        {"id": str(assunto), "uid": str(user_id), "prazo": prazo},
    )


async def topicos(db: AsyncSession, user_id: UUID, assunto: UUID) -> dict[str, UUID]:
    rows = await db.execute(
        text(
            "SELECT name, id FROM core.study_topics "
            "WHERE subject_id = :aid AND user_id = :uid ORDER BY order_index DESC"
        ),
        {"aid": str(assunto), "uid": str(user_id)},
    )
    return {chave(r.name): r.id for r in rows.all()}


async def criar_topico(
    db: AsyncSession, user_id: UUID, assunto: UUID, ordem: int, bloco: BlocoDeEstudo
) -> UUID:
    return (
        await db.execute(
            text(
                """
                INSERT INTO core.study_topics
                  (user_id, subject_id, name, estimated_min, order_index,
                   prerequisites)
                VALUES (:uid, :aid, :nome, :min, :ordem, CAST(:antes AS json))
                RETURNING id
                """
            ),
            {
                "uid": str(user_id),
                "aid": str(assunto),
                "nome": bloco.topico,
                "min": bloco.estimado_min,
                "ordem": ordem,
                "antes": json.dumps(list(bloco.prerequisitos), ensure_ascii=False),
            },
        )
    ).scalar_one()


async def criar_sessao(
    db: AsyncSession,
    user_id: UUID,
    *,
    topico: UUID,
    item: UUID,
    evento: str,
    inicio: datetime,
    fim: datetime,
    bloco: BlocoDeEstudo,
) -> None:
    """Se a sessão já existia sem evento nesse horário, é ela que se liga."""
    p = {
        "uid": str(user_id),
        "tid": str(topico),
        "item": str(item),
        "evento": evento,
        "inicio": inicio,
        "fim": fim,
        "tipo": bloco.tipo,
        "parte": bloco.parte,
        "de": bloco.de_partes,
    }
    ligada = await db.execute(
        text(
            """
            UPDATE core.study_sessions
            SET event_ref = :evento, plan_item_id = :item
            WHERE id = (SELECT id FROM core.study_sessions
                        WHERE user_id = :uid AND topic_id = :tid
                          AND event_ref IS NULL AND status = 'planned'
                          AND scheduled_start = :inicio AND scheduled_end = :fim
                        LIMIT 1)
            """
        ),
        p,
    )
    if linhas_afetadas(ligada):
        return
    await db.execute(
        text(
            """
            INSERT INTO core.study_sessions
              (user_id, topic_id, plan_item_id, event_ref, scheduled_start,
               scheduled_end, kind, part, of_parts)
            VALUES (:uid, :tid, :item, :evento, :inicio, :fim, :tipo, :parte, :de)
            """
        ),
        p,
    )
    if bloco.tipo == "study":
        await reabrir_topico(db, user_id, topico)


async def reabrir_topico(db: AsyncSession, user_id: UUID, topico: UUID) -> None:
    await db.execute(
        text(
            "UPDATE core.study_topics SET status = 'pending', completed_at = NULL "
            "WHERE id = :tid AND user_id = :uid AND status = 'completed'"
        ),
        {"tid": str(topico), "uid": str(user_id)},
    )


# ---------------------------------------------------------------
# Desfazer
# ---------------------------------------------------------------
async def anotar(
    db: AsyncSession, user_id: UUID, item: UUID, nota: dict[str, Any]
) -> None:
    """O que a aprovação mudou no estudo, junto do desfazer do plano."""
    await db.execute(
        text(
            "UPDATE core.plan_undo_log SET snapshot = CAST(:nota AS json) "
            "WHERE item_id = :item AND user_id = :uid AND undone_at IS NULL"
        ),
        {
            "nota": json.dumps(nota, default=str),
            "item": str(item),
            "uid": str(user_id),
        },
    )


async def apagar_sessoes(
    db: AsyncSession, user_id: UUID, plan_id: UUID
) -> Sequence[UUID]:
    """As que o plano criou e saíram da agenda. Devolve os tópicos mexidos.

    Fica a que já virou fato: concluída, pulada, ou com foco registrado.
    """
    rows = await db.execute(
        text(
            f"""
            DELETE FROM core.study_sessions s
            USING core.plan_items i
            WHERE i.id = s.plan_item_id AND i.plan_id = :pid
              AND s.user_id = :uid AND s.status = 'planned'
              AND NOT {de_pe("s")}
              AND NOT EXISTS (
                  SELECT 1 FROM core.focus_sessions f
                  WHERE f.user_id = :uid AND f.item_kind = 'sessao_estudo'
                    AND f.item_id = s.id::text)
            RETURNING s.topic_id
            """
        ),
        {"pid": str(plan_id), "uid": str(user_id)},
    )
    return list(set(rows.scalars().all()))


async def desfazer_assunto(
    db: AsyncSession, user_id: UUID, mexidos: Sequence[UUID], nota: dict[str, Any]
) -> None:
    """Tira o que ficou sem sessão, e devolve o prazo que o assunto tinha."""
    p = {
        "uid": str(user_id),
        "aid": nota["assunto"],
        "criados": nota["topicos"],
        "antes": _momento(nota["prazo_antes"]),
        "depois": _momento(nota["prazo_depois"]),
    }
    await db.execute(
        text(
            """
            DELETE FROM core.study_topics t
            WHERE t.user_id = :uid AND t.subject_id = :aid
              AND t.id = ANY(CAST(:criados AS uuid[]))
              AND NOT EXISTS (SELECT 1 FROM core.study_sessions s
                              WHERE s.topic_id = t.id)
            """
        ),
        p,
    )
    if nota["criou"]:
        await db.execute(
            text(
                """
                DELETE FROM core.study_subjects a
                WHERE a.user_id = :uid AND a.id = :aid
                  AND NOT EXISTS (SELECT 1 FROM core.study_topics t
                                  WHERE t.subject_id = a.id)
                """
            ),
            p,
        )
    # Só se o prazo ainda é o deste plano: outro, aprovado depois, vale mais.
    await db.execute(
        text(
            """
            UPDATE core.study_subjects a
            SET deadline = CASE
                    WHEN a.deadline = CAST(:depois AS timestamptz)
                    THEN CAST(:antes AS timestamptz) ELSE a.deadline END,
                total_estimated_min = (
                    SELECT sum(t.estimated_min) FROM core.study_topics t
                    WHERE t.subject_id = a.id)
            WHERE a.id = :aid AND a.user_id = :uid
            """
        ),
        p,
    )
    for topico in mexidos:
        await concluir_topico(db, user_id, topico, so_se_estudado=True)


def _momento(valor: str | None) -> datetime | None:
    return datetime.fromisoformat(valor) if valor else None


async def notas(
    db: AsyncSession, user_id: UUID, plan_id: UUID
) -> Sequence[dict[str, Any]]:
    rows = await db.execute(
        text(
            "SELECT snapshot FROM core.plan_undo_log "
            "WHERE plan_id = :pid AND user_id = :uid AND undone_at IS NULL "
            "AND snapshot->>'_kind' = 'study'"
        ),
        {"pid": str(plan_id), "uid": str(user_id)},
    )
    return rows.scalars().all()


# ---------------------------------------------------------------
# O evento mudou de horário
# ---------------------------------------------------------------
async def seguir_evento(db: AsyncSession, user_id: UUID, evento: str) -> None:
    """A sessão a fazer vai junto. A já registrada é fato e fica onde está.

    Levar para a frente o bloco de uma sessão PULADA é tentar de novo: a
    falta continua contando (é o que mostra que o plano não está
    funcionando, §5.9.8), e nasce outra sessão para o horário novo.
    """
    p = {"uid": str(user_id), "ev": evento}
    foi = await db.execute(
        text(
            """
            UPDATE core.study_sessions s
            SET scheduled_start = e.start_at, scheduled_end = e.end_at
            FROM core.local_events e
            WHERE s.user_id = :uid AND s.event_ref = :ev AND s.status = 'planned'
              AND e.user_id = :uid AND e.id::text = :ev
            """
        ),
        p,
    )
    if linhas_afetadas(foi):
        return
    refeita = (
        await db.execute(
            text(
                """
                WITH pulada AS (
                    UPDATE core.study_sessions s SET event_ref = NULL
                    FROM core.local_events e
                    WHERE s.user_id = :uid AND s.event_ref = :ev
                      AND s.status = 'skipped'
                      AND e.user_id = :uid AND e.id::text = :ev
                      AND e.start_at > now() AND e.start_at > s.scheduled_start
                    RETURNING s.*, e.start_at, e.end_at)
                INSERT INTO core.study_sessions
                  (user_id, topic_id, plan_item_id, event_ref, scheduled_start,
                   scheduled_end, kind, part, of_parts)
                SELECT user_id, topic_id, plan_item_id, :ev, start_at, end_at,
                       kind, part, of_parts
                FROM pulada
                RETURNING topic_id
                """
            ),
            p,
        )
    ).scalar_one_or_none()
    if refeita is not None:
        await reabrir_topico(db, user_id, refeita)


# ---------------------------------------------------------------
# Planos aprovados antes de existir o vínculo
# ---------------------------------------------------------------
async def itens_antigos(
    db: AsyncSession, user_id: UUID, plan_id: UUID | None = None
) -> dict[UUID, list[ItemAntigo]]:
    """Eventos que a conversa criou, por plano aplicado, sem sessão ligada."""
    rows = await db.execute(
        text(
            """
            SELECT i.plan_id, i.id, i.applied_ref, i.after->>'title' AS titulo,
                   e.title, i.reason,
                   COALESCE(e.start_at, (i.after->>'start')::timestamptz) AS ini,
                   COALESCE(e.end_at, (i.after->>'end')::timestamptz) AS fim,
                   EXTRACT(EPOCH FROM (i.after->>'end')::timestamptz
                           - (i.after->>'start')::timestamptz)::integer / 60 AS mins,
                   i.status = 'applied' AND e.id IS NOT NULL AS vale
            FROM core.plan_items i
            JOIN core.plans p ON p.id = i.plan_id AND p.user_id = :uid
            LEFT JOIN core.local_events e
                   ON e.id::text = i.applied_ref AND e.user_id = :uid
                  AND e.deleted_at IS NULL
            WHERE i.user_id = :uid AND i.target = 'event' AND i.op = 'CREATE'
              AND p.status IN ('applied', 'partially_applied')
              AND (CAST(:pid AS uuid) IS NULL OR i.plan_id = CAST(:pid AS uuid))
              AND i.after->'study' IS NULL AND i.after->>'routine_id' IS NULL
              AND NOT EXISTS (
                  SELECT 1 FROM core.study_sessions s
                  WHERE s.user_id = :uid
                    AND (s.event_ref = i.applied_ref OR s.plan_item_id = i.id))
            ORDER BY p.created_at, i.plan_id, i.sequence
            """
        ),
        {"uid": str(user_id), "pid": str(plan_id) if plan_id else None},
    )
    planos: dict[UUID, list[ItemAntigo]] = {}
    for r in rows.all():
        planos.setdefault(r.plan_id, []).append(
            ItemAntigo(
                item=r.id,
                evento=r.applied_ref or "",
                titulo=r.titulo or "",
                titulo_atual=r.title if r.vale else r.titulo or "",
                motivo=r.reason,
                inicio=r.ini,
                fim=r.fim,
                minutos=r.mins,
                vale=r.vale,
            )
        )
    return planos
