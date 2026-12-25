"""Um Google Agenda de mentira, no nível do HTTP.

Imita o que o Age usa e o que costuma dar errado: página no meio, cursor
vencido, `If-Match`, token revogado. É a leitura da documentação deles, e
não eles: conta de verdade ainda precisa ser testada à mão.
"""

from __future__ import annotations

import itertools
import json
from datetime import datetime
from typing import Any
from urllib.parse import parse_qs, unquote

import httpx

from app.adapters.calendar.google import GoogleCalendar
from app.adapters.google_oauth import ESPELHAR, LER, LISTAR

CONTA = "pessoa@exemplo.com"


def google_de_teste() -> GoogleCalendar:
    async def token(_recusado: bool) -> str:
        return "acesso-1"

    return GoogleCalendar(token=token)


def evento(id_: str, titulo: str, inicio: datetime, fim: datetime, **mais) -> dict:
    return {
        "id": id_,
        "summary": titulo,
        "start": {"dateTime": inicio.isoformat()},
        "end": {"dateTime": fim.isoformat()},
        "organizer": {"self": True},
        "htmlLink": f"https://www.google.com/calendar/event?eid={id_}",
        **mais,
    }


class GoogleFalso:
    def __init__(self, conta: str = CONTA) -> None:
        self.conta = conta
        self.agendas: dict[str, dict[str, Any]] = {
            conta: {"summary": "Pessoal", "primary": True, "accessRole": "owner"},
        }
        self.eventos: dict[str, dict[str, dict]] = {conta: {}}
        self.escopos = {LISTAR, LER, ESPELHAR}
        self.codigos: dict[str, None] = {"codigo-bom": None}
        self.acessos, self.renovacoes = {"acesso-1"}, {"renova-1"}
        self.revogados: list[str] = []
        # Dos cursores antes deste, o Google já não se lembra.
        self.cursor_minimo = 0
        self.por_pagina = 1000
        self.chamadas: list[tuple[str, str]] = []
        # (método, trecho do caminho) -> status. Vale até ser tirado.
        self.falhas: dict[tuple[str, str], int] = {}
        self._n = itertools.count(1)
        self.transporte = httpx.MockTransport(self._atende)

    # --- o que o teste faz, como a pessoa faria no Google ---
    def agenda(self, id_: str, nome: str, papel: str = "owner") -> None:
        self.agendas[id_] = {"summary": nome, "accessRole": papel}
        self.eventos.setdefault(id_, {})

    def poe(self, item: dict, agenda: str | None = None) -> None:
        self.eventos[agenda or self.conta][item["id"]] = self._marca(
            {"status": "confirmed", **item}
        )

    def tira(self, id_: str, agenda: str | None = None) -> None:
        dela = self.eventos[agenda or self.conta]
        dela[id_] = self._marca({"id": id_, "status": "cancelled"})

    def vivos(self, agenda: str) -> dict[str, dict]:
        return {
            k: v
            for k, v in self.eventos.get(agenda, {}).items()
            if v["status"] != "cancelled"
        }

    def a_do_age(self) -> str:
        return next(k for k, v in self.agendas.items() if v["summary"] == "Age")

    def _marca(self, item: dict) -> dict:
        n = next(self._n)
        return {**item, "etag": f'"{n}"', "_n": n}

    # --- o HTTP ---
    @staticmethod
    def _erro(status: int, motivo: str = "") -> httpx.Response:
        return httpx.Response(
            status, json={"error": {"code": status, "errors": [{"reason": motivo}]}}
        )

    def _atende(self, r: httpx.Request) -> httpx.Response:
        caminho = unquote(r.url.path)
        self.chamadas.append((r.method, caminho))
        for (metodo, trecho), status in self.falhas.items():
            if r.method == metodo and trecho in caminho:
                return self._erro(status, "teste")
        if r.url.host == "oauth2.googleapis.com":
            return self._oauth(caminho, parse_qs(r.content.decode()))
        assert r.url.host == "www.googleapis.com", r.url
        if r.headers["authorization"].removeprefix("Bearer ") not in self.acessos:
            return self._erro(401, "authError")
        caminho = caminho.removeprefix("/calendar/v3")
        corpo = json.loads(r.content) if r.content else {}
        if caminho == "/users/me/calendarList":
            return httpx.Response(
                200, json={"items": [{"id": k, **v} for k, v in self.agendas.items()]}
            )
        if caminho == "/calendars" and r.method == "POST":
            novo = f"age{next(self._n)}@group.calendar.google.com"
            self.agenda(novo, corpo["summary"])
            return httpx.Response(200, json={"id": novo})
        _, _, agenda, *resto = caminho.split("/", 4)
        agenda = self.conta if agenda == "primary" else agenda
        if agenda not in self.agendas:
            return self._erro(404, "notFound")
        if not resto:
            del self.agendas[agenda], self.eventos[agenda]
            return httpx.Response(204)
        ident = resto[1] if len(resto) > 1 else None
        return self._eventos(r, agenda, ident, corpo)

    def _oauth(self, caminho: str, dados: dict[str, list[str]]) -> httpx.Response:
        if caminho == "/revoke":
            self.revogados += dados["token"]
            self.renovacoes.clear()
            self.acessos.clear()
            return httpx.Response(200, json={})
        if dados["grant_type"] == ["authorization_code"]:
            assert dados["code_verifier"][0]
            bom = dados["code"][0] in self.codigos
            self.codigos.pop(dados["code"][0], None)
        else:
            bom = dados["refresh_token"][0] in self.renovacoes
        if not bom:
            return httpx.Response(400, json={"error": "invalid_grant"})
        acesso = f"acesso-{next(self._n)}"
        self.acessos.add(acesso)
        saida = {
            "access_token": acesso,
            "expires_in": 3600,
            "scope": " ".join(self.escopos),
        }
        if dados["grant_type"] == ["authorization_code"]:
            saida["refresh_token"] = "renova-1"
            self.renovacoes.add("renova-1")
        return httpx.Response(200, json=saida)

    def _eventos(
        self, r: httpx.Request, agenda: str, ident: str | None, corpo: dict
    ) -> httpx.Response:
        dela = self.eventos[agenda]
        if r.method == "GET":
            return self._lista(r.url.params, dela)
        if r.method == "POST":
            novo = corpo.get("id") or f"g{next(self._n)}"
            if novo in dela:
                return self._erro(409, "duplicate")
            base = {"status": "confirmed", "organizer": {"self": True}}
            dela[novo] = self._marca({**base, **corpo, "id": novo})
            return httpx.Response(200, json=dela[novo])
        atual = dela.get(ident or "")
        if atual is None:
            return self._erro(404, "notFound")
        if (visto := r.headers.get("if-match")) and visto != atual["etag"]:
            return self._erro(412, "conditionNotMet")
        if r.method == "DELETE":
            if atual["status"] == "cancelled":
                return self._erro(410, "deleted")
            self.tira(ident or "", agenda)
            return httpx.Response(204)
        dela[ident or ""] = self._marca(
            # No PATCH deles, o nulo apaga o campo, em qualquer profundidade.
            _sem_nulos({**atual, **corpo})
        )
        return httpx.Response(200, json=dela[ident or ""])

    def _lista(self, q: httpx.QueryParams, dela: dict[str, dict]) -> httpx.Response:
        assert q["singleEvents"] == "true"
        cursor = q.get("syncToken")
        if cursor is not None:
            # O Google recusa o cursor acompanhado de janela.
            assert "timeMin" not in q and "timeMax" not in q
            if not cursor.isdigit() or int(cursor) < self.cursor_minimo:
                return self._erro(410, "fullSyncRequired")
            itens = [e for e in dela.values() if e["_n"] > int(cursor)]
        else:
            de, ate = (datetime.fromisoformat(q[k]) for k in ("timeMin", "timeMax"))
            itens = [
                e
                for e in dela.values()
                if e["status"] != "cancelled"
                and _hora(e["start"], de) < ate
                and _hora(e["end"], de) > de
            ]
        inicio = int(q.get("pageToken", 0))
        fim = inicio + self.por_pagina
        saida: dict[str, Any] = {"items": itens[inicio:fim]}
        if fim < len(itens):
            saida["nextPageToken"] = str(fim)
        else:
            saida["nextSyncToken"] = str(next(self._n))
        return httpx.Response(200, json=saida)


def _sem_nulos(valor: Any) -> Any:
    if not isinstance(valor, dict):
        return valor
    return {k: _sem_nulos(v) for k, v in valor.items() if v is not None}


def _hora(ponta: dict[str, str], como: datetime) -> datetime:
    if ponta.get("date"):
        return datetime.fromisoformat(ponta["date"]).replace(tzinfo=como.tzinfo)
    return datetime.fromisoformat(ponta["dateTime"])
