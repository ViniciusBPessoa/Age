"""Quando dois nomes escritos à mão são o mesmo nome."""

from __future__ import annotations

import unicodedata


def chave(nome: str) -> str:
    """Sem acento, caixa ou espaço a mais: "calculo  ii" é "Cálculo II"."""
    decomposto = unicodedata.normalize("NFD", nome)
    sem_acento = "".join(c for c in decomposto if not unicodedata.combining(c))
    return " ".join(sem_acento.casefold().split())
