"""O estudo aprovado vira acompanhamento, e some se o plano é desfeito (§5.5).

Tudo na transação de quem chama. Ao contrário dos vínculos de
`aprovacao.py`, uma falha aqui derruba a aprovação: sessão que não foi
criada é estudo que não aparece em lugar nenhum, e ninguém ficaria sabendo.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.estudo_antigo import Convertivel, Duvida, analisar
from app.domain.nomes import chave
from app.domain.plan_diff import Op, Plan, Target
from app.domain.plan_executor import ExecutionResult
from app.ports.calendar import BlocoDeEstudo
from app.repositories import sessoes_do_plano as repo


@dataclass(frozen=True)
class Bloco:
    """Um evento da agenda que é sessão de estudo."""

    item: UUID
    evento: str
    inicio: datetime
    fim: datetime
    estudo: BlocoDeEstudo


async def acompanhar(
    db: AsyncSession, user_id: UUID, plan: Plan, result: ExecutionResult
) -> None:
    """O que a aprovação acabou de aplicar, visto pelo estudo."""
    novos: list[Bloco] = []
    for feito in result.applied:
        if feito.target != Target.EVENT or not feito.applied_ref:
            continue
        item = plan.item(feito.item_id)
        evento = item.event_after if item else None
        if feito.op in (Op.MOVE, Op.UPDATE):
            await repo.seguir_evento(db, user_id, feito.applied_ref)
        elif feito.op == Op.CREATE and item and evento and evento.study:
            novos.append(
                Bloco(
                    item=item.id,
                    evento=feito.applied_ref,
                    inicio=evento.start,
                    fim=evento.end,
                    estudo=evento.study,
                )
            )
    await _criar(db, user_id, plan.id, novos)


async def _criar(
    db: AsyncSession, user_id: UUID, plan_id: UUID, blocos: Sequence[Bloco]
) -> None:
    por_assunto: dict[str, list[Bloco]] = defaultdict(list)
    for b in blocos:
        por_assunto[chave(b.estudo.assunto)].append(b)
    if por_assunto:
        await repo.um_por_vez(db, user_id)
    for grupo in por_assunto.values():
        await _criar_no_assunto(db, user_id, plan_id, grupo)


async def _criar_no_assunto(
    db: AsyncSession, user_id: UUID, plan_id: UUID, grupo: Sequence[Bloco]
) -> None:
    bloco = grupo[0].estudo
    achado = await repo.achar_assunto(db, user_id, bloco.assunto)
    assunto = (
        achado.id if achado else await repo.criar_assunto(db, user_id, plan_id, bloco)
    )
    topicos = await repo.topicos(db, user_id, assunto)
    ja_havia = len(topicos)
    criados: list[UUID] = []

    for b in grupo:
        bloco = b.estudo
        topico = topicos.get(chave(bloco.topico))
        if topico is None:
            topico = await repo.criar_topico(
                db, user_id, assunto, ja_havia + bloco.ordem, bloco
            )
            topicos[chave(bloco.topico)] = topico
            criados.append(topico)
        await repo.criar_sessao(
            db,
            user_id,
            topico=topico,
            item=b.item,
            evento=b.evento,
            inicio=b.inicio,
            fim=b.fim,
            bloco=bloco,
        )

    await repo.atualizar_assunto(db, user_id, assunto, bloco.prazo)
    await repo.anotar(
        db,
        user_id,
        grupo[0].item,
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


# ---------------------------------------------------------------
# Planos aprovados antes de existir o vínculo
# ---------------------------------------------------------------
async def antigos(
    db: AsyncSession, user_id: UUID
) -> dict[UUID, tuple[list[Convertivel], list[Duvida]]]:
    """Por plano aplicado, o que era estudo e o que ficou em dúvida."""
    return {
        plan_id: analise
        for plan_id, itens in (await repo.itens_antigos(db, user_id)).items()
        if any(i.vale for i in itens) and any(analise := analisar(itens))
    }


async def converter(db: AsyncSession, user_id: UUID, plan_id: UUID) -> int:
    """Só o que é certo. A dúvida fica como evento, como já estava."""
    itens = await repo.itens_antigos(db, user_id, plan_id)
    certos, _ = analisar(itens.get(plan_id, []))
    await _criar(
        db,
        user_id,
        plan_id,
        [
            Bloco(
                item=c.item.item,
                evento=c.item.evento,
                inicio=c.item.inicio,
                fim=c.item.fim,
                estudo=c.bloco,
            )
            for c in certos
        ],
    )
    return len(certos)
