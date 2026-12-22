"""O que um comando de escrita devolve."""

from __future__ import annotations

from typing import Any, cast

from sqlalchemy import CursorResult, Result


def linhas_afetadas(result: Result[Any]) -> int:
    """`execute()` promete `Result`; numa escrita, vem um `CursorResult`."""
    return cast(CursorResult[Any], result).rowcount or 0
