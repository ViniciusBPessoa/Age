"""Quais blocos aprovados antes da §5.5 atual eram sessões de estudo.

O plano antigo só guardou o evento. O que resta dele é o título, que o
planejador monta de um jeito só, e o motivo, que ele também escreve
(`_session_reason`). O modelo escreve eventos com títulos parecidos, então
título sozinho não prova nada: sem o motivo do planejador, é dúvida.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from app.domain.nomes import chave
from app.domain.planner import PlannedSession, SessionKind
from app.ports.calendar import BlocoDeEstudo

_PARTE = re.compile(r"parte (\d+) de (\d+)(?:, .+)?")
_REVISAO = re.compile(r"revisão D\+\d+ para fixar")
_SO_DO_PLANEJADOR = "horário livre antes do prazo"
# O planejador também escreve só isto, mas o modelo poderia escrever igual.
_FRACO = re.compile(
    r"(?:no seu horário preferido)?(?:, )?(?:(?:véspera|perto) do prazo)?"
)
_PARTE_NO_TITULO = re.compile(r"(.+) \((\d+)/(\d+)\)")


@dataclass(frozen=True)
class ItemAntigo:
    item: UUID
    evento: str
    # O que foi proposto, e o que está na agenda agora.
    titulo: str
    titulo_atual: str
    motivo: str
    inicio: datetime
    fim: datetime
    # Duração proposta: a pessoa pode ter esticado o bloco depois.
    minutos: int
    # O evento ainda está na agenda e o item foi aplicado.
    vale: bool = True


@dataclass(frozen=True)
class Convertivel:
    item: ItemAntigo
    bloco: BlocoDeEstudo


@dataclass(frozen=True)
class Duvida:
    item: ItemAntigo
    porque: str


@dataclass(frozen=True)
class _Lido:
    item: ItemAntigo
    assunto: str
    topico: str
    tipo: str
    parte: int
    de: int
    forte: bool


def _ler(i: ItemAntigo) -> _Lido | str:
    """O bloco, ou por que não dá para ter certeza."""
    motivo = i.motivo.strip()
    parte = _PARTE.fullmatch(motivo)
    revisao = _REVISAO.fullmatch(motivo)
    forte = bool(parte or revisao or motivo == _SO_DO_PLANEJADOR)
    if not forte and not (motivo and _FRACO.fullmatch(motivo)):
        return "o motivo não é do planejador de estudo"
    if i.titulo_atual != i.titulo:
        return "o título foi editado depois"

    nome, n, m = i.titulo, 1, 1
    if revisao:
        if not nome.endswith(" (revisão)"):
            return "o título não é o de uma revisão"
        nome = nome.removesuffix(" (revisão)")
    if marca := _PARTE_NO_TITULO.fullmatch(nome):
        nome, n, m = marca[1], int(marca[2]), int(marca[3])
    if (n, m) != ((int(parte[1]), int(parte[2])) if parte else (1, 1)):
        return "a parte no título não bate com a do motivo"

    pedacos = nome.split(": ")
    if len(pedacos) != 2 or not all(p.strip() for p in pedacos):
        return "o título não separa assunto e tópico"
    assunto, topico = pedacos
    lido = _Lido(
        item=i,
        assunto=assunto,
        topico=topico,
        tipo="review" if revisao else "study",
        parte=n,
        de=m,
        forte=forte,
    )
    # A contraprova: o planejador escreveria este título?
    escreveria = PlannedSession(
        topic_name=topico,
        kind=SessionKind(lido.tipo),
        start=i.inicio,
        end=i.fim,
        part=n,
        of_parts=m,
    ).title(assunto)
    return lido if escreveria == i.titulo else "o título não é o do planejador"


def analisar(
    itens: Sequence[ItemAntigo],
) -> tuple[list[Convertivel], list[Duvida]]:
    """Um plano: o que com certeza era estudo, e o que ficou em dúvida.

    `itens` traz também os recusados do mesmo plano (`vale=False`): a
    estimativa do tópico é a soma das partes, e só vale com todas à vista.
    """
    lidos: list[_Lido] = []
    duvidas: list[Duvida] = []
    for i in itens:
        lido = _ler(i)
        if isinstance(lido, _Lido):
            lidos.append(lido)
        elif i.vale:
            duvidas.append(Duvida(i, lido))

    fortes = {chave(x.assunto) for x in lidos if x.forte}
    partes: dict[tuple[str, str], dict[int, _Lido]] = {}
    ordem: dict[tuple[str, str], int] = {}
    repetidos: set[tuple[str, str]] = set()
    for x in lidos:
        quem = chave(x.assunto), chave(x.topico)
        ordem.setdefault(quem, len(ordem))
        if x.tipo == "study":
            if x.parte in partes.setdefault(quem, {}):
                repetidos.add(quem)
            partes[quem][x.parte] = x

    certos: list[Convertivel] = []
    for x in lidos:
        if not x.item.vale:
            continue
        quem = chave(x.assunto), chave(x.topico)
        do_topico = partes.get(quem, {})
        if quem[0] not in fortes:
            duvidas.append(Duvida(x.item, "nada no plano prova que é estudo"))
        elif quem in repetidos:
            duvidas.append(Duvida(x.item, "o plano repete a mesma parte"))
        elif not do_topico or (
            {p.de for p in do_topico.values()} != {len(do_topico)}
            or set(do_topico) != set(range(1, len(do_topico) + 1))
        ):
            duvidas.append(Duvida(x.item, "faltam partes do tópico no plano"))
        else:
            certos.append(
                Convertivel(
                    x.item,
                    BlocoDeEstudo(
                        assunto=x.assunto,
                        topico=x.topico,
                        estimado_min=sum(p.item.minutos for p in do_topico.values()),
                        ordem=ordem[quem],
                        tipo=x.tipo,
                        parte=x.parte,
                        de_partes=x.de,
                    ),
                )
            )
    return certos, duvidas
