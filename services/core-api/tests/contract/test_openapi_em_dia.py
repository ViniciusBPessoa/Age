"""O OpenAPI versionado é o desta API.

O web gera os tipos dele a partir do arquivo. Mudou um schema e esqueceu
de regerar, a CI para aqui: rode `.\\age.ps1 gen-types`.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://x@localhost/x")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
os.environ.setdefault("MASTER_KEY", "k" * 48)
os.environ.setdefault("JWT_SIGNING_KEY", "j" * 48)
os.environ.setdefault("SERVICE_JWT_SECRET", "s" * 48)

ARQUIVO = Path(__file__).parents[3] / "web" / "tests" / "api" / "openapi.json"


@pytest.mark.skipif(not ARQUIVO.exists(), reason="fora do monorepo (container)")
def test_openapi_versionado_esta_em_dia() -> None:
    from app.jobs.exporta_openapi import texto

    assert ARQUIVO.read_text(encoding="utf-8").rstrip("\n") == texto(), (
        "a API mudou e os tipos do web não: rode `.\\age.ps1 gen-types`"
    )
