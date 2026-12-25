"""Qual prova estudar primeiro (§5.11).

A conta é simples de propósito, para caber numa frase: vale mais, falta
menos tempo, ou foi menos estudada. O modelo cita a ordem; não a inventa.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID


@dataclass(frozen=True)
class ProvaMarcada:
    id: UUID
    evento: str
    assunto: str
    titulo: str
    inicio: datetime
    fim: datetime
    dia_inteiro: bool
    peso: float | None
    local: str | None = None
    # Do plano de estudo da mesma matéria, se houver um.
    estimado_min: int = 0
    estudado_min: int = 0

    @property
    def preparo(self) -> float:
        """Quanto do estudo previsto já foi feito, de 0 a 1."""
        if self.estimado_min <= 0:
            return 0.0
        return min(1.0, self.estudado_min / self.estimado_min)


@dataclass(frozen=True)
class ProvaNaOrdem:
    prova: ProvaMarcada
    dias: int
    motivo: str


def em_ordem(
    provas: Sequence[ProvaMarcada], agora: datetime
) -> list[ProvaNaOrdem]:
    """As que vêm, da que mais pede estudo para a que menos pede.

    `agora` no fuso da pessoa: "faltam 2 dias" é diferença de datas.
    """
    futuras = [p for p in provas if p.fim > agora]
    pesos = [p.peso for p in futuras if p.peso is not None]
    # Sem peso informado, vale a média: não sobe nem desce ninguém.
    medio = sum(pesos) / len(pesos) if pesos else 1.0

    def dias(p: ProvaMarcada) -> int:
        return max(0, (p.inicio.astimezone(agora.tzinfo).date() - agora.date()).days)

    def pede(p: ProvaMarcada) -> float:
        # Prova já estudada ainda pede revisão, então não zera.
        falta = max(0.1, 1.0 - p.preparo)
        return (p.peso or medio) * falta / (dias(p) + 1)

    return [
        ProvaNaOrdem(prova=p, dias=dias(p), motivo=_motivo(p))
        for p in sorted(futuras, key=lambda p: (-pede(p), p.inicio, p.assunto))
    ]


def _motivo(p: ProvaMarcada) -> str:
    """O que pesou, fora os dias: quem mostra a lista já os mostra."""
    partes = []
    if p.peso is not None:
        partes.append(f"peso {p.peso:g}")
    if p.estimado_min:
        partes.append(
            f"{_horas(p.estudado_min)} estudadas de {_horas(p.estimado_min)}"
        )
    else:
        partes.append("sem plano de estudo")
    return ", ".join(partes)


def _horas(minutos: int) -> str:
    horas, resto = divmod(minutos, 60)
    if not horas:
        return f"{resto}min"
    return f"{horas}h{resto:02d}" if resto else f"{horas}h"
