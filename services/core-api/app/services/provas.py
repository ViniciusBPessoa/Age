"""Provas: matéria, data e peso (§5.11)."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Row
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.erros import NaoEncontrado, PedidoInvalido
from app.domain.nomes import chave
from app.domain.plan_diff import Op, Plan
from app.domain.plan_executor import ExecutionResult
from app.domain.provas import ProvaMarcada, ProvaNaOrdem, em_ordem
from app.ports.calendar import Prova
from app.repositories import provas as repo
from app.services import calendar
from app.services.calendar_access import load_policy

__all__ = ["ProvaNaOrdem"]


def titulo_de(assunto: str) -> str:
    return f"Prova de {assunto}"


async def listar(db: AsyncSession, user_id: UUID) -> list[ProvaNaOrdem]:
    """As que ainda vêm, na ordem em que pedem estudo."""
    linhas = await repo.listar(db, user_id)
    if not linhas:
        return []
    estudo = {
        chave(r.name): (int(r.estimado), int(r.feito))
        for r in await repo.estudo_por_materia(db, user_id)
    }
    policy = await load_policy(db, user_id)
    return em_ordem(
        [_marcada(r, *estudo.get(chave(r.subject), (0, 0))) for r in linhas],
        datetime.now(policy.tz),
    )


def _marcada(r: Row, estimado: int = 0, feito: int = 0) -> ProvaMarcada:
    return ProvaMarcada(
        id=r.id,
        evento=r.evento,
        assunto=r.subject,
        titulo=r.title,
        inicio=r.start_at,
        fim=r.end_at,
        dia_inteiro=r.all_day,
        peso=float(r.weight) if r.weight is not None else None,
        local=r.location,
        estimado_min=estimado,
        estudado_min=feito,
    )


async def _na_ordem(db: AsyncSession, user_id: UUID, prova: UUID) -> ProvaNaOrdem:
    achada = next((p for p in await listar(db, user_id) if p.prova.id == prova), None)
    if achada is None:
        # `raise` desfaz o que acabou de ser gravado.
        raise PedidoInvalido("exam_in_the_past", "A prova precisa ser no futuro.")
    return achada


def _nao_achei() -> NaoEncontrado:
    return NaoEncontrado("exam_not_found", "Essa prova não está na sua agenda.")


async def criar(
    db: AsyncSession,
    user_id: UUID,
    *,
    subject: str,
    start: datetime,
    end: datetime,
    all_day: bool,
    weight: float | None,
    location: str | None,
) -> ProvaNaOrdem:
    evento = await calendar.criar_evento(
        db,
        user_id,
        title=titulo_de(subject),
        start=start,
        end=end,
        all_day=all_day,
        location=location,
        flexibility="fixed",
    )
    prova = await repo.criar(db, user_id, evento.id or "", subject, weight)
    return await _na_ordem(db, user_id, prova)


async def editar(
    db: AsyncSession, user_id: UUID, prova: UUID, mudancas: dict[str, Any]
) -> ProvaNaOrdem:
    atual = await repo.uma(db, user_id, prova)
    if atual is None:
        raise _nao_achei()

    assunto = mudancas.get("subject", atual.subject)
    peso = mudancas["weight"] if "weight" in mudancas else atual.weight
    await repo.editar(db, user_id, prova, assunto, peso)

    no_evento: dict[str, Any] = {
        k: mudancas[k] for k in ("start", "end", "all_day", "location") if k in mudancas
    }
    # Título escrito à mão fica como a pessoa deixou.
    if atual.title == titulo_de(atual.subject) and assunto != atual.subject:
        no_evento["title"] = titulo_de(assunto)
    if no_evento:
        await calendar.editar_evento(db, user_id, atual.evento, no_evento)
    return await _na_ordem(db, user_id, prova)


async def apagar(db: AsyncSession, user_id: UUID, prova: UUID) -> None:
    """Sai da agenda, e a prova some junto: ela é aquele compromisso."""
    atual = await repo.uma(db, user_id, prova)
    if atual is None:
        raise _nao_achei()
    await calendar.apagar_evento(db, user_id, atual.evento)


async def acompanhar(
    db: AsyncSession, user_id: UUID, plan: Plan, result: ExecutionResult
) -> None:
    """A proposta aprovada tinha uma prova. Desfazer tira o compromisso, e
    com ele a prova."""
    for feito in result.applied:
        item = plan.item(feito.item_id)
        evento = item.event_after if item else None
        if feito.op != Op.CREATE or evento is None or not feito.applied_ref:
            continue
        if isinstance(evento.exam, Prova):
            await repo.criar(
                db,
                user_id,
                feito.applied_ref,
                evento.exam.assunto,
                evento.exam.peso,
            )


def da_materia(
    provas: list[ProvaNaOrdem], assunto: str
) -> ProvaMarcada | None:
    """A próxima prova de um assunto."""
    alvo = chave(assunto)
    minhas = [p.prova for p in provas if chave(p.prova.assunto) == alvo]
    return min(minhas, key=lambda p: p.inicio, default=None)
