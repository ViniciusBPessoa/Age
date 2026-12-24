"""Os testes criam contas e apagam linhas: nunca no banco da produção.

Quem precisa de banco é pulado sem `MIGRATION_DATABASE_URL`, e não sem
`DATABASE_URL`: esta alguns testes de unidade preenchem com valor falso, só
para importar a configuração, e na CI os de banco tentavam conectar nela.
"""

from __future__ import annotations

import os

import pytest


def pytest_configure() -> None:
    if os.getenv("AGE_PROJETO") == "age":
        pytest.exit(
            "recusado: `age` é o projeto da produção. Rode `.\\age.ps1 test`.",
            returncode=2,
        )
