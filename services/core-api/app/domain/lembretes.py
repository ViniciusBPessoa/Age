"""O texto do lembrete e para onde ele pode ir (§5.12)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

# De quem são os endereços que o navegador entrega. O endereço chega pela
# API, e o servidor faz um POST nele: sem a lista, qualquer conta mandaria
# o servidor bater em qualquer lugar, inclusive na rede de dentro.
_SERVICOS_DE_ENTREGA = (
    "fcm.googleapis.com",
    ".push.services.mozilla.com",
    ".push.apple.com",
    ".notify.windows.com",
)


def endereco_aceito(url: str) -> bool:
    try:
        partes = urlsplit(url)
        porta = partes.port
    except ValueError:
        return False
    host = partes.hostname or ""
    return (
        partes.scheme == "https"
        and porta in (None, 443)
        and partes.username is None
        and any(
            host.endswith(s) if s.startswith(".") else host == s
            for s in _SERVICOS_DE_ENTREGA
        )
    )


@dataclass(frozen=True)
class Lembrete:
    evento: str
    titulo: str
    inicio: datetime
    local: str | None = None

    def mensagem(self, agora: datetime, fuso: ZoneInfo) -> dict[str, str]:
        """O que o aparelho mostra, e o que abre ao tocar."""
        partes = [f"{self.inicio.astimezone(fuso):%H:%M}, {self._em(agora)}"]
        if self.local:
            partes.append(self.local)
        return {
            "title": self.titulo[:120],
            "body": ". ".join(partes)[:200],
            "tag": self.evento,
            "url": f"/calendar?evento={self.evento}",
        }

    def _em(self, agora: datetime) -> str:
        minutos = max(1, round((self.inicio - agora).total_seconds() / 60))
        if minutos < 60:
            return f"em {minutos} min"
        horas, resto = divmod(minutos, 60)
        return f"em {horas}h{resto:02d}" if resto else f"em {horas}h"
