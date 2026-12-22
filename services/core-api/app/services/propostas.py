"""Propostas esperando aprovação, vistas e decididas pela conversa.

O cartão da tela decide por plano. A conversa fala de período ("confirma
o de amanhã", "tira o que você propôs para sexta"), então aqui o alcance
é uma janela, e a decisão é a mesma de `aprovacao.py`.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.plan_executor import PlanExpired, RevalidationFailed
from app.repositories import propostas as repo
from app.services.aprovacao import (
    PlanoJaDecidido,
    PlanoNaoEncontrado,
    PropostaMudou,
    aprovar_plano,
)
from app.services.plan_store import promote_drafts


async def listar_pendentes(
    db: AsyncSession, user_id: UUID, start: datetime, end: datetime
) -> dict[str, Any]:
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

    Isto é SÓ leitura e deliberadamente separada de `/events`:
    misturar as duas fontes numa leitura só faria propostos contarem
    como ocupação e quebraria o agendamento (§5.3).
    """
    await promote_drafts(db, user_id)

    itens: list[dict] = []
    planos: set[UUID] = set()
    for item in await repo.pendentes(db, user_id):
        if item.target != "event":
            continue
        quando = _inicio(item)
        if quando is None or not start <= quando <= end:
            continue
        planos.add(item.plan_id)
        itens.append(
            {
                "title": item.payload.get("title"),
                "start": item.payload["start"],
                "end": item.payload.get("end"),
                "op": item.op,
            }
        )

    return {"count": len(itens), "plan_count": len(planos), "items": itens[:50]}


def _inicio(item: repo.ItemPendente) -> datetime | None:
    """O começo proposto, ou `None` para tarefa, remoção e data ilegível."""
    bruto = item.payload.get("start")
    if not bruto:
        return None
    try:
        # Vem com offset, e a janela também: comparar com data ingênua
        # levantaria TypeError.
        return datetime.fromisoformat(bruto)
    except ValueError:
        return None


async def descartar(
    db: AsyncSession, user_id: UUID, *, start: str, end: str, titulo: str | None
) -> dict[str, Any]:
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
    inicio = datetime.fromisoformat(start)
    fim = datetime.fromisoformat(end)
    filtro = (titulo or "").strip().lower()

    await promote_drafts(db, user_id)

    alvos: list[tuple[UUID, str]] = []
    for item in await repo.pendentes(db, user_id):
        quando = _inicio(item)
        if quando is None or not inicio <= quando <= fim:
            continue
        nome = item.payload.get("title") or ""
        if filtro and filtro not in nome.lower():
            continue
        alvos.append((item.id, nome))

    if not alvos:
        return {"discarded": 0, "items": []}

    await repo.rejeitar(db, user_id, [i for i, _ in alvos])
    await repo.encerrar_planos_sem_pendencia(db, user_id)
    return {"discarded": len(alvos), "items": [nome for _, nome in alvos[:20]]}


async def confirmar(
    db: AsyncSession,
    user_id: UUID,
    *,
    start: str | None,
    end: str | None,
    titulo: str | None,
    confirm_blocking: bool,
) -> dict[str, Any]:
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
    filtro = (titulo or "").strip().lower()

    await promote_drafts(db, user_id)

    # Agrupa por plano: `apply_plan` é por plano, e a janela de undo
    # também. Juntar itens de planos diferentes num pedido só mentiria
    # sobre atomicidade.
    por_plano: dict[UUID, list[UUID]] = {}
    nomes: list[str] = []
    for item in await repo.pendentes(db, user_id):
        # Item sem horário (tarefa, remoção) entra quando não há filtro
        # de janela: ele não tem como ser comparado a uma.
        if start and end:
            quando = _inicio(item)
            if (
                quando is None
                or quando < datetime.fromisoformat(start)
                or quando > datetime.fromisoformat(end)
            ):
                continue

        nome = item.payload.get("title") or ""
        if filtro and filtro not in nome.lower():
            continue

        por_plano.setdefault(item.plan_id, []).append(item.id)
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
                plan_id,
                item_ids=item_ids,
                confirm_blocking=confirm_blocking,
            )
        except (PlanExpired, RevalidationFailed) as exc:
            recusados.append(str(exc))
            continue
        except (PlanoNaoEncontrado, PlanoJaDecidido, PropostaMudou):
            # Decidida pelo cartão neste mesmo instante.
            recusados.append("essa proposta já tinha sido decidida")
            continue

        # O motivo entra na lista venha ele de onde vier: um item que
        # falhou NO MEIO da aplicação saía com a lista vazia, e a resposta
        # virava "Nada entrou: ", com dois pontos e nada depois.
        recusados.extend(motivo for _, motivo in resultado.failed)
        total += len(resultado.applied)

    return {
        "applied": total,
        "items": nomes[:20],
        "refused": recusados[:10],
        "message": mensagem_do_apply(total, recusados),
    }


def mensagem_do_apply(total: int, recusados: list[str]) -> str:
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
