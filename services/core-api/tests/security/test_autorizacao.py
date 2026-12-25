"""Toda rota da API, atacada com a conta de outra pessoa.

`ROTAS` lista todas as rotas do OpenAPI. Rota nova fora da lista quebra
`test_toda_rota_esta_na_lista`, então ninguém publica uma rota sem dizer
como ela se protege:

- `PUBLICA`: não exige login.
- `PROPRIA`: só mexe na conta do token e não recebe id nenhum. O teste
  confere no OpenAPI que não recebe mesmo.
- `Alheia(...)`: recebe id. A conta B chama com os ids da conta A.

O ataque passa se três coisas forem verdade: a resposta é igual à de um
id que não existe (não dá para descobrir o que é de outra pessoa), nada
da conta A mudou no banco inteiro, e nada da conta B aponta para A.
"""

from __future__ import annotations

import json
import os
import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from age_contracts.servico import AI_WORKER, CORE_API, claims_de_servico
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.adapters import google_oauth
from app.core.config import get_settings
from app.main import app
from app.ports.calendar import CalendarRef
from app.repositories import conexoes
from tests.security.aparelho import aparelho_de_teste
from tests.security.test_aprovacao_de_plano import _item
from tests.security.test_seguranca_api import (  # noqa: F401
    _cliente,
    _conta,
    _recursos_limpos,
)

pytestmark = pytest.mark.skipif(
    not (os.getenv("DATABASE_URL") and os.getenv("MIGRATION_DATABASE_URL")),
    reason="precisa do Postgres, do Redis e do dono das tabelas",
)

MARCA = "segredo-da-conta-A"
JANELA = {"start": "2027-01-10T00:00:00Z", "end": "2027-01-20T00:00:00Z"}
HORARIO = {"start": "2027-01-15T14:00:00Z", "end": "2027-01-15T15:00:00Z"}

PUBLICA = "publica"
PROPRIA = "propria"


@dataclass(frozen=True)
class Alheia:
    """`corpo` e `query` recebem os ids do alvo."""

    corpo: Callable[[dict], dict] | None = None
    query: Callable[[dict], dict] | None = None


def _corpo(**campos) -> Alheia:
    return Alheia(corpo=lambda _i: campos)


_SEM_CORPO = Alheia()
V1 = "/api/v1"
POMODORO = "/api/integracoes/pomodoro/v1"

ROTAS: dict[str, object] = {
    "GET /": PUBLICA,
    "GET /healthz": PUBLICA,
    "GET /readyz": PUBLICA,
    # --- conta ---
    f"POST {V1}/auth/register": PUBLICA,
    f"POST {V1}/auth/login": PUBLICA,
    f"POST {V1}/auth/refresh": PUBLICA,
    f"POST {V1}/auth/logout": PUBLICA,
    f"POST {V1}/auth/password/forgot": PUBLICA,
    f"POST {V1}/auth/password/reset": PUBLICA,
    f"GET {V1}/auth/me": PROPRIA,
    f"PATCH {V1}/auth/me": PROPRIA,
    f"GET {V1}/auth/sessions": PROPRIA,
    f"DELETE {V1}/auth/sessions/{{session_id}}": _SEM_CORPO,
    # --- modelos ---
    f"GET {V1}/llm/providers": PROPRIA,
    f"GET {V1}/llm/key-source": PROPRIA,
    f"GET {V1}/llm/credentials": PROPRIA,
    f"POST {V1}/llm/credentials": PROPRIA,
    f"POST {V1}/llm/credentials/{{credential_id}}/verify": _SEM_CORPO,
    f"DELETE {V1}/llm/credentials/{{credential_id}}": _SEM_CORPO,
    f"GET {V1}/preferences": PROPRIA,
    f"PUT {V1}/preferences": PROPRIA,
    f"GET {V1}/usage/summary": PROPRIA,
    # --- agenda ---
    f"GET {V1}/calendar/calendars": PROPRIA,
    f"GET {V1}/calendar/events": PROPRIA,
    f"GET {V1}/calendar/events/search": PROPRIA,
    f"POST {V1}/calendar/events": Alheia(
        corpo=lambda i: {"title": "x", "calendar_id": i["calendar_id"], **HORARIO}
    ),
    f"PATCH {V1}/calendar/events/{{event_id}}": _corpo(title="invadido"),
    f"PATCH {V1}/calendar/events/{{event_id}}/flexibility": _corpo(flexibility="fixed"),
    f"DELETE {V1}/calendar/events/{{event_id}}": _SEM_CORPO,
    f"POST {V1}/calendar/events/{{event_id}}/restore": _SEM_CORPO,
    f"GET {V1}/calendar/connections": PROPRIA,
    f"POST {V1}/calendar/connect/google/start": PROPRIA,
    f"POST {V1}/calendar/connect/google/complete": PROPRIA,
    f"PATCH {V1}/calendar/external/{{google_calendar_id}}": _corpo(read=False),
    f"POST {V1}/calendar/connections/{{connection_id}}/sync": _SEM_CORPO,
    f"PUT {V1}/calendar/connections/{{connection_id}}/mirror": _corpo(enabled=True),
    f"DELETE {V1}/calendar/connections/{{connection_id}}": _SEM_CORPO,
    f"GET {V1}/calendar/free-slots": PROPRIA,
    f"GET {V1}/calendar/workload": PROPRIA,
    f"GET {V1}/calendar/external-changes": PROPRIA,
    # --- planos ---
    f"GET {V1}/plans": PROPRIA,
    f"GET {V1}/plans/{{plan_id}}": _SEM_CORPO,
    f"POST {V1}/plans/{{plan_id}}/apply": Alheia(
        corpo=lambda i: {"item_ids": [i["item_id"]]}
    ),
    f"POST {V1}/plans/{{plan_id}}/reject": _SEM_CORPO,
    f"POST {V1}/plans/{{plan_id}}/undo": _SEM_CORPO,
    f"DELETE {V1}/plans/items/{{item_id}}": _SEM_CORPO,
    f"PATCH {V1}/plans/items/{{item_id}}": _corpo(**HORARIO),
    # --- estudo ---
    f"POST {V1}/study/plan/preview": PROPRIA,
    f"GET {V1}/study/subjects": PROPRIA,
    f"POST {V1}/study/subjects": Alheia(
        corpo=lambda i: {
            "subject": "x",
            "topics": [{"name": "t", "estimated_min": 60}],
            "plan_id": i["plan_id"],
        }
    ),
    f"GET {V1}/study/subjects/{{subject_id}}": _SEM_CORPO,
    f"GET {V1}/study/sessions/pending": PROPRIA,
    f"GET {V1}/study/exams": PROPRIA,
    f"GET {V1}/reminders": PROPRIA,
    f"PUT {V1}/reminders": PROPRIA,
    f"POST {V1}/reminders/devices": PROPRIA,
    f"DELETE {V1}/reminders/devices/{{device_id}}": _SEM_CORPO,
    f"POST {V1}/reminders/test": PROPRIA,
    f"POST {V1}/study/exams": PROPRIA,
    f"PATCH {V1}/study/exams/{{exam_id}}": _corpo(subject="invadida"),
    f"DELETE {V1}/study/exams/{{exam_id}}": _SEM_CORPO,
    f"POST {V1}/study/sessions/{{session_id}}/mark": _corpo(status="done"),
    f"GET {V1}/study/preferences/learned": PROPRIA,
    f"PUT {V1}/study/preferences/learned": PROPRIA,
    # --- tarefas ---
    f"GET {V1}/tasks/lists": PROPRIA,
    f"POST {V1}/tasks/lists": PROPRIA,
    f"GET {V1}/tasks": PROPRIA,
    f"POST {V1}/tasks": Alheia(
        corpo=lambda i: {"title": "x", "list_id": i["list_id"]}
    ),
    f"GET {V1}/tasks/overview": PROPRIA,
    f"PATCH {V1}/tasks/{{task_id}}": _corpo(title="invadida"),
    f"DELETE {V1}/tasks/{{task_id}}": _SEM_CORPO,
    f"POST {V1}/tasks/{{task_id}}/complete": _SEM_CORPO,
    f"POST {V1}/tasks/{{task_id}}/reopen": _SEM_CORPO,
    f"POST {V1}/tasks/reorder": Alheia(
        corpo=lambda i: {"list_id": i["list_id"], "ordered_ids": [i["task_id"]]}
    ),
    f"POST {V1}/tasks/{{task_id}}/schedule": _corpo(**HORARIO),
    f"GET {V1}/tasks/{{task_id}}/links": _SEM_CORPO,
    # --- rotinas ---
    f"GET {V1}/routines": PROPRIA,
    f"POST {V1}/routines": PROPRIA,
    f"POST {V1}/routines/preview": PROPRIA,
    f"PATCH {V1}/routines/{{routine_id}}": Alheia(query=lambda _i: {"paused": "true"}),
    f"DELETE {V1}/routines/{{routine_id}}": _SEM_CORPO,
    f"GET {V1}/routines/{{routine_id}}/occurrences": _SEM_CORPO,
    f"POST {V1}/routines/{{routine_id}}/mark": _corpo(
        scheduled_start="2027-01-11T10:00:00Z", status="done"
    ),
    f"GET {V1}/routines/{{routine_id}}/adherence": _SEM_CORPO,
    f"POST {V1}/routines/{{routine_id}}/materialize": _SEM_CORPO,
    f"GET {V1}/reports/period": PROPRIA,
    # --- privacidade ---
    f"GET {V1}/privacy/limits": PROPRIA,
    f"GET {V1}/privacy/deletion-preview": PROPRIA,
    f"GET {V1}/privacy/export": PROPRIA,
    f"POST {V1}/privacy/delete-history": PROPRIA,
    f"POST {V1}/privacy/delete-account": PROPRIA,
    # --- conversas ---
    f"POST {V1}/attachments": PROPRIA,
    f"GET {V1}/attachments/{{attachment_id}}/content": _SEM_CORPO,
    f"GET {V1}/conversations": PROPRIA,
    f"POST {V1}/conversations": PROPRIA,
    f"GET {V1}/conversations/{{conversation_id}}": _SEM_CORPO,
    f"PATCH {V1}/conversations/{{conversation_id}}": _corpo(title="invadida"),
    f"DELETE {V1}/conversations/{{conversation_id}}": _SEM_CORPO,
    f"POST {V1}/conversations/{{conversation_id}}/archive": _SEM_CORPO,
    f"POST {V1}/conversations/{{conversation_id}}/unarchive": _SEM_CORPO,
    f"POST {V1}/conversations/{{conversation_id}}/pin": _SEM_CORPO,
    f"POST {V1}/conversations/{{conversation_id}}/unpin": _SEM_CORPO,
    f"POST {V1}/conversations/{{conversation_id}}/restore": _SEM_CORPO,
    f"POST {V1}/conversations/{{conversation_id}}/fork": Alheia(
        query=lambda i: {"up_to_message_id": i["message_id"]}
    ),
    f"GET {V1}/conversations/{{conversation_id}}/messages": _SEM_CORPO,
    f"POST {V1}/conversations/{{conversation_id}}/messages": _corpo(content="oi"),
    f"DELETE {V1}/conversations/{{conversation_id}}/messages/{{message_id}}": (
        _SEM_CORPO
    ),
    f"GET {V1}/turns/{{turn_id}}/stream": _SEM_CORPO,
    f"GET {V1}/turns/{{turn_id}}": _SEM_CORPO,
    f"POST {V1}/turns/{{turn_id}}/cancel": _SEM_CORPO,
    # --- Pomodoro: a tela, e o contrato com o token dele, em nome de B ---
    f"GET {V1}/pomodoro/connection": PROPRIA,
    f"POST {V1}/pomodoro/connection": PROPRIA,
    f"DELETE {V1}/pomodoro/connection": PROPRIA,
    f"GET {POMODORO}/itens": PROPRIA,
    f"PUT {POMODORO}/focos/{{foco_id}}": Alheia(
        corpo=lambda i: {
            "item_id": i["session_id"],
            "item_tipo": "sessao_estudo",
            "inicio": HORARIO["start"],
            "fim": HORARIO["end"],
            "segundos": 60,
            "completo": True,
        }
    ),
    f"DELETE {POMODORO}/focos/{{foco_id}}": _SEM_CORPO,
    f"POST {POMODORO}/itens/{{tipo}}/{{item_id}}/concluir": _corpo(segundos_reais=60),
    # Diagnóstico, sem dado de ninguém. Não existe em produção:
    # `test_echo_nao_existe_em_producao`.
    f"POST {V1}/echo": PUBLICA,
    f"GET {V1}/echo/{{turn_id}}/stream": PUBLICA,
    f"GET {V1}/echo/{{turn_id}}": PUBLICA,
    # --- internas: o token do worker, em nome de B ---
    "GET /internal/calendar/events": PROPRIA,
    "GET /internal/calendar/resolve-events": Alheia(
        query=lambda i: {"ids": f"{i['event_id']}"}
    ),
    "GET /internal/calendar/free-slots": PROPRIA,
    "GET /internal/calendar/workload": PROPRIA,
    "GET /internal/calendar/pending-proposals": PROPRIA,
    "POST /internal/calendar/discard-proposals": PROPRIA,
    "POST /internal/calendar/apply-proposals": PROPRIA,
    "POST /internal/study/plan": PROPRIA,
    "GET /internal/study/progress": PROPRIA,
    "GET /internal/study/exams": PROPRIA,
    "POST /internal/study/mark": Alheia(
        corpo=lambda i: {"session_id": i["session_id"], "status": "done"}
    ),
    "POST /internal/study/preference": PROPRIA,
    "GET /internal/tasks/overview": PROPRIA,
    "GET /internal/tasks/list": PROPRIA,
    "GET /internal/tasks/lists": PROPRIA,
    "GET /internal/routines/list": PROPRIA,
    "GET /internal/routines/adherence": PROPRIA,
    "GET /internal/routines/report": PROPRIA,
    "GET /internal/routines/external-changes": PROPRIA,
    "POST /internal/routines/{routine_id}/mark": _corpo(
        scheduled_start="2027-01-11T10:00:00Z", status="done"
    ),
    "POST /internal/routines/external-change": Alheia(
        corpo=lambda i: {
            "change_kind": "moved",
            "event_ref_kind": "local_events",
            "event_ref_id": i["event_id"],
            **{"starts_at": HORARIO["start"], "ends_at": HORARIO["end"]},
        }
    ),
}

# `external-change` guarda o id que o worker informou, sem ler o evento.
# É um registro na conta de B; não alcança a de A.
_GUARDA_ID_SEM_LER = {"POST /internal/routines/external-change"}


def _openapi() -> dict[str, dict]:
    return {
        f"{metodo.upper()} {caminho}": op
        for caminho, metodos in app.openapi()["paths"].items()
        for metodo, op in metodos.items()
    }


# ---------------------------------------------------------------
# A lista está completa e honesta
# ---------------------------------------------------------------
def test_toda_rota_esta_na_lista() -> None:
    novas = set(_openapi()) - set(ROTAS)
    assert not novas, (
        "rota sem teste de autorização; classifique em ROTAS:\n" + "\n".join(novas)
    )
    assert not set(ROTAS) - set(_openapi()), "rota que não existe mais"


def _campos_de_id(op: dict) -> set[str]:
    defs = app.openapi()["components"]["schemas"]
    achados: set[str] = set()

    def anda(no: dict, nome: str, vistos: frozenset) -> None:
        if "$ref" in no:
            ref = no["$ref"].split("/")[-1]
            if ref not in vistos:
                anda(defs[ref], nome, vistos | {ref})
            return
        if no.get("format") == "uuid" or re.search(r"_ids?$", nome):
            achados.add(nome)
        for chave in ("anyOf", "allOf", "oneOf"):
            for ramo in no.get(chave, []):
                anda(ramo, nome, vistos)
        if "items" in no:
            anda(no["items"], nome, vistos)
        for campo, valor in no.get("properties", {}).items():
            anda(valor, campo, vistos)

    for p in op.get("parameters", []):
        if p["in"] != "header":
            anda(p["schema"], p["name"], frozenset())
    for c in op.get("requestBody", {}).get("content", {}).values():
        anda(c["schema"], "", frozenset())
    return achados


@pytest.mark.parametrize("rota", [r for r, t in ROTAS.items() if t == PROPRIA])
def test_rota_propria_nao_recebe_id(rota: str) -> None:
    assert _campos_de_id(_openapi()[rota]) == set(), "troque PROPRIA por Alheia(...)"


async def test_rota_sem_login_responde_401() -> None:
    async with _cliente() as c:
        abertas = []
        for rota, tipo in ROTAS.items():
            if tipo == PUBLICA:
                continue
            metodo, caminho = rota.split(" ")
            url = re.sub(r"\{\w+\}", str(uuid.uuid4()), caminho)
            r = await c.request(metodo, url)
            if r.status_code != 401:
                abertas.append(f"{rota}: {r.status_code}")
    assert abertas == []


def test_echo_nao_existe_em_producao() -> None:
    import subprocess
    import sys

    codigo = (
        "from app.main import app; "
        "print([p for p in app.openapi()['paths'] if 'echo' in p])"
    )
    r = subprocess.run(
        [sys.executable, "-c", codigo],
        env={**os.environ, "ENVIRONMENT": "production"},
        capture_output=True,
        text=True,
        check=True,
    )
    assert r.stdout.strip().endswith("[]")


# ---------------------------------------------------------------
# O ataque
# ---------------------------------------------------------------
class _FilaParada:
    async def enqueue_job(self, *_a, **_k) -> None:
        return None


@pytest.fixture
def fila_parada(monkeypatch):
    async def _arq():
        return _FilaParada()

    monkeypatch.setattr("app.services.conversations.mensagens.get_arq", _arq)


async def _credenciais(c, auth: dict, uid: str) -> Callable[[str], dict[str, str]]:
    """O que B usa em cada rota: o login, o token do worker ou o do Pomodoro."""
    r = await c.post(f"{V1}/pomodoro/connection", headers=auth)
    pomodoro = {"Authorization": f"Bearer {r.json()['token']}"}

    def escolhe(rota: str) -> dict[str, str]:
        if "/internal/" in rota:
            return _interno(uid)
        return pomodoro if POMODORO in rota else auth

    return escolhe


def _interno(uid: str) -> dict[str, str]:
    token = jwt.encode(
        claims_de_servico(emissor=AI_WORKER, destino=CORE_API, user_id=uuid.UUID(uid)),
        get_settings().chave_worker_para_core,
        algorithm="HS256",
    )
    return {"Authorization": f"Bearer {token}"}


class Banco:
    """O banco inteiro, visto como o dono das tabelas, por conta."""

    def __init__(self) -> None:
        self._engine = create_async_engine(os.environ["MIGRATION_DATABASE_URL"])

    async def fechar(self) -> None:
        await self._engine.dispose()

    async def tudo_de(self, uid: str) -> dict[str, list[str]]:
        async with self._engine.begin() as conn:
            await conn.execute(
                text("SELECT set_config('app.user_id', :u, true)"), {"u": uid}
            )
            tabelas = (
                await conn.execute(
                    text(
                        "SELECT n.nspname || '.' || c.relname FROM pg_class c "
                        "JOIN pg_namespace n ON n.oid = c.relnamespace "
                        "JOIN pg_attribute a ON a.attrelid = c.oid "
                        "WHERE c.relkind = 'r' AND n.nspname IN ('core', 'ai') "
                        "AND a.attname = 'user_id' ORDER BY 1"
                    )
                )
            ).scalars()
            partes = [
                f"SELECT '{t}' AS t, x::text AS linha FROM {t} x WHERE user_id = :u"
                for t in tabelas
            ]
            partes.append(
                "SELECT 'core.users', x::text FROM core.users x WHERE id = :u"
            )
            linhas = await conn.execute(
                text(" UNION ALL ".join(partes) + " ORDER BY 1, 2"), {"u": uid}
            )
            saida: dict[str, list[str]] = {}
            for tabela, linha in linhas:
                saida.setdefault(tabela, []).append(linha)
            return saida

    async def um(self, uid: str, sql: str) -> str:
        async with self._engine.begin() as conn:
            await conn.execute(
                text("SELECT set_config('app.user_id', :u, true)"), {"u": uid}
            )
            return str((await conn.execute(text(sql))).scalar_one())


@pytest.fixture
async def banco():
    b = Banco()
    yield b
    await b.fechar()


async def _povoa(c, auth, banco: Banco) -> dict[str, str]:
    """Uma conta com um de cada, e os ids de tudo."""
    from app.core.db import user_session
    from app.services.plan_store import build_plan_from_items

    async def ok(metodo, url, **kw):
        r = await c.request(metodo, f"{V1}{url}", headers=auth, **kw)
        assert r.status_code < 300, f"{metodo} {url}: {r.text}"
        return r.json() if r.content else None

    i: dict[str, str] = {"user_id": (await ok("GET", "/auth/me"))["id"]}
    evento = await ok("POST", "/calendar/events", json={"title": MARCA, **HORARIO})
    i["event_id"], i["calendar_id"] = evento["id"], evento["calendar_id"]
    lista = await ok("POST", "/tasks/lists", json={"name": MARCA})
    i["list_id"] = lista["id"]
    tarefa = await ok(
        "POST", "/tasks", json={"title": MARCA, "list_id": lista["id"]}
    )
    i["task_id"] = tarefa["id"]
    assunto = await ok(
        "POST",
        "/study/subjects",
        json={"subject": MARCA, "topics": [{"name": MARCA, "estimated_min": 60}]},
    )
    i["subject_id"] = assunto["subject_id"]
    i["session_id"] = await banco.um(
        i["user_id"], "SELECT id FROM core.study_sessions LIMIT 1"
    )
    ligado = await ok(
        "POST",
        "/reminders/devices",
        json={**aparelho_de_teste(MARCA), "label": MARCA},
    )
    i["device_id"] = ligado["devices"][0]["id"]
    dia = datetime.now(UTC) + timedelta(days=30)
    prova = await ok(
        "POST",
        "/study/exams",
        json={
            "subject": MARCA,
            "start": dia.isoformat(),
            "end": (dia + timedelta(hours=2)).isoformat(),
        },
    )
    i["exam_id"] = prova["id"]
    async with user_session(uuid.UUID(i["user_id"])) as db:
        conexao = await conexoes.gravar(
            db,
            uuid.UUID(i["user_id"]),
            provedor="google",
            conta=f"{MARCA}@exemplo.com",
            credencial=b"x",
            escopos=[google_oauth.ESPELHAR],
        )
        await conexoes.guardar_agendas(
            db,
            uuid.UUID(i["user_id"]),
            conexao,
            [CalendarRef(id="a", name=MARCA, timezone="UTC", is_primary=True)],
        )
        i["connection_id"] = str(conexao)
        (agenda,) = await conexoes.selecoes(db, uuid.UUID(i["user_id"]))
        i["google_calendar_id"] = str(agenda.id)
    # O contrato do Pomodoro chama de `item_id`; aqui, a sessão de estudo.
    i["foco_id"] = str(uuid.uuid4())
    i["login_session_id"] = await banco.um(
        i["user_id"], "SELECT id FROM core.sessions LIMIT 1"
    )
    rotina = await ok(
        "POST",
        "/routines",
        json={
            "title": MARCA,
            "rrule": "FREQ=DAILY",
            "duration_min": 30,
            "started_at": "2027-01-01T10:00:00Z",
        },
    )
    i["routine_id"] = rotina["id"]
    cred = await ok(
        "POST", "/llm/credentials", json={"provider_key": "mock", "api_key": MARCA}
    )
    i["credential_id"] = cred["id"]
    anexos = [
        await ok(
            "POST",
            "/attachments",
            files={"file": (f"{MARCA}.png", _PNG, "image/png")},
        )
        for _ in range(2)
    ]
    i["attachment_id"], i["loose_attachment_id"] = anexos[0]["id"], anexos[1]["id"]
    conversa = await ok("POST", "/conversations", json={"title": MARCA})
    i["conversation_id"] = conversa["id"]
    turno = await ok(
        "POST",
        f"/conversations/{conversa['id']}/messages",
        json={"content": MARCA, "attachment_ids": [i["attachment_id"]]},
    )
    i["turn_id"], i["message_id"] = turno["turn_id"], turno["message_id"]
    uid = uuid.UUID(i["user_id"])
    async with user_session(uid) as db:
        i["plan_id"] = str(
            await build_plan_from_items(db, uid, summary=MARCA, raw_items=[_item(16)])
        )
    plano = await ok("GET", f"/plans/{i['plan_id']}")
    i["item_id"] = plano["items"][0]["id"]
    return i


_PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
    "0000000d49444154789c6360606060000000050001a5f645400000000049454e44ae426082"
)


def _pedido(rota: str, tipo: Alheia, ids: dict[str, str]) -> tuple[str, str, dict]:
    metodo, caminho = rota.split(" ")
    # `session_id` é login em /auth e sessão de estudo em /study.
    do_caminho = dict(ids)
    if "/auth/" in caminho:
        do_caminho["session_id"] = ids["login_session_id"]
    if POMODORO in caminho:
        do_caminho |= {"tipo": "sessao_estudo", "item_id": ids["session_id"]}
    kw: dict = {}
    if tipo.corpo:
        kw["json"] = tipo.corpo(ids)
    if tipo.query:
        kw["params"] = tipo.query(ids)
    return metodo, caminho.format(**do_caminho), kw


def _neutro(r, ids: dict[str, str]) -> tuple[int, str]:
    """A resposta sem os ids do pedido, para comparar uma com a outra."""
    corpo = r.text
    for valor in ids.values():
        corpo = corpo.replace(valor, "<id>")
    # O id de uma linha recém-criada na conta de B também muda.
    corpo = re.sub(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}", "<id>", corpo)
    return r.status_code, corpo


async def _povoa_com_foco(c, auth, banco: Banco) -> dict[str, str]:
    """A conta de `_povoa` com um foco gravado.

    Fica fora de `_povoa` porque o retrato da API parte dela, e um foco
    mudaria as respostas que ele guarda.
    """
    from app.core.db import user_session
    from app.domain.pomodoro import TipoDeItem
    from app.services.pomodoro import registrar_foco

    i = await _povoa(c, auth, banco)
    async with user_session(uuid.UUID(i["user_id"])) as db:
        await registrar_foco(
            db,
            uuid.UUID(i["user_id"]),
            uuid.UUID(i["foco_id"]),
            item_tipo=TipoDeItem.SESSAO,
            item_id=i["session_id"],
            inicio=datetime.fromisoformat(HORARIO["start"]),
            fim=datetime.fromisoformat(HORARIO["end"]),
            segundos=60,
            completo=True,
        )
    return i


async def test_ids_de_outra_conta_nao_valem_em_rota_nenhuma(
    banco, fila_parada
) -> None:
    async with _cliente() as c:
        auth_a, auth_b = await _conta(c), await _conta(c)
        a = await _povoa_com_foco(c, auth_a, banco)
        b = await _povoa_com_foco(c, auth_b, banco)
        credencial = await _credenciais(c, auth_b, b["user_id"])
        antes = await banco.tudo_de(a["user_id"])
        assert MARCA in json.dumps(antes)

        falhas = []
        for rota, tipo in ROTAS.items():
            if not isinstance(tipo, Alheia):
                continue
            auth = credencial(rota)
            respostas = []
            for ids in (a, {k: str(uuid.uuid4()) for k in a}):
                metodo, url, kw = _pedido(rota, tipo, ids)
                r = await c.request(metodo, url, headers=auth, **kw)
                respostas.append(_neutro(r, ids))
                if r.status_code >= 500:
                    falhas.append(f"{rota}: {r.status_code}")
                if ids is a and MARCA in r.text:
                    falhas.append(f"{rota}: devolveu dado de A")
            if respostas[0] != respostas[1]:
                falhas.append(f"{rota}: revela que o id existe {respostas}")
            if await banco.tudo_de(a["user_id"]) != antes:
                falhas.append(f"{rota}: mudou dado de A")
                antes = await banco.tudo_de(a["user_id"])
            if rota in _GUARDA_ID_SEM_LER:
                continue
            falhas += [
                f"{rota}: B passou a apontar para {nome} de A"
                for nome in await _aponta_para(banco, b, a)
            ]
        assert falhas == []


async def _aponta_para(banco: Banco, b: dict, a: dict) -> set[str]:
    de_b = json.dumps(await banco.tudo_de(b["user_id"]))
    return {nome for nome, valor in a.items() if valor in de_b}


async def test_nenhuma_leitura_de_b_traz_algo_de_a(banco, fila_parada) -> None:
    async with _cliente() as c:
        auth_a, auth_b = await _conta(c), await _conta(c)
        a = await _povoa_com_foco(c, auth_a, banco)
        id_b = (await c.get(f"{V1}/auth/me", headers=auth_b)).json()["id"]
        query = {**JANELA, "duration_min": 30, "from": JANELA["start"]}
        query["to"] = JANELA["end"]
        query["q"] = MARCA
        query |= {"inicio": JANELA["start"], "fim": JANELA["end"]}
        credencial = await _credenciais(c, auth_b, id_b)
        lidas = 0
        for rota, tipo in ROTAS.items():
            metodo, caminho = rota.split(" ")
            if metodo != "GET" or tipo != PROPRIA:
                continue
            r = await c.get(caminho, params=query, headers=credencial(rota))
            assert r.status_code == 200, f"{rota}: {r.text}"
            assert MARCA not in r.text, rota
            assert not [k for k, v in a.items() if v in r.text], rota
            lidas += 1
        assert lidas > 25


async def test_ids_aninhados_de_a_dentro_do_que_e_de_b(banco, fila_parada) -> None:
    """O recurso de fora é de B, e o de dentro é de A."""
    from app.core.db import user_session
    from app.services.plan_store import build_plan_from_items

    async with _cliente() as c:
        auth_a, auth_b = await _conta(c), await _conta(c)
        a = await _povoa_com_foco(c, auth_a, banco)
        b = await _povoa_com_foco(c, auth_b, banco)
        antes = await banco.tudo_de(a["user_id"])
        conv_b = f"{V1}/conversations/{b['conversation_id']}"

        async def tenta(metodo, url, **kw) -> int:
            r = await c.request(metodo, url, headers=auth_b, **kw)
            assert r.status_code < 500, f"{metodo} {url}: {r.text}"
            assert MARCA not in r.text or a["user_id"] not in r.text
            assert await banco.tudo_de(a["user_id"]) == antes, f"{metodo} {url}"
            assert await _aponta_para(banco, b, a) == set(), f"{metodo} {url}"
            return r.status_code

        await tenta("DELETE", f"{conv_b}/messages/{a['message_id']}")
        await tenta(
            "POST", f"{conv_b}/fork", params={"up_to_message_id": a["message_id"]}
        )
        envia = f"{conv_b}/messages"
        for anexo in ("attachment_id", "loose_attachment_id"):
            corpo = {"content": "x", "attachment_ids": [a[anexo]]}
            assert await tenta("POST", envia, json=corpo) == 422
        corpo = {"content": "x", "client_turn_id": a["turn_id"]}
        assert await tenta("POST", envia, json=corpo) == 409
        corpo = {"item_ids": [a["item_id"]], "versoes": {a["item_id"]: "x"}}
        plano_b = f"{V1}/plans/{b['plan_id']}"
        assert await tenta("POST", f"{plano_b}/apply", json=corpo) == 409
        tarefa_b = f"{V1}/tasks/{b['task_id']}"
        await tenta("PATCH", tarefa_b, json={"list_id": a["list_id"]})
        for lista in (a["list_id"], b["list_id"]):
            await tenta(
                "POST",
                f"{V1}/tasks/reorder",
                json={"list_id": lista, "ordered_ids": [a["task_id"]]},
            )

        # O modelo pode devolver qualquer id num rascunho. Aprovar um
        # plano de B que cita evento e tarefa de A não alcança A.
        uid_b = uuid.UUID(b["user_id"])
        novo = {"new_start": HORARIO["start"], "new_end": HORARIO["end"]}
        for n, item in enumerate(
            [
                {"op": "MOVE", "payload": {"event_id": a["event_id"], **novo}},
                {"op": "DELETE", "payload": {"event_id": a["event_id"]}},
                {
                    "op": "UPDATE",
                    "target": "task",
                    "payload": {"task_id": a["task_id"], "title": "invadida"},
                },
                {
                    "op": "DELETE",
                    "target": "task",
                    "payload": {"task_id": a["task_id"]},
                },
                {
                    "op": "CREATE",
                    "target": "task",
                    "event_refs": [a["event_id"]],
                    "payload": {"title": "x", "list_id": a["list_id"]},
                },
            ]
        ):
            async with user_session(uid_b) as db:
                try:
                    plano = await build_plan_from_items(
                        db,
                        uid_b,
                        summary="x",
                        raw_items=[{"id": f"i{n}", "reason": "r", **item}],
                    )
                except ValueError:
                    continue
            r = await c.post(f"{V1}/plans/{plano}/apply", headers=auth_b, json={})
            assert r.status_code < 500, r.text
            assert await banco.tudo_de(a["user_id"]) == antes, item
