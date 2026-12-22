"""Regras de camada do worker, verificadas em CI (ARQUITETURA.md §3.4).

As do core-api estão em `services/core-api/tests/test_architecture.py`.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

SERVICE_ROOT = Path(__file__).resolve().parents[1]
APP = SERVICE_ROOT / "app"

INFRAESTRUTURA = {"httpx", "sqlalchemy", "fastapi", "starlette", "redis", "arq"}


def _py_files(root: Path) -> list[Path]:
    return [p for p in root.rglob("*.py") if "__pycache__" not in p.parts]


def test_dominio_e_portas_nao_conhecem_infraestrutura() -> None:
    offenders = [
        f"{file.relative_to(SERVICE_ROOT).as_posix()}: {nome}"
        for camada in ("domain", "ports")
        for file in _py_files(APP / camada)
        for nome in sorted(_nomes_importados(file))
        if nome.split(".")[0] in INFRAESTRUTURA
    ]
    assert not offenders, "\n".join(offenders)


def test_worker_nao_escreve_em_core() -> None:
    """O worker só tem SELECT em `core` (§2.3.2); o GRANT é a garantia, e
    aqui o erro aparece antes do primeiro turno."""
    import re

    escrita = re.compile(
        r"\b(INSERT\s+INTO|UPDATE|DELETE\s+FROM)\s+core\.", re.IGNORECASE
    )
    offenders = [
        file.relative_to(SERVICE_ROOT).as_posix()
        for file in _py_files(APP)
        if escrita.search(file.read_text(encoding="utf-8"))
    ]
    assert not offenders, "\n".join(offenders)


# ---------------------------------------------------------------
# Camadas (§2.4)
# ---------------------------------------------------------------
# api -> services -> domain
#        services -> repositories e ports <- adapters
#
# Para cada camada, o que ela não importa. `SQL` é o que monta ou roda
# consulta; `AsyncSession` e `Row`, que são só tipos, passam.
SQL = {
    "sqlalchemy.text",
    "sqlalchemy.select",
    "sqlalchemy.insert",
    "sqlalchemy.update",
    "sqlalchemy.delete",
    "sqlalchemy.func",
}
PROIBIDO = {
    "domain": {
        "app.tasks",
        "app.repositories",
        "app.adapters",
        "app.config",
        "app.db",
        "app.crypto",
        "app.publishers",
    },
    "ports": {
        "app.tasks",
        "app.repositories",
        "app.adapters",
        "app.config",
        "app.db",
        "sqlalchemy",
    },
    "repositories": {"app.tasks", "app.adapters", "app.domain", "app.db"},
    "adapters": {"app.tasks", "app.repositories", "app.domain", "app.db", "sqlalchemy"},
    # Os casos de uso do worker são os jobs.
    "tasks": {"fastapi", *SQL},
}
EXCECOES: set[tuple[str, str]] = set()


def _nomes_importados(path: Path) -> set[str]:
    """`from app.x import y` vira `app.x.y`; `import app.x`, `app.x`."""
    achados: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            achados |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            achados |= {f"{node.module}.{a.name}" for a in node.names}
    return achados


def _viola(nome: str, proibido: str) -> bool:
    return nome == proibido or nome.startswith(proibido + ".")


@pytest.mark.parametrize("camada", sorted(PROIBIDO))
def test_camada_nao_importa_o_que_nao_deve(camada: str) -> None:
    arquivos = _py_files(APP / camada)
    assert arquivos, f"a camada {camada} sumiu: a regra não checaria nada"
    offenders = [
        f"{file.relative_to(SERVICE_ROOT).as_posix()}: {nome}"
        for file in arquivos
        for nome in sorted(_nomes_importados(file))
        for proibido in PROIBIDO[camada]
        if _viola(nome, proibido)
        and (file.relative_to(APP).as_posix(), nome) not in EXCECOES
    ]
    assert not offenders, f"{camada} importa o que não deve:\n" + "\n".join(offenders)
