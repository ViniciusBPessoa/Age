"""Um retrato do que a API responde, para mover código sem mudá-la.

Um roteiro de uso passa por quase toda rota e compara cada resposta com
`retrato_da_api.json`. Ele não diz o que é certo: diz o que mudou. Quando
a mudança for de propósito, regrave e confira o diff no commit:

    GRAVA_RETRATO=1 pytest tests/integration/test_retrato_da_api.py
"""

from __future__ import annotations

import json
import os
import re
import uuid
from datetime import UTC, datetime
from pathlib import Path

from tests.security.test_autorizacao import (  # noqa: F401
    MARCA,
    V1,
    Banco,
    _interno,
    _povoa,
    banco,
    fila_parada,
    pytestmark,
)
from tests.security.test_seguranca_api import (  # noqa: F401
    _cliente,
    _conta,
    _recursos_limpos,
)

RETRATO = Path(__file__).with_name("retrato_da_api.json")

JAN = {"start": "2027-01-10T00:00:00Z", "end": "2027-01-20T00:00:00Z"}
ESTUDO = {
    "subject": "Cálculo II",
    "topics": [
        {"name": "Integrais", "estimated_min": 120},
        {"name": "Séries", "estimated_min": 90, "prerequisites": ["Integrais"]},
    ],
    "start_from": "2027-02-01T00:00:00Z",
    "deadline": "2027-02-20T00:00:00Z",
}


class Retrato:
    """Anota cada resposta, com ids e horários de agora neutralizados."""

    def __init__(self, cliente, auth: dict, interno: dict) -> None:
        self._c, self._auth, self._interno = cliente, auth, interno
        self._ids: dict[str, str] = {}
        self.linhas: list[dict] = []

    def _neutro(self, texto: str) -> str:
        def nome(m) -> str:
            return self._ids.setdefault(m.group(0), f"<id{len(self._ids) + 1}>")

        texto = re.sub(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", nome, texto)
        texto = re.sub(r"seg-[0-9a-f]{12}@", "<conta>@", texto)
        # Horário do roteiro é redondo; o que tem fração de segundo é o
        # relógio do teste.
        texto = re.sub(
            r"\d{4}-\d\d-\d\dT[\d:]+\.\d+(Z|[+-]\d\d:\d\d)?", "<agora>", texto
        )
        return re.sub(r'"(etag|versao|trace_id)": ?"[^"]*"', r'"\1": "<x>"', texto)

    async def __call__(self, metodo: str, url: str, **kw):
        interna = url.startswith("/internal/")
        r = await self._c.request(
            metodo,
            url if interna else V1 + url,
            headers=self._interno if interna else self._auth,
            **kw,
        )
        pedido = self._neutro(f"{metodo} {url}")
        extra = self._neutro(json.dumps(kw, ensure_ascii=False)) if kw else ""
        corpo = self._neutro(r.text)
        try:
            corpo = json.loads(corpo)
        except ValueError:
            corpo = corpo[:200]
        self.linhas.append(
            {"pedido": f"{pedido} {extra}".strip(), "status": r.status_code, "r": corpo}
        )
        return r


async def _roteiro(f: Retrato, i: dict[str, str]) -> None:
    conv = f"/conversations/{i['conversation_id']}"
    # --- conversas ---
    await f("GET", conv)
    await f("PATCH", conv, json={"title": "Terapia", "target_default": "task"})
    await f("GET", "/conversations", params={"q": "terapia"})
    await f("GET", "/conversations", params={"q": MARCA})
    await f("GET", "/conversations", params={"q": "nada disso"})
    await f("GET", f"{conv}/messages")
    ramo = (await f("POST", f"{conv}/fork")).json()["id"]
    await f("GET", f"/conversations/{ramo}/messages")
    for acao in ("pin", "unpin", "archive", "unarchive"):
        await f("POST", f"/conversations/{ramo}/{acao}")
        await f("GET", f"/conversations/{ramo}")
    await f("GET", "/conversations", params={"limit": 1})
    await f("GET", "/conversations", params={"cursor": "2020-01-01T00:00:00+00:00"})
    await f("GET", "/conversations", params={"cursor": "não é data"})
    await f("DELETE", f"{conv}/messages/{i['message_id']}")
    await f("GET", f"{conv}/messages")
    await f("DELETE", f"/conversations/{ramo}")
    await f("GET", f"/conversations/{ramo}")
    await f("GET", "/conversations")
    await f("POST", f"/conversations/{ramo}/restore")
    await f("GET", "/conversations")
    await f("GET", f"/turns/{i['turn_id']}")
    await f("GET", f"/turns/{uuid.UUID(int=1)}")

    # --- modelos e preferências ---
    await f("GET", "/llm/providers")
    await f("GET", "/llm/credentials")
    await f("GET", "/llm/key-source")
    await f(
        "POST",
        "/llm/credentials",
        json={"provider_key": "mock", "api_key": "sk-99999999", "default_model": "m"},
    )
    invalido = {"provider_key": "x", "api_key": "abcdefgh"}
    await f("POST", "/llm/credentials", json=invalido)
    await f("POST", f"/llm/credentials/{i['credential_id']}/verify")
    await f("DELETE", f"/llm/credentials/{i['credential_id']}")
    await f("GET", "/llm/key-source")
    await f("PUT", "/preferences", json={"session_min": 30, "private_mode": True})
    await f("GET", "/preferences")
    await f("GET", "/usage/summary", params=JAN)
    await f("PATCH", "/auth/me", json={"name": "Outro nome"})
    await f("GET", "/auth/me")

    # --- agenda ---
    await f("GET", "/calendar/calendars")
    await f("GET", "/calendar/events", params=JAN)
    await f("GET", "/calendar/events", params={**JAN, "end": "2027-09-01T00:00:00Z"})
    prova = await f(
        "POST",
        "/calendar/events",
        json={
            "title": "Prova de física",
            "start": "2027-01-13T10:00:00-03:00",
            "end": "2027-01-13T12:00:00-03:00",
            "color": "uva",
        },
    )
    evento = f"/calendar/events/{prova.json()['id']}"
    await f("PATCH", evento, json={"title": "Prova", "color": None})
    await f("PATCH", evento, json={"end": "2027-01-13T09:00:00-03:00"})
    await f("PATCH", f"{evento}/flexibility", json={"flexibility": "semi_flexible"})
    await f("GET", "/calendar/workload", params=JAN)
    await f("GET", "/calendar/free-slots", params={**JAN, "duration_min": 60})
    await f("GET", "/calendar/external-changes")

    # --- planos ---
    plano = f"/plans/{i['plan_id']}"
    await f("GET", "/plans")
    await f("GET", plano)
    await f("GET", "/internal/calendar/pending-proposals", params=JAN)
    item = f"/plans/items/{i['item_id']}"
    novo = {"start": "2027-01-12T18:00:00-03:00", "end": "2027-01-12T19:00:00-03:00"}
    await f("PATCH", item, json=novo)
    await f("POST", f"{plano}/apply", json={"versoes": {}})
    await f("POST", f"{plano}/apply", json={})
    await f("POST", f"{plano}/apply", json={})
    await f("GET", plano)
    await f("GET", "/calendar/events", params=JAN)
    await f("POST", f"{plano}/undo")
    await f("POST", f"{plano}/undo")
    await f("GET", "/plans", params={"status_filter": "all"})

    # --- tarefas ---
    tarefa = f"/tasks/{i['task_id']}"
    await f("GET", "/tasks/lists")
    await f("POST", "/tasks/lists", json={"name": "  "})
    await f(
        "PATCH",
        tarefa,
        json={"priority": "high", "due_date": "2027-01-15", "labels": ["a", "b"]},
    )
    outra = await f("POST", "/tasks", json={"title": "Ler", "list_id": i["list_id"]})
    ordem = {"list_id": i["list_id"], "ordered_ids": [outra.json()["id"], i["task_id"]]}
    await f("POST", "/tasks/reorder", json=ordem)
    await f("GET", "/tasks")
    reserva = await f(
        "POST",
        f"{tarefa}/schedule",
        json={"start": "2027-01-14T14:00:00Z", "end": "2027-01-14T15:00:00Z"},
    )
    pid = reserva.json()["plan_id"]
    await f("GET", f"/plans/{pid}")
    await f("POST", f"/plans/{pid}/apply", json={})
    await f("GET", f"{tarefa}/links")
    await f("GET", "/tasks/overview", params={"horizon_days": 60})
    await f("POST", f"{tarefa}/complete")
    await f("POST", f"{tarefa}/reopen")
    await f("DELETE", f"/tasks/{outra.json()['id']}")
    await f("GET", "/tasks", params={"status": "all"})

    # --- estudo ---
    await f("POST", "/study/plan/preview", json=ESTUDO)
    criado = await f("POST", "/study/subjects", json=ESTUDO)
    await f("GET", f"/study/subjects/{criado.json()['subject_id']}")
    await f("POST", f"/study/sessions/{i['session_id']}/mark", json={"status": "done"})
    await f("GET", "/study/subjects")
    gosto = {"key": "no_weekend_study", "value": True}
    await f("PUT", "/study/preferences/learned", json=gosto)
    await f("GET", "/study/preferences/learned")

    # --- rotinas ---
    rotina = f"/routines/{i['routine_id']}"
    serie = {
        "title": "Academia",
        "rrule": "FREQ=WEEKLY;BYDAY=MO,WE",
        "duration_min": 60,
        "started_at": "2027-01-04T19:00:00-03:00",
    }
    await f("GET", "/routines")
    await f("POST", "/routines/preview", json=serie)
    await f("POST", "/routines/preview", json={**serie, "rrule": "FREQ=MINUTELY"})
    await f("GET", f"{rotina}/occurrences")
    marca = {"scheduled_start": "2027-01-02T10:00:00Z", "status": "done"}
    await f("POST", f"{rotina}/mark", json={**marca, "actual_min": 25})
    fev = {"from": "2027-01-01T00:00:00Z", "to": "2027-02-01T00:00:00Z"}
    await f("GET", f"{rotina}/adherence", params=fev)
    await f("GET", "/reports/period", params=JAN)
    await f("PATCH", rotina, params={"paused": "true"})
    await f("DELETE", rotina)
    await f("GET", "/routines", params={"include_ended": "true"})

    # --- o worker ---
    await f("GET", "/internal/calendar/events", params=JAN)
    await f("GET", "/internal/calendar/workload", params=JAN)
    await f(
        "GET", "/internal/calendar/free-slots", params={**JAN, "duration_min": 45}
    )
    ids = {"ids": f"{i['event_id']},nao-existe"}
    await f("GET", "/internal/calendar/resolve-events", params=ids)
    await f("GET", "/internal/tasks/list")
    await f("GET", "/internal/tasks/lists")
    await f("GET", "/internal/study/progress")
    await f("GET", "/internal/routines/list")
    await f("POST", f"/plans/{i['plan_id']}/reject")
    await f("POST", "/internal/calendar/discard-proposals", json=JAN)
    await f("POST", "/internal/calendar/apply-proposals", json=JAN)

    # --- privacidade, por último ---
    await f("GET", "/privacy/limits")
    await f("GET", "/privacy/deletion-preview")
    await f("GET", "/privacy/deletion-preview", params={"scope": "account"})
    await f("GET", "/privacy/export")
    await f("POST", "/privacy/delete-history")
    await f("GET", "/conversations")
    await f("POST", "/privacy/delete-account", json={"confirm_email": "a@b.c"})


# Aderência, próxima ocorrência, atraso e "já passou" contam a partir de agora:
# com o relógio de verdade, o retrato valia só até a data do roteiro passar. As
# sessões e o login ficam de fora, porque o token tem de valer na hora do teste.
#
# O microssegundo é o que faz `_neutro` reconhecer este relógio como "agora".
AGORA = datetime(2026, 12, 22, 7, 46, 0, 1, tzinfo=UTC)
COM_RELOGIO = (
    "app.api.tasks",
    "app.api.routines",
    "app.api.internal.routines",
    "app.domain.plan_diff",
    "app.services.plan_store",
    "app.services.study",
    "app.services.tasks",
)


class _RelogioParado(datetime):
    @classmethod
    def now(cls, tz=None):
        return AGORA.astimezone(tz)


async def test_a_api_responde_como_antes(
    banco: Banco,  # noqa: F811
    fila_parada,  # noqa: F811
    monkeypatch,
) -> None:
    for modulo in COM_RELOGIO:
        monkeypatch.setattr(f"{modulo}.datetime", _RelogioParado)
    async with _cliente() as c:
        auth = await _conta(c)
        i = await _povoa(c, auth, banco)
        f = Retrato(c, auth, _interno(i["user_id"]))
        await _roteiro(f, i)

    atual = f.linhas
    if os.getenv("GRAVA_RETRATO"):
        RETRATO.write_text(
            json.dumps(atual, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
        )
    esperado = json.loads(RETRATO.read_text(encoding="utf-8"))
    assert [x["pedido"] for x in atual] == [x["pedido"] for x in esperado]
    mudou = [a for a, e in zip(atual, esperado, strict=True) if a != e]
    assert mudou == []
