"""O estudo aprovado vira acompanhamento, e some se o plano é desfeito (§5.5).

Tudo na transação de quem chama. Ao contrário dos vínculos de
`aprovacao.py`, uma falha aqui derruba a aprovação: sessão que não foi
criada é estudo que não aparece em lugar nenhum, e ninguém ficaria sabendo.
"""

from __future__ import annotations

from collections import defaultdict
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.nomes import chave
from app.domain.plan_diff import DiffItem, Op, Plan, Target
from app.domain.plan_executor import ExecutionResult
from app.ports.calendar import BlocoDeEstudo
from app.repositories import sessoes_do_plano as repo


async def acompanhar(
    db: AsyncSession, user_id: UUID, plan: Plan, result: ExecutionResult
) -> None:
    """O que a aprovação acabou de aplicar, visto pelo estudo."""
    novos: dict[str, list[tuple[DiffItem, BlocoDeEstudo, str]]] = defaultdict(list)
    for feito in result.applied:
        if feito.target != Target.EVENT or not feito.applied_ref:
            continue
        item = plan.item(feito.item_id)
        evento = item.event_after if item else None
        if feito.op in (Op.MOVE, Op.UPDATE):
            await repo.seguir_evento(db, user_id, feito.applied_ref)
        elif feito.op == Op.CREATE and item and evento and evento.study:
            bloco = evento.study
            novos[chave(bloco.assunto)].append((item, bloco, feito.applied_ref))

    if novos:
        await repo.um_por_vez(db, user_id)
    for grupo in novos.values():
        await _criar(db, user_id, plan.id, grupo)


async def _criar(
    db: AsyncSession,
    user_id: UUID,
    plan_id: UUID,
    grupo: list[tuple[DiffItem, BlocoDeEstudo, str]],
) -> None:
    primeiro, bloco, _ = grupo[0]
    achado = await repo.achar_assunto(db, user_id, bloco.assunto)
    assunto = (
        achado.id if achado else await repo.criar_assunto(db, user_id, plan_id, bloco)
    )
    topicos = await repo.topicos(db, user_id, assunto)
    ja_havia = len(topicos)
    criados: list[UUID] = []

    for item, bloco, evento_ref in grupo:
        topico = topicos.get(chave(bloco.topico))
        if topico is None:
            topico = await repo.criar_topico(
                db, user_id, assunto, ja_havia + bloco.ordem, bloco
            )
            topicos[chave(bloco.topico)] = topico
            criados.append(topico)
        evento = item.event_after
        assert evento is not None
        await repo.criar_sessao(
            db,
            user_id,
            topico=topico,
            item=item.id,
            evento=evento_ref,
            inicio=evento.start,
            fim=evento.end,
            bloco=bloco,
        )

    await repo.atualizar_assunto(db, user_id, assunto, bloco.prazo)
    await repo.anotar(
        db,
        user_id,
        primeiro.id,
        {
            "_kind": "study",
            "assunto": assunto,
            "criou": achado is None,
            "topicos": [str(t) for t in criados],
            "prazo_antes": achado.deadline.isoformat()
            if achado and achado.deadline
            else None,
            "prazo_depois": bloco.prazo.isoformat() if bloco.prazo else None,
        },
    )


async def seguir_evento(db: AsyncSession, user_id: UUID, evento: str) -> None:
    """A pessoa (ou o desfazer) mudou o horário do bloco."""
    await repo.seguir_evento(db, user_id, evento)


async def desfazer(db: AsyncSession, user_id: UUID, plan_id: UUID) -> None:
    """Depois que os eventos saíram, e antes de fechar o desfazer."""
    mexidos = await repo.apagar_sessoes(db, user_id, plan_id)
    for nota in await repo.notas(db, user_id, plan_id):
        await repo.desfazer_assunto(db, user_id, mexidos, nota)
