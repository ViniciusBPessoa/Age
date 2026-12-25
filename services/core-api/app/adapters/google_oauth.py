"""O consentimento do Google: endereço, troca, renovação e revogação (§4.1.3)."""

from __future__ import annotations

import base64
import hashlib
import time
from collections.abc import Iterable
from dataclasses import dataclass
from urllib.parse import urlencode

import httpx
from age_contracts.logs import descreve

from app.adapters.calendar import google
from app.core.config import get_settings
from app.ports.calendar import AuthenticationError, ProviderUnavailable

_AUTORIZA = "https://accounts.google.com/o/oauth2/v2/auth"
_TOKEN = "https://oauth2.googleapis.com/token"
_REVOGA = "https://oauth2.googleapis.com/revoke"
_BASE = "https://www.googleapis.com/auth/calendar."

LISTAR = f"{_BASE}calendarlist.readonly"
LER = f"{_BASE}events.readonly"
# Só agendas que o próprio Age criou: nem com defeito ele alcança as outras.
ESPELHAR = f"{_BASE}app.created"


@dataclass(frozen=True)
class Tokens:
    access: str
    expira: int
    refresh: str | None
    escopos: frozenset[str]


def disponivel() -> bool:
    s = get_settings()
    return bool(s.google_client_id and s.google_client_secret)


def endereco(*, state: str, verificador: str, escopos: Iterable[str]) -> str:
    s = get_settings()
    desafio = hashlib.sha256(verificador.encode()).digest()
    return f"{_AUTORIZA}?" + urlencode(
        {
            "client_id": s.google_client_id,
            "redirect_uri": s.google_callback,
            "response_type": "code",
            "scope": " ".join(escopos),
            "state": state,
            "code_challenge": base64.urlsafe_b64encode(desafio).rstrip(b"=").decode(),
            "code_challenge_method": "S256",
            # Sem os dois, a renovação só vem no primeiro consentimento.
            "access_type": "offline",
            "prompt": "consent",
            "include_granted_scopes": "true",
        }
    )


async def _pede(url: str, dados: dict[str, str]) -> dict:
    try:
        async with httpx.AsyncClient(
            timeout=15.0, follow_redirects=False, transport=google.transporte
        ) as http:
            r = await http.post(url, data=dados)
    except httpx.HTTPError as exc:
        raise ProviderUnavailable(f"sem resposta do Google: {descreve(exc)}") from exc
    if r.is_success:
        return r.json() if r.content else {}
    if r.status_code in (400, 401):
        # `invalid_grant`: revogado, vencido ou já usado. Só reconectando.
        raise AuthenticationError("o Google recusou a credencial")
    raise ProviderUnavailable(f"o Google respondeu {r.status_code}")


def _tokens(dados: dict) -> Tokens:
    return Tokens(
        access=dados["access_token"],
        expira=int(time.time()) + int(dados.get("expires_in", 3600)),
        refresh=dados.get("refresh_token"),
        escopos=frozenset(str(dados.get("scope", "")).split()),
    )


async def trocar(code: str, verificador: str) -> Tokens:
    s = get_settings()
    return _tokens(
        await _pede(
            _TOKEN,
            {
                "grant_type": "authorization_code",
                "code": code,
                "code_verifier": verificador,
                "client_id": s.google_client_id,
                "client_secret": s.google_client_secret,
                "redirect_uri": s.google_callback,
            },
        )
    )


async def renovar(refresh: str) -> Tokens:
    s = get_settings()
    return _tokens(
        await _pede(
            _TOKEN,
            {
                "grant_type": "refresh_token",
                "refresh_token": refresh,
                "client_id": s.google_client_id,
                "client_secret": s.google_client_secret,
            },
        )
    )


async def revogar(refresh: str) -> None:
    await _pede(_REVOGA, {"token": refresh})
