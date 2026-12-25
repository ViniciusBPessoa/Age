"""Montar e acompanhar um plano de estudo (§5.5)."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.erros import NaoEncontrado, PedidoInvalido
from app.domain.nomes import chave
from app.domain.planner import (
    PlannedSession,
    SessionKind,
    StudyPlan,
    Topic,
    build_study_plan,
    describe_shortfall,
)
from app.ports.calendar import BlocoDeEstudo
from app.repositories import study as repo
from app.repositories.plans import load_plan
from app.repositories.study import (
    ajustes_de_estimativa,
    learned_preferences,
    link_sessions_to_events,
    list_subjects,
    mark_session,
    persist_study_plan,
    save_learned_preference,
    subject_progress,
)
from app.services import provas
from app.services.calendar_access import MAX_WINDOW, load_policy, read_busy

# Leituras e registros sem regra própria: a rota os usa como estão.
__all__ = [
    "criar_assunto",
    "learned_preferences",
    "list_subjects",
    "mark_session",
    "montar_plano",
    "pending_sessions",
    "save_learned_preference",
    "subject_progress",
]

log = logging.getLogger("core-api.study")


async def pending_sessions(
    db: AsyncSession, user_id: UUID, *, limit: int = 20
) -> list[dict]:
    """O que já passou, contado a partir de agora, e ninguém marcou."""
    return await repo.pending_sessions(
        db, user_id, agora=datetime.now(UTC), limit=limit
    )


async def montar_plano(
    db: AsyncSession,
    user_id: UUID,
    *,
    subject: str,
    topics: list[dict],
    deadline: str | None,
    start_from: str | None,
    include_reviews: bool,
) -> dict:
    """Monta o plano, sem gravar. Serve à tela e à conversa."""
    policy = await load_policy(db, user_id)
    tz = policy.tz

    def parse(value: str | None) -> datetime | None:
        if not value:
            return None
        moment = datetime.fromisoformat(value)
        return moment if moment.tzinfo else moment.replace(tzinfo=tz)

    # Prova cadastrada é prazo: quem pede "me ajuda com Cálculo" não
    # precisa repetir a data (§5.11).
    marcadas = await provas.listar(db, user_id)
    prova = provas.da_materia(marcadas, subject)
    deadline_at = parse(deadline) or (prova.inicio if prova else None)
    window_start = parse(start_from) or datetime.now(UTC)

    # Janela: até o prazo, ou 30 dias se não houver. Trinta porque é o
    # horizonte em que um plano de estudo ainda faz sentido — além
    # disso a agenda muda demais.
    if deadline_at is not None:
        # Prazo distante planeja os primeiros 90 dias. Antes, a leitura da
        # agenda recusava a janela e a pessoa via um erro 500.
        window_end = min(deadline_at, window_start + MAX_WINDOW)
    else:
        window_end = window_start + timedelta(days=30)

    if window_end <= window_start:
        return {
            "error": "o prazo já passou",
            "fits": False,
            "sessions": [],
        }

    # O tempo real das sessões anteriores do assunto corrige o palpite
    # novo (§5.9.8): o do próprio tópico, ou a média dos outros.
    ajustes = await ajustes_de_estimativa(db, user_id, subject)
    domain_topics = [
        Topic(
            name=t["name"],
            estimated=timedelta(
                minutes=_ajustado(int(t["estimated_min"]), t["name"], ajustes)
            ),
            order=index,
            prerequisites=tuple(t.get("prerequisites") or ()),
        )
        for index, t in enumerate(topics)
    ]
    pedidos = {t["name"]: int(t["estimated_min"]) for t in topics}
    por_nome = {t.name: t for t in domain_topics}

    def bloco(s: PlannedSession) -> dict:
        topico = por_nome[s.topic_name]
        return BlocoDeEstudo(
            assunto=plan.subject,
            topico=topico.name,
            estimado_min=pedidos[topico.name],
            ordem=topico.order,
            prerequisitos=topico.prerequisites,
            prazo=deadline_at,
            tipo=s.kind.value,
            parte=s.part,
            de_partes=s.of_parts,
            ajuste=round(
                topico.estimated / timedelta(minutes=pedidos[topico.name]), 4
            ),
        ).para_json()

    busy = await read_busy(db, user_id, window_start, window_end)

    # Preferências aprendidas sobrepõem a política base: "nada antes
    # das 10h" dito numa conversa vale aqui (§5.9.7).
    learned = await learned_preferences(db, user_id)
    policy = _apply_learned(policy, learned)

    plan = build_study_plan(
        subject=subject,
        topics=domain_topics,
        busy=busy,
        window_start=window_start,
        window_end=window_end,
        policy=policy,
        deadline=deadline_at,
        include_reviews=include_reviews,
    )

    days = {s.start.astimezone(tz).date() for s in plan.sessions}

    return {
        "subject": plan.subject,
        "fits": plan.fits,
        "sessions": [
            {
                "title": s.title(plan.subject),
                "topic": s.topic_name,
                "kind": s.kind.value,
                "start": s.start.isoformat(),
                "end": s.end.isoformat(),
                "duration_min": int(s.duration.total_seconds() // 60),
                "reason": _session_reason(s, plan),
                # Segue com a proposta: é o que vira sessão ao aprovar.
                "study": bloco(s),
            }
            for s in plan.sessions
        ],
        "total_hours": round(plan.total_scheduled.total_seconds() / 3600, 1),
        "estimated_hours": round(plan.total_estimated.total_seconds() / 3600, 1),
        "days_used": len(days),
        "slack_days": plan.slack_days,
        "unplaced": [
            {"topic": name, "minutes": int(d.total_seconds() // 60)}
            for name, d in plan.unplaced
        ],
        "shortfall": describe_shortfall(plan),
        "deadline": deadline_at.isoformat() if deadline_at else None,
        "deadline_from_exam": prova is not None and not deadline,
        # As outras provas no caminho, já na ordem em que pedem estudo.
        "exams_by_priority": [
            {
                "subject": p.prova.assunto,
                "start": p.prova.inicio.isoformat(),
                "why_this_position": p.motivo,
            }
            for p in marcadas[:5]
        ],
        "adjusted_topics": [
            {
                "topic": t.name,
                "estimated_min": pedidos[t.name],
                "calibrated_min": int(t.estimated.total_seconds() // 60),
            }
            for t in domain_topics
            if t.estimated != timedelta(minutes=pedidos[t.name])
        ],
    }


def _ajustado(estimado: int, topico: str, ajustes: dict[str, float]) -> int:
    if not ajustes:
        return estimado
    media = sum(ajustes.values()) / len(ajustes)
    fator = ajustes.get(chave(topico), media)
    return estimado if fator == 1 else max(15, round(estimado * fator))


def _session_reason(session, plan) -> str:
    """Justificativa que vai no cartão de aprovação (§5.7).

    Gerada aqui, a partir do cálculo real — não pelo modelo. Assim a
    explicação corresponde ao que de fato decidiu o horário.
    """
    parts = list(session.reasons)

    if session.kind.value == "review":
        return parts[0] if parts else "revisão espaçada para fixar"

    if session.of_parts > 1:
        parts.insert(0, f"parte {session.part} de {session.of_parts}")

    if not parts:
        return "horário livre antes do prazo"
    return ", ".join(parts)


def _apply_learned(policy, learned: dict):
    """Aplica preferências aprendidas sobre a política base."""
    from dataclasses import replace
    from datetime import time

    from app.domain.scheduler import DailyWindow

    if not learned:
        return policy

    updated = policy

    # "nada antes das 10h"
    floor = learned.get("no_study_before")
    if isinstance(floor, str):
        try:
            limit = time.fromisoformat(floor)
            new_hours = {}
            for weekday, windows in policy.working_hours.items():
                adjusted = []
                for w in windows:
                    start = max(w.start, limit)
                    if start < w.end:
                        adjusted.append(DailyWindow(start=start, end=w.end))
                if adjusted:
                    new_hours[weekday] = tuple(adjusted)
            updated = replace(updated, working_hours=new_hours)
        except ValueError:
            log.info("preferência 'no_study_before' inválida")

    # "nunca no fim de semana"
    if learned.get("no_weekend_study") is True:
        updated = replace(
            updated,
            working_hours={d: w for d, w in updated.working_hours.items() if d < 5},
        )

    # "sessões de no máximo N minutos"
    cap = learned.get("max_session_min")
    if isinstance(cap, int) and 15 <= cap <= 300:
        updated = replace(updated, session_max=timedelta(minutes=cap))

    return updated


async def criar_assunto(
    db: AsyncSession,
    user_id: UUID,
    *,
    subject: str,
    topics: list[dict],
    deadline: datetime | None,
    start_from: datetime | None,
    include_reviews: bool,
    syllabus: str | None,
    plan_id: UUID | None,
) -> dict:
    """Grava assunto, tópicos e sessões.

    Separado da simulação de propósito: prever é barato e não deixa
    rastro; materializar cria compromisso de acompanhamento.
    """
    if plan_id is not None and await load_plan(db, user_id, plan_id) is None:
        # A chave estrangeira não protege: o Postgres a confere por fora
        # do RLS, e o assunto ficava ligado ao plano de outra pessoa.
        raise NaoEncontrado("plan_not_found", "Plano não encontrado.")

    built = await montar_plano(
        db,
        user_id,
        subject=subject,
        topics=topics,
        deadline=deadline.isoformat() if deadline else None,
        start_from=start_from.isoformat() if start_from else None,
        include_reviews=include_reviews,
    )

    if built.get("error"):
        raise PedidoInvalido("cannot_plan", built["error"])

    # Reconstrói o StudyPlan de domínio a partir do resultado, para
    # reusar a mesma persistência que o chat usa.
    domain_topics = [
        Topic(
            name=t["name"],
            estimated=timedelta(minutes=t["estimated_min"]),
            order=index,
            prerequisites=tuple(t["prerequisites"]),
        )
        for index, t in enumerate(topics)
    ]

    plan = StudyPlan(
        subject=built["subject"],
        sessions=[
            PlannedSession(
                topic_name=s["topic"],
                kind=SessionKind(s["kind"]),
                start=datetime.fromisoformat(s["start"]),
                end=datetime.fromisoformat(s["end"]),
                part=s["study"]["parte"],
                of_parts=s["study"]["de_partes"],
            )
            for s in built["sessions"]
        ],
        unplaced=[
            (u["topic"], timedelta(minutes=u["minutes"])) for u in built["unplaced"]
        ],
        total_estimated=timedelta(minutes=sum(t["estimated_min"] for t in topics)),
        deadline=deadline,
    )

    subject_id = await persist_study_plan(
        db,
        user_id,
        plan,
        domain_topics,
        plan_id=plan_id,
        syllabus=syllabus,
    )

    if plan_id is not None:
        await link_sessions_to_events(db, user_id, plan_id)

    return {
        "subject_id": str(subject_id),
        "sessions_created": len(plan.sessions),
        "fits": built["fits"],
        "shortfall": built["shortfall"],
    }
