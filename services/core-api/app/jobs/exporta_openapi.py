"""Escreve o OpenAPI na saída, para gerar os tipos do web.

    python -m app.jobs.exporta_openapi > ../web/tests/api/openapi.json

Sem servidor no ar e sem banco: em produção `/openapi.json` nem existe.
"""

from __future__ import annotations

import json
import sys


def texto() -> str:
    from app.main import app

    return json.dumps(app.openapi(), ensure_ascii=False, indent=1, sort_keys=True)


if __name__ == "__main__":
    # Bytes, e não `print`: no Windows a saída não é UTF-8.
    sys.stdout.buffer.write((texto() + "\n").encode())
