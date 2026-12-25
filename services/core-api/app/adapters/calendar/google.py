"""Google Agenda (§3.2.5).

O adaptador fala HTTP e mais nada: quem guarda credencial, decide o que ler
e quando tentar de novo é `services/`. O `token` é uma função, para ele não
saber de onde a credencial vem nem poder guardá-la.

O endereço é fixo e redirecionamento não é seguido: o token só vai para
`www.googleapis.com`.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Mapping
from datetime import UTC, datetime, time, timedelta
from typing import Any
from urllib.parse import quote
from zoneinfo import ZoneInfo

import httpx
from age_contracts.logs import descreve

from app.adapters.calendar.registry import register_calendar
from app.ports.calendar import (
    AuthenticationError,
    BusyInterval,
    CalendarCapabilities,
    CalendarError,
    CalendarProvider,
    CalendarRef,
    ConcurrencyConflict,
    Event,
    EventNotFound,
    Externo,
    Flexibility,
    NotSupported,
    ProviderUnavailable,
    RateLimitError,
    SyncCapability,
    SyncCursor,
    SyncResult,
)

log = logging.getLogger("core-api.google")

BASE = "https://www.googleapis.com/calendar/v3"
# Primeira leitura: o que interessa para relatório e o ano à frente.
PASSADO, FUTURO = timedelta(days=90), timedelta(days=365)
_PAGINAS = 40
_TEMPO = httpx.Timeout(20.0)

# Trocado nos testes por um Google de mentira. Em uso normal, a rede.
transporte: httpx.AsyncBaseTransport | None = None

# O que se pede de cada evento. Descrição, e-mail de convidado, anexo e link
# de reunião ficam no Google: o Age não precisa deles.
_CAMPOS = (
    "id,etag,status,summary,location,start,end,transparency,eventType,"
    "recurringEventId,recurrence,htmlLink,organizer/self,"
    "attendees(self,responseStatus),extendedProperties/private"
)
_LISTA = f"nextPageToken,nextSyncToken,items({_CAMPOS})"
_NAO_OCUPA = {"birthday", "workingLocation"}
_LIMITE = {
    "rateLimitExceeded",
    "userRateLimitExceeded",
    "quotaExceeded",
    "dailyLimitExceeded",
}
_LINKS = ("https://www.google.com/calendar/", "https://calendar.google.com/")

_CAPS = CalendarCapabilities(
    # Também existe lá. A série do Age vai aberta, uma data por compromisso.
    supports_recurrence=False,
    # Existe lá, e o Age não usa: nenhum convite sai daqui (§1.2).
    supports_attendees=False,
    supports_etag_concurrency=True,
    supports_multiple_calendars=True,
    supports_colors=False,
    sync=SyncCapability.INCREMENTAL,
    max_window_days=None,
)

Token = Callable[[bool], Awaitable[str]]


def _sem_vazios(corpo: dict[str, Any]) -> dict[str, Any]:
    """Ao criar não há o que limpar. Ao mudar, o nulo é que limpa."""
    return {
        k: _sem_vazios(v) if isinstance(v, dict) else v
        for k, v in corpo.items()
        if v is not None
    }


class SemPermissao(CalendarError):
    """O Google recusou: a permissão não foi dada, ou a agenda não é daqui."""

    code = "calendar_forbidden"


@register_calendar
class GoogleCalendar(CalendarProvider):
    key = "google"
    display_name = "Google Agenda"

    def __init__(self, *, token: Token, timezone: str = "America/Sao_Paulo") -> None:
        self._token = token
        self._fuso = ZoneInfo(timezone)
        self._http: httpx.AsyncClient | None = None

    @property
    def capabilities(self) -> CalendarCapabilities:
        return _CAPS

    # -----------------------------------------------------------
    async def _pede(
        self,
        metodo: str,
        caminho: str,
        *,
        params: Mapping[str, Any] | None = None,
        corpo: dict[str, Any] | None = None,
        etag: str | None = None,
    ) -> dict[str, Any]:
        if self._http is None:
            self._http = httpx.AsyncClient(
                timeout=_TEMPO, follow_redirects=False, transport=transporte
            )
        for tentativa in (False, True):
            cabecalhos = {"Authorization": f"Bearer {await self._token(tentativa)}"}
            if etag:
                cabecalhos["If-Match"] = etag
            try:
                r = await self._http.request(
                    metodo,
                    BASE + caminho,
                    params=dict(params or {}),
                    json=corpo,
                    headers=cabecalhos,
                )
            except httpx.HTTPError as exc:
                raise ProviderUnavailable(
                    f"sem resposta do Google: {descreve(exc)}", provider=self.key
                ) from exc
            if r.status_code != 401:
                break
        if r.is_success:
            return r.json() if r.content else {}
        raise self._erro(r)

    def _erro(self, r: httpx.Response) -> CalendarError:
        try:
            motivo = r.json()["error"]["errors"][0]["reason"]
        except (ValueError, KeyError, IndexError, TypeError):
            motivo = ""
        # O corpo do erro pode citar o evento: fica só o código.
        frase = f"o Google respondeu {r.status_code} {motivo}".strip()
        classe: type[CalendarError]
        match r.status_code:
            case 401:
                classe = AuthenticationError
            case 403 if motivo in _LIMITE:
                classe = RateLimitError
            case 429:
                classe = RateLimitError
            case 403:
                classe = SemPermissao
            case 404 | 410:
                classe = EventNotFound
            case 409 | 412:
                classe = ConcurrencyConflict
            case s if s >= 500:
                classe = ProviderUnavailable
            case _:
                classe = CalendarError
        erro = classe(frase, provider=self.key)
        erro.http = r.status_code
        return erro

    # -----------------------------------------------------------
    async def list_calendars(self) -> list[CalendarRef]:
        achadas: list[CalendarRef] = []
        pagina: str | None = None
        for _ in range(_PAGINAS):
            dados = await self._pede(
                "GET",
                "/users/me/calendarList",
                params={
                    "maxResults": 250,
                    "fields": "nextPageToken,items(id,summary,summaryOverride,"
                    "timeZone,primary,accessRole,backgroundColor)",
                    **({"pageToken": pagina} if pagina else {}),
                },
            )
            achadas += [
                CalendarRef(
                    id=c["id"],
                    name=(c.get("summaryOverride") or c.get("summary") or c["id"])[
                        :200
                    ],
                    timezone=c.get("timeZone") or str(self._fuso),
                    is_primary=bool(c.get("primary")),
                    writable=c.get("accessRole") in ("owner", "writer"),
                    propria=c.get("accessRole") == "owner",
                    color=c.get("backgroundColor"),
                )
                for c in dados.get("items", [])
                # Quem só vê "ocupado" não tem evento para ler.
                if c.get("accessRole") != "freeBusyReader"
            ]
            pagina = dados.get("nextPageToken")
            if not pagina:
                break
        return achadas

    async def criar_agenda(self, nome: str) -> str:
        """Fora do contrato: só a agenda "Age" é criada."""
        criada = await self._pede(
            "POST", "/calendars", corpo={"summary": nome, "timeZone": str(self._fuso)}
        )
        return criada["id"]

    async def apagar_agenda(self, calendar_id: str) -> None:
        await self._pede("DELETE", f"/calendars/{quote(calendar_id, safe='')}")

    # -----------------------------------------------------------
    def _eventos(self, calendar_id: str, evento: str = "") -> str:
        caminho = f"/calendars/{quote(calendar_id, safe='')}/events"
        return f"{caminho}/{quote(evento, safe='')}" if evento else caminho

    async def _paginas(
        self, calendar_id: str, params: dict[str, Any]
    ) -> tuple[list[dict[str, Any]], str | None]:
        itens: list[dict[str, Any]] = []
        pagina: str | None = None
        for _ in range(_PAGINAS):
            dados = await self._pede(
                "GET",
                self._eventos(calendar_id),
                params={
                    # Repetição já vem aberta: o Age não interpreta regra alheia.
                    "singleEvents": "true",
                    "maxResults": 2500,
                    # Só a própria pessoa volta na lista de convidados.
                    "maxAttendees": 1,
                    "fields": _LISTA,
                    **params,
                    **({"pageToken": pagina} if pagina else {}),
                },
            )
            itens += dados.get("items", [])
            pagina = dados.get("nextPageToken")
            if not pagina:
                return itens, dados.get("nextSyncToken")
        # Parar no meio e seguir como se fosse tudo apagaria o que faltou.
        raise ProviderUnavailable("agenda grande demais para ler", provider=self.key)

    async def list_events(
        self, calendar_ids: list[str], start: datetime, end: datetime
    ) -> list[Event]:
        achados: list[Event] = []
        for cal in calendar_ids:
            itens, _ = await self._paginas(
                cal, {"timeMin": start.isoformat(), "timeMax": end.isoformat()}
            )
            achados += [e for i in itens if (e := self._evento(cal, i)) is not None]
        return sorted(achados, key=lambda e: e.start)

    async def free_busy(
        self, calendar_ids: list[str], start: datetime, end: datetime
    ) -> list[BusyInterval]:
        return [
            BusyInterval(start=max(e.start, start), end=min(e.end, end))
            for e in await self.list_events(calendar_ids, start, end)
            if e.ocupa
        ]

    async def sync(self, calendar_id: str, cursor: SyncCursor | None) -> SyncResult:
        agora = datetime.now(UTC)
        params = (
            {"syncToken": cursor.opaque}
            if cursor
            else {
                "timeMin": (agora - PASSADO).isoformat(),
                "timeMax": (agora + FUTURO).isoformat(),
            }
        )
        try:
            itens, proximo = await self._paginas(calendar_id, params)
        except CalendarError as exc:
            # 410: o cursor venceu. 400: ele não é deste calendário.
            if cursor and exc.http in (400, 410):
                return SyncResult(full_resync_required=True)
            raise
        mudaram, sairam = [], []
        for item in itens:
            evento = self._evento(calendar_id, item)
            if evento is None:
                sairam.append(item["id"])
            else:
                mudaram.append(evento)
        return SyncResult(
            changed=tuple(mudaram),
            deleted_ids=tuple(sairam),
            next_cursor=SyncCursor(opaque=proximo, issued_at=agora)
            if proximo
            else None,
        )

    # -----------------------------------------------------------
    def _quando(self, bruto: dict[str, str]) -> datetime:
        if bruto.get("date"):
            # Dia sem hora é o dia da pessoa, onde quer que o servidor esteja.
            dia = datetime.strptime(bruto["date"], "%Y-%m-%d")
            return dia.replace(tzinfo=self._fuso)
        quando = datetime.fromisoformat(bruto["dateTime"])
        return quando if quando.tzinfo else quando.replace(tzinfo=self._fuso)

    def _evento(self, calendar_id: str, item: dict[str, Any]) -> Event | None:
        """`None` para o que não está na agenda: cancelado ou recusado."""
        if item.get("status") == "cancelled" or "start" not in item:
            return None
        eu = next((a for a in item.get("attendees", []) if a.get("self")), None)
        if eu and eu.get("responseStatus") == "declined":
            return None
        inicio, fim = self._quando(item["start"]), self._quando(item["end"])
        if fim < inicio:
            return None
        nossos = item.get("extendedProperties", {}).get("private", {})
        link = str(item.get("htmlLink") or "")
        return Event(
            id=item["id"],
            calendar_id=calendar_id,
            title=(item.get("summary") or "(sem título)")[:300],
            start=inicio,
            end=fim,
            all_day=bool(item["start"].get("date")),
            location=(item.get("location") or "")[:300] or None,
            recurrence=(item.get("recurrence") or [None])[0],
            recurring_event_id=item.get("recurringEventId"),
            attendees=("convidados",) if item.get("attendees") else (),
            source="age" if nossos.get("age") else None,
            etag=item.get("etag"),
            flexibility=Flexibility(nossos.get("flexibility") or "fixed"),
            externo=Externo(
                provedor=self.key,
                agenda=calendar_id,
                ocupa=item.get("transparency") != "transparent"
                and item.get("eventType") not in _NAO_OCUPA,
                de_outra_pessoa=not item.get("organizer", {}).get("self", False),
                link=link if link.startswith(_LINKS) else None,
            ),
        )

    def _corpo(self, evento: Event) -> dict[str, Any]:
        if evento.attendees:
            raise NotSupported("o Age não convida ninguém", provider=self.key)
        if evento.recurrence:
            raise NotSupported("série vai aberta, por data", provider=self.key)

        def ponta(quando: datetime) -> dict[str, str | None]:
            local = quando.astimezone(self._fuso)
            if evento.all_day:
                # Lá o último dia fica de fora: "até 23:59" vira o dia seguinte.
                if quando is evento.end and (
                    local.time() != time(0)
                    or local.date() == evento.start.astimezone(self._fuso).date()
                ):
                    local += timedelta(days=1)
                return {"date": f"{local:%Y-%m-%d}", "dateTime": None, "timeZone": None}
            return {
                "date": None,
                "dateTime": local.isoformat(),
                "timeZone": str(self._fuso),
            }

        return {
            "summary": evento.title,
            "location": evento.location,
            # Sem anotação aqui, a que a pessoa escreveu lá continua lá.
            **({"description": evento.description} if evento.description else {}),
            "start": ponta(evento.start),
            "end": ponta(evento.end),
            # Traz de volta um evento que tinha sido apagado lá.
            "status": "confirmed",
            "extendedProperties": {
                "private": {
                    **({"age": "1"} if evento.source == "age" else {}),
                    "flexibility": evento.flexibility.value,
                }
            },
        }

    async def create_event(self, event: Event) -> Event:
        criado = await self._pede(
            "POST",
            self._eventos(event.calendar_id),
            params={"sendUpdates": "none", "fields": _CAMPOS},
            corpo=_sem_vazios(
                {**self._corpo(event), **({"id": event.id} if event.id else {})}
            ),
        )
        return self._exige(event.calendar_id, criado)

    async def update_event(
        self, event: Event, expected_etag: str | None = None
    ) -> Event:
        if event.id is None:
            raise EventNotFound("update exige id")
        mudado = await self._pede(
            "PATCH",
            self._eventos(event.calendar_id, event.id),
            params={"sendUpdates": "none", "fields": _CAMPOS},
            corpo=self._corpo(event),
            etag=expected_etag,
        )
        return self._exige(event.calendar_id, mudado)

    def _exige(self, calendar_id: str, item: dict[str, Any]) -> Event:
        evento = self._evento(calendar_id, item)
        if evento is None:
            raise CalendarError("o Google não devolveu o evento", provider=self.key)
        return evento

    async def delete_event(
        self, calendar_id: str, event_id: str, expected_etag: str | None = None
    ) -> None:
        try:
            await self._pede(
                "DELETE",
                self._eventos(calendar_id, event_id),
                params={"sendUpdates": "none"},
                etag=expected_etag,
            )
        except EventNotFound:
            return

    async def aclose(self) -> None:
        if self._http is not None:
            await self._http.aclose()
            self._http = None
