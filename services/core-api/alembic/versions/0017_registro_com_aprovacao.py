"""Registro (sessão feita, preferência) pode ser item de proposta.

Revision ID: 0017_registro_com_aprovacao
Revises: 0016_cifra_conversas

Quando a conversa leu página, PDF ou imagem, as ferramentas que gravavam
direto passam a propor (ARQUITETURA.md §9.4). O item ganha o destino
`record`, no plano e no log do desfazer.

Só troca duas CHECKs por versões mais largas: nenhuma linha muda.
"""

from __future__ import annotations

from alembic import op

revision: str = "0017_registro_com_aprovacao"
down_revision: str | None = "0016_cifra_conversas"
branch_labels = None
depends_on = None

_CHECKS = (
    ("plan_items", "plan_items_target_valid"),
    ("plan_undo_log", "plan_undo_log_target_valid"),
)


def _trocar(destinos: str) -> None:
    for tabela, nome in _CHECKS:
        op.execute(f"ALTER TABLE core.{tabela} DROP CONSTRAINT {nome}")
        op.execute(
            f"ALTER TABLE core.{tabela} ADD CONSTRAINT {nome} "
            f"CHECK (target IN ({destinos}))"
        )


def upgrade() -> None:
    _trocar("'event','task','record'")


def downgrade() -> None:
    # Falha se houver linha `record`, de propósito: apagar proposta ou
    # histórico de alguém para voltar uma CHECK não é decisão de script.
    _trocar("'event','task'")
