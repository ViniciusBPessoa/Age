"""Os testes criam contas e apagam linhas: nunca no banco da produção."""

from __future__ import annotations

import os

import pytest


def pytest_configure() -> None:
    if os.getenv("AGE_PROJETO") == "age":
        pytest.exit(
            "recusado: `age` é o projeto da produção. Rode `.\\age.ps1 test`.",
            returncode=2,
        )
