"""O Google Agenda contra o banco: conectar, ler, espelhar e sair (§3.2.5)."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

import pytest
from sqlalchemy import text

from app.adapters.calendar import google
from app.adapters.google_oauth import ESPELHAR, LER, LISTAR
from app.core.config import get_settings
from app.core.db import user_session
from app.repositories.calendar import SEM_TITULO
from app.services import conexoes, sincronizacao
from app.services.plan_store import build_plan_from_items
from tests.google_falso import CONTA, GoogleFalso, evento
from tests.integration.test_estudo_pela_conversa import Conta, ana  # noqa: F401
from tests.security.test_autorizacao import V1, _interno, pytestmark  # noqa: F401
from tests.security.test_seguranca_api import (  # noqa: F401
    _cliente,
    _conta,
    _recursos_limpos,
)

AMANHA = datetime.now(UTC).replace(hour=14, minute=0, second=0, microsecond=0) + (
    timedelta(days=1)
)
HORA = timedelta(hours=1)
SEMANA = {
    "start": (AMANHA - timedelta(days=1)).isoformat(),
    "end": (AMANHA + timedelta(days=6)).isoformat(),
}


class Fila(list):
    async def enqueue_job(self, nome, *args, **_kw) -> None:
        self.append((nome, *args))


@pytest.fixture
def g(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "google_client_id", "cliente")
    monkeypatch.setattr(s, "google_client_secret", "segredo")
    falso = GoogleFalso()
    monkeypatch.setattr(google, "transporte", falso.transporte)
    fila = Fila()

    async def arq():
        return fila

    monkeypatch.setattr(conexoes, "get_arq", arq)
    falso.fila = fila
    return falso


async def _inicia(ana, mirror=False) -> str:  # noqa: F811
    r = await ana.c.post(
        f"{V1}/calendar/connect/google/start",
        headers=ana.auth,
        json={"mirror": mirror},
    )
    assert r.status_code == 200, r.text
    return r.json()["url"]


def _state(url: str) -> str:
    return parse_qs(urlparse(url).query)["state"][0]


async def _completa(ana, state, code="codigo-bom"):  # noqa: F811
    return await ana.c.post(
        f"{V1}/calendar/connect/google/complete",
        headers=ana.auth,
        json={"state": state, "code": code},
    )


async def _liga(ana, g, *, espelho=False) -> dict:  # noqa: F811
    g.codigos["codigo-bom"] = None
    r = await _completa(ana, _state(await _inicia(ana)))
    assert r.status_code == 201, r.text
    con = r.json()["connections"][0]
    if espelho:
        r = await _espelho(ana, con["id"], enabled=True)
        assert r.status_code == 200, r.text
        con = r.json()["connections"][0]
    return con


async def _espelho(ana, con, **corpo):  # noqa: F811
    return await ana.c.put(
        f"{V1}/calendar/connections/{con}/mirror", headers=ana.auth, json=corpo
    )


async def _le(ana, con: str) -> bool:  # noqa: F811
    """Uma rodada, como a que o core-worker faz, sem esperar a vez."""
    async with user_session(ana.uid) as db:
        await db.execute(
            text(
                "UPDATE core.calendar_sync_queue SET next_run_at = now(), "
                "running_until = NULL WHERE connection_id = :id"
            ),
            {"id": con},
        )
    from uuid import UUID

    return await sincronizacao.ler(ana.uid, UUID(con))


async def _titulos(ana, **janela) -> list[str]:  # noqa: F811
    lidos = await ana.le("/calendar/events", **(janela or SEMANA))
    return [e["title"] for e in lidos["events"]]


async def _marca(ana, titulo="Dentista", inicio=AMANHA, **mais) -> str:  # noqa: F811
    r = await ana.c.post(
        f"{V1}/calendar/events",
        headers=ana.auth,
        json={
            "title": titulo,
            "start": inicio.isoformat(),
            "end": (inicio + HORA).isoformat(),
            **mais,
        },
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def _conexao(ana) -> dict:  # noqa: F811
    return (await ana.le("/calendar/connections"))["connections"][0]


# ---------------------------------------------------------------
# Conectar
# ---------------------------------------------------------------
async def test_o_pedido_sai_com_pkce_e_so_o_que_precisa(ana, g) -> None:  # noqa: F811
    url = await _inicia(ana)
    q = parse_qs(urlparse(url).query)
    assert url.startswith("https://accounts.google.com/")
    assert q["code_challenge_method"] == ["S256"]
    assert set(q["scope"][0].split()) == {LISTAR, LER}
    assert ESPELHAR in parse_qs(urlparse(await _inicia(ana, True)).query)["scope"][0]


async def test_state_vale_uma_vez_e_so_para_quem_pediu(ana, g) -> None:  # noqa: F811
    state = _state(await _inicia(ana))
    async with _cliente() as c:
        auth = await _conta(c)
        eu = (await c.get(f"{V1}/auth/me", headers=auth)).json()["id"]
        bia = Conta(c, auth, eu)
        # O link que Ana recebeu, aberto por Bia, e o contrário: nenhum vale.
        r = await _completa(bia, state)
        assert r.json()["detail"]["error"]["code"] == "invalid_state"
        r = await _completa(ana, state)
        assert r.json()["detail"]["error"]["code"] == "invalid_state"
    r = await _completa(ana, "inventado")
    assert r.status_code == 400
    assert not any("oauth2" in c or "/token" in c for _, c in g.chamadas)

    state = _state(await _inicia(ana))
    assert (await _completa(ana, state)).status_code == 201
    assert (await _completa(ana, state)).status_code == 400


async def test_sem_a_permissao_nao_conecta(ana, g) -> None:  # noqa: F811
    g.escopos = {LISTAR}
    r = await _completa(ana, _state(await _inicia(ana)))
    assert r.json()["detail"]["error"]["code"] == "scope_missing"
    assert (await ana.le("/calendar/connections"))["connections"] == []


async def test_sem_configuracao_o_botao_some(ana, g, monkeypatch) -> None:  # noqa: F811
    monkeypatch.setattr(get_settings(), "google_client_id", "")
    assert (await ana.le("/calendar/connections"))["available"] is False
    r = await ana.c.post(
        f"{V1}/calendar/connect/google/start", headers=ana.auth, json={}
    )
    assert r.json()["detail"]["error"]["code"] == "google_not_configured"


async def test_conectar_guarda_cifrado_e_nao_mostra_a_chave(ana, g) -> None:  # noqa: F811
    con = await _liga(ana, g)
    assert con["account"] == CONTA and con["status"] == "active"
    assert g.fila == [("ler_conexao", str(ana.uid), con["id"])]
    async with user_session(ana.uid) as db:
        blob = await db.scalar(
            text("SELECT encrypted_credentials FROM core.calendar_connections")
        )
    assert b"renova-1" not in bytes(blob) and b"acesso" not in bytes(blob)
    tudo = json.dumps(
        [await ana.le("/calendar/connections"), await ana.le("/privacy/export")]
    )
    assert "renova-1" not in tudo and "acesso-" not in tudo


async def test_so_a_agenda_principal_nasce_ligada(ana, g) -> None:  # noqa: F811
    g.agenda("familia@group", "Família")
    g.agenda("feriados@holiday", "Feriados", "reader")
    g.agenda("ocupado@x", "Só ocupado", "freeBusyReader")
    con = await _liga(ana, g)
    visto = {c["name"]: (c["read"], c["titles"], c["shared"]) for c in con["calendars"]}
    assert visto == {
        "Pessoal": (True, False, False),
        "Família": (False, False, False),
        "Feriados": (False, False, True),
    }


# ---------------------------------------------------------------
# Ler
# ---------------------------------------------------------------
async def test_le_mostra_e_ocupa_o_horario(ana, g) -> None:  # noqa: F811
    g.poe(evento("a", "Reunião", AMANHA, AMANHA + HORA))
    livre = evento("b", "Livre", AMANHA + 3 * HORA, AMANHA + 4 * HORA)
    g.poe({**livre, "transparency": "transparent"})
    con = await _liga(ana, g)
    antes = await ana.le("/calendar/events", **SEMANA)
    assert antes["external_ready"] is False

    assert await _le(ana, con["id"])
    lido = await ana.le("/calendar/events", **SEMANA)
    assert lido["external_ready"] is True
    reuniao, livre = lido["events"]
    assert reuniao["title"] == "Reunião" and reuniao["flexibility"] == "fixed"
    assert reuniao["external"] == {
        "provider": "google",
        "calendar": "Pessoal",
        "busy": True,
        "link": "https://www.google.com/calendar/event?eid=a",
    }
    assert livre["external"]["busy"] is False

    async with user_session(ana.uid) as db:
        from app.services.calendar_access import read_busy

        ocupados = await read_busy(
            db, ana.uid, AMANHA - HORA, AMANHA + timedelta(hours=8)
        )
    assert [(b.start, b.end) for b in ocupados] == [(AMANHA, AMANHA + HORA)]

    # Fora do ano lido, a agenda não finge que está livre.
    longe = AMANHA + timedelta(days=500)
    fora = await ana.le(
        "/calendar/events", start=longe.isoformat(), end=(longe + HORA).isoformat()
    )
    assert fora["external_ready"] is False


async def test_mudanca_e_remocao_chegam(ana, g) -> None:  # noqa: F811
    g.poe(evento("a", "Reunião", AMANHA, AMANHA + HORA))
    g.poe(evento("b", "Almoço", AMANHA + 2 * HORA, AMANHA + 3 * HORA))
    con = await _liga(ana, g)
    await _le(ana, con["id"])
    g.poe(evento("a", "Reunião nova", AMANHA, AMANHA + HORA))
    g.tira("b")
    await _le(ana, con["id"])
    assert await _titulos(ana) == ["Reunião nova"]


async def test_leitura_que_falha_no_meio_nao_apaga_nada(ana, g) -> None:  # noqa: F811
    for n in range(6):
        g.poe(evento(f"e{n}", f"E{n}", AMANHA + n * HORA, AMANHA + (n + 1) * HORA))
    con = await _liga(ana, g)
    await _le(ana, con["id"])
    # O cursor venceu, e a leitura inteira quebra na segunda página.
    g.cursor_minimo, g.por_pagina = 10**9, 2
    original = g._lista
    g._lista = lambda q, d: g._erro(500) if "pageToken" in q else original(q, d)
    assert await _le(ana, con["id"]) is False
    assert len(await _titulos(ana)) == 6
    assert (await _conexao(ana))["status"] == "error"

    g._lista = original
    g.tira("e0")
    assert await _le(ana, con["id"])
    assert await _titulos(ana) == [f"E{n}" for n in range(1, 6)]
    assert (await _conexao(ana))["status"] == "active"


async def test_o_mesmo_convite_em_duas_agendas(ana, g) -> None:  # noqa: F811
    g.agenda("familia@group", "Família")
    con = await _liga(ana, g)
    familia = next(c for c in con["calendars"] if c["name"] == "Família")
    r = await ana.c.patch(
        f"{V1}/calendar/external/{familia['id']}", headers=ana.auth, json={"read": True}
    )
    assert r.status_code == 200, r.text
    g.poe(evento("x", "Jantar", AMANHA, AMANHA + HORA))
    g.poe(evento("x", "Jantar", AMANHA, AMANHA + HORA), "familia@group")
    await _le(ana, con["id"])
    assert await _titulos(ana) == ["Jantar", "Jantar"]

    # Desligar tira da tela na hora, e só o que era daquela agenda.
    await ana.c.patch(
        f"{V1}/calendar/external/{familia['id']}",
        headers=ana.auth,
        json={"read": False},
    )
    assert await _titulos(ana) == ["Jantar"]


async def test_acesso_revogado_pede_para_reconectar(ana, g) -> None:  # noqa: F811
    g.poe(evento("a", "Reunião", AMANHA, AMANHA + HORA))
    con = await _liga(ana, g)
    await _le(ana, con["id"])
    g.acessos.clear()
    g.renovacoes.clear()
    assert await _le(ana, con["id"]) is False
    assert (await _conexao(ana))["status"] == "expired"
    # Não insiste, e o que já tinha lido continua na tela.
    antes = len(g.chamadas)
    assert await _le(ana, con["id"]) is False
    assert len(g.chamadas) == antes
    assert await _titulos(ana) == ["Reunião"]

    de_novo = await _liga(ana, g)
    assert de_novo["id"] == con["id"] and de_novo["status"] == "active"
    assert await _le(ana, con["id"])


async def test_acesso_vencido_se_renova_sozinho(ana, g) -> None:  # noqa: F811
    con = await _liga(ana, g)
    g.acessos.clear()
    assert await _le(ana, con["id"])
    # A nova chave ficou guardada: a próxima rodada não renova de novo.
    renovou = [c for c in g.chamadas if c[1] == "/token"]
    assert await _le(ana, con["id"])
    assert [c for c in g.chamadas if c[1] == "/token"] == renovou


async def test_dois_processos_nao_leem_juntos(ana, g) -> None:  # noqa: F811
    from uuid import UUID

    con = await _liga(ana, g)
    g.chamadas.clear()
    feitos = await asyncio.gather(
        *[sincronizacao.ler(ana.uid, UUID(con["id"])) for _ in range(5)]
    )
    assert sum(feitos) == 1


async def test_a_varredura_acha_quem_esta_na_vez(ana, g) -> None:  # noqa: F811
    con = await _liga(ana, g)
    with pytest.MonkeyPatch.context() as m:
        m.setattr(get_settings(), "google_client_id", "")
        assert await sincronizacao.varrer() == 0
    # A fila é de todas as contas, e a de teste tem restos de outros testes.
    for _ in range(20):
        await sincronizacao.varrer()
        if (await _conexao(ana))["last_synced_at"]:
            break
    assert (await _conexao(ana))["last_synced_at"] is not None
    async with user_session(ana.uid) as db:
        falta = await db.scalar(
            text("SELECT next_run_at > now() + interval '4 minutes' "
                 "FROM core.calendar_sync_queue WHERE connection_id = :id"),
            {"id": con["id"]},
        )
    assert falta is True


# ---------------------------------------------------------------
# O que o assistente vê
# ---------------------------------------------------------------
async def _do_modelo(ana, caminho: str, **params) -> str:  # noqa: F811
    r = await ana.c.get(caminho, headers=_interno(str(ana.uid)), params=params)
    assert r.status_code == 200, r.text
    return r.text


async def test_titulo_escondido_nao_chega_ao_assistente(ana, g) -> None:  # noqa: F811
    segredo = "Consulta com a psiquiatra"
    con = await _liga(ana, g)
    await _le(ana, con["id"])
    await _marca(ana)
    async with user_session(ana.uid) as db:
        await db.execute(text("UPDATE core.local_events SET created_by_age = true"))
    # Entra depois da primeira leitura e bate com um bloco do Age: é o caso
    # que também vai para o aviso de mudança.
    g.poe(evento("s", segredo, AMANHA, AMANHA + HORA, location=segredo))
    await _le(ana, con["id"])
    assert segredo in await _titulos(ana)

    async with user_session(ana.uid) as db:
        sombra = str(await db.scalar(text("SELECT id FROM core.events_shadow")))
    visto = [
        await _do_modelo(ana, "/internal/calendar/events", **SEMANA),
        await _do_modelo(ana, "/internal/calendar/resolve-events", ids=sombra),
        await _do_modelo(ana, "/internal/routines/external-changes"),
        await _do_modelo(ana, "/internal/calendar/workload", **SEMANA),
        await _do_modelo(
            ana, "/internal/calendar/free-slots", **SEMANA, duration_min=30
        ),
    ]
    assert not [v for v in visto if segredo in v]
    assert SEM_TITULO in visto[0] and SEM_TITULO in visto[2]
    assert json.loads(visto[0])["third_party_text"] is False


async def test_titulo_liberado_de_outra_pessoa_e_marcado(ana, g) -> None:  # noqa: F811
    con = await _liga(ana, g)
    pessoal = con["calendars"][0]["id"]
    await ana.c.patch(
        f"{V1}/calendar/external/{pessoal}", headers=ana.auth, json={"titles": True}
    )
    g.poe(evento("m", "Meu", AMANHA, AMANHA + HORA))
    await _le(ana, con["id"])
    visto = json.loads(await _do_modelo(ana, "/internal/calendar/events", **SEMANA))
    assert visto["events"][0]["title"] == "Meu"
    assert visto["third_party_text"] is False

    g.poe(evento("c", "Convite", AMANHA, AMANHA + HORA, organizer={"self": False}))
    await _le(ana, con["id"])
    visto = json.loads(await _do_modelo(ana, "/internal/calendar/events", **SEMANA))
    assert visto["third_party_text"] is True


# ---------------------------------------------------------------
# Compromisso de fora não se mexe
# ---------------------------------------------------------------
async def test_nada_do_age_mexe_no_que_e_de_fora(ana, g) -> None:  # noqa: F811
    g.poe(evento("a", "Reunião", AMANHA, AMANHA + HORA))
    con = await _liga(ana, g)
    await _le(ana, con["id"])
    de_fora = (await ana.le("/calendar/events", **SEMANA))["events"][0]["id"]
    g.chamadas.clear()
    url = f"{V1}/calendar/events/{de_fora}"
    for metodo, fim, corpo in (
        ("PATCH", "", {"title": "x"}),
        ("PATCH", "/flexibility", {"flexibility": "flexible"}),
        ("DELETE", "", None),
    ):
        r = await ana.c.request(metodo, url + fim, headers=ana.auth, json=corpo)
        assert r.json()["detail"]["error"]["code"] == "event_not_local", metodo + fim
    # Nem o assistente: a proposta de mover ou apagar não chega ao cartão.
    async with user_session(ana.uid) as db:
        for op, payload in (
            ("DELETE", {}),
            (
                "MOVE",
                {
                    "start": (AMANHA + HORA).isoformat(),
                    "end": (AMANHA + 2 * HORA).isoformat(),
                },
            ),
        ):
            item = {"id": "1", "op": op, "target": "event", "target_id": de_fora}
            with pytest.raises(ValueError, match="descartados"):
                await build_plan_from_items(
                    db,
                    ana.uid,
                    summary="x",
                    raw_items=[{**item, "reason": "x", "payload": payload}],
                )
    assert await _titulos(ana) == ["Reunião"]
    assert g.chamadas == []


# ---------------------------------------------------------------
# O espelho
# ---------------------------------------------------------------
async def test_o_que_e_do_age_aparece_no_google(ana, g) -> None:  # noqa: F811
    id_ = await _marca(ana, location="Rua A")
    con = await _liga(ana, g, espelho=True)
    await _le(ana, con["id"])
    la = g.vivos(g.a_do_age())
    ((externo, item),) = la.items()
    assert item["summary"] == "Dentista" and item["location"] == "Rua A"
    # Na agenda da pessoa, nada foi escrito; e aqui não apareceu em dobro.
    assert g.vivos(CONTA) == {}
    assert await _titulos(ana) == ["Dentista"]
    assert "Age" not in [c["name"] for c in (await _conexao(ana))["calendars"]]

    # Mudou aqui: vai. Sem mudança, nenhuma escrita.
    await ana.c.patch(
        f"{V1}/calendar/events/{id_}", headers=ana.auth, json={"title": "Dentista 2"}
    )
    await _le(ana, con["id"])
    assert g.vivos(g.a_do_age())[externo]["summary"] == "Dentista 2"
    g.chamadas.clear()
    await _le(ana, con["id"])
    assert [m for m, _ in g.chamadas if m != "GET"] == []

    # Apagou aqui: sai. Desfez: volta o mesmo.
    await ana.c.delete(f"{V1}/calendar/events/{id_}", headers=ana.auth)
    await _le(ana, con["id"])
    assert g.vivos(g.a_do_age()) == {}
    await ana.c.post(f"{V1}/calendar/events/{id_}/restore", headers=ana.auth)
    await _le(ana, con["id"])
    assert list(g.vivos(g.a_do_age())) == [externo]


async def test_mexer_no_google_vale_aqui(ana, g) -> None:  # noqa: F811
    await _marca(ana)
    await _marca(ana, "Academia", AMANHA + 3 * HORA)
    con = await _liga(ana, g, espelho=True)
    await _le(ana, con["id"])
    agenda = g.a_do_age()
    dentista, academia = sorted(
        g.vivos(agenda).values(), key=lambda e: e["start"]["dateTime"]
    )
    novo = AMANHA + 5 * HORA
    g.poe(
        {
            **dentista,
            "start": {"dateTime": novo.isoformat()},
            "end": {"dateTime": (novo + HORA).isoformat()},
        },
        agenda,
    )
    g.tira(academia["id"], agenda)
    # Criado à mão naquela agenda.
    g.poe(evento("mao", "Feito lá", AMANHA, AMANHA + HORA), agenda)
    await _le(ana, con["id"])

    lidos = (await ana.le("/calendar/events", **SEMANA))["events"]
    assert [(e["title"], bool(e["external"])) for e in lidos] == [
        ("Feito lá", True),
        ("Dentista", False),
    ]
    assert datetime.fromisoformat(lidos[1]["start"]) == novo
    # O que ela fez lá não volta como escrita nossa.
    g.chamadas.clear()
    await _le(ana, con["id"])
    assert [m for m, _ in g.chamadas if m != "GET"] == []


async def test_esvaziar_a_agenda_la_nao_apaga_tudo_aqui(ana, g) -> None:  # noqa: F811
    for n in range(12):
        await _marca(ana, f"Bloco {n}", AMANHA + n * HORA)
    con = await _liga(ana, g, espelho=True)
    await _le(ana, con["id"])
    agenda = g.a_do_age()
    for id_ in list(g.vivos(agenda)):
        g.tira(id_, agenda)
    await _le(ana, con["id"])
    assert len(await _titulos(ana)) == 12
    assert (await _conexao(ana))["mirror"]["paused"] == "many_deleted"
    # Parado de verdade, até a pessoa decidir. Retomar põe tudo de volta.
    await _le(ana, con["id"])
    assert g.vivos(agenda) == {}
    await _espelho(ana, con["id"], enabled=True)
    await _le(ana, con["id"])
    assert len(g.vivos(agenda)) == 12
    assert len(await _titulos(ana)) == 12


async def test_apagar_a_agenda_inteira_la(ana, g) -> None:  # noqa: F811
    await _marca(ana)
    con = await _liga(ana, g, espelho=True)
    await _le(ana, con["id"])
    antiga = g.a_do_age()
    del g.agendas[antiga], g.eventos[antiga]
    await _le(ana, con["id"])
    assert (await _conexao(ana))["mirror"]["paused"] == "calendar_gone"
    assert await _titulos(ana) == ["Dentista"]
    assert "Age" not in [a["summary"] for a in g.agendas.values()]

    await _espelho(ana, con["id"], enabled=True)
    await _le(ana, con["id"])
    assert len(g.vivos(g.a_do_age())) == 1


async def test_cursor_do_espelho_vencido_nao_apaga(ana, g) -> None:  # noqa: F811
    await _marca(ana)
    con = await _liga(ana, g, espelho=True)
    await _le(ana, con["id"])
    await _le(ana, con["id"])
    g.cursor_minimo = 10**9
    await _le(ana, con["id"])
    assert await _titulos(ana) == ["Dentista"]
    assert len(g.vivos(g.a_do_age())) == 1


async def test_um_compromisso_recusado_nao_segura_os_outros(ana, g) -> None:  # noqa: F811
    ruim = await _marca(ana, "Ruim")
    await _marca(ana, "Bom", AMANHA + 2 * HORA)
    con = await _liga(ana, g, espelho=True)
    original = g._eventos

    def recusa(r, agenda, ident, corpo):
        if corpo.get("summary") == "Ruim":
            return g._erro(400, "invalid")
        return original(r, agenda, ident, corpo)

    g._eventos = recusa
    assert await _le(ana, con["id"])
    assert [e["summary"] for e in g.vivos(g.a_do_age()).values()] == ["Bom"]
    # Editado, tenta de novo.
    await ana.c.patch(
        f"{V1}/calendar/events/{ruim}", headers=ana.auth, json={"title": "Ok"}
    )
    await _le(ana, con["id"])
    assert len(g.vivos(g.a_do_age())) == 2


async def test_dia_inteiro_vai_como_dia(ana, g) -> None:  # noqa: F811
    dia = datetime.now().astimezone().replace(hour=0) + timedelta(days=2)
    base = f"{dia:%Y-%m-%d}"
    r = await ana.c.post(
        f"{V1}/calendar/events",
        headers=ana.auth,
        json={
            "title": "Feriado",
            "start": f"{base}T00:00:00-03:00",
            "end": f"{base}T23:59:00-03:00",
            "all_day": True,
        },
    )
    assert r.status_code == 201
    con = await _liga(ana, g, espelho=True)
    await _le(ana, con["id"])
    (item,) = g.vivos(g.a_do_age()).values()
    assert item["start"] == {"date": base}
    assert item["end"] == {"date": f"{dia + timedelta(days=1):%Y-%m-%d}"}


async def test_salvar_na_agenda_adianta_o_envio(ana, g) -> None:  # noqa: F811
    con = await _liga(ana, g, espelho=True)
    await _le(ana, con["id"])

    async def na_vez() -> bool:
        async with user_session(ana.uid) as db:
            return await db.scalar(
                text("SELECT next_run_at <= now() FROM core.calendar_sync_queue")
            )

    assert await na_vez() is False
    await _marca(ana)
    assert await na_vez() is True


async def test_espelhar_sem_permissao_pede_consentimento(ana, g) -> None:  # noqa: F811
    g.escopos = {LISTAR, LER}
    con = await _liga(ana, g)
    assert con["mirror"]["needs_consent"] is True
    r = await _espelho(ana, con["id"], enabled=True)
    assert r.json()["detail"]["error"]["code"] == "consent_needed"

    # Volta ao Google só para isso, e já sai ligado. Sem aceitar, não liga.
    for escopos, ligado in (({LISTAR, LER}, False), ({LISTAR, LER, ESPELHAR}, True)):
        g.escopos, g.codigos["codigo-bom"] = escopos, None
        r = await _completa(ana, _state(await _inicia(ana, True)))
        (de_novo,) = r.json()["connections"]
        assert (de_novo["id"], de_novo["mirror"]["enabled"]) == (con["id"], ligado)


async def test_desligar_o_espelho_pode_levar_a_agenda(ana, g) -> None:  # noqa: F811
    await _marca(ana)
    con = await _liga(ana, g, espelho=True)
    await _le(ana, con["id"])
    await _espelho(ana, con["id"], enabled=False)
    # Ficou lá, e a leitura comum não a traz em dobro para cá.
    await _le(ana, con["id"])
    assert await _titulos(ana) == ["Dentista"]
    await _espelho(ana, con["id"], enabled=False, remove_calendar=True)
    assert "Age" not in [a["summary"] for a in g.agendas.values()]
    assert await _titulos(ana) == ["Dentista"]


# ---------------------------------------------------------------
# Sair
# ---------------------------------------------------------------
@pytest.mark.parametrize("google_no_ar", [True, False])
async def test_desconectar_apaga_a_copia_e_revoga(ana, g, google_no_ar) -> None:  # noqa: F811
    g.poe(evento("a", "Reunião", AMANHA, AMANHA + HORA))
    await _marca(ana)
    con = await _liga(ana, g, espelho=True)
    await _le(ana, con["id"])
    if not google_no_ar:
        g.falhas = {("POST", "/revoke"): 500}
    r = await ana.c.delete(
        f"{V1}/calendar/connections/{con['id']}", headers=ana.auth
    )
    assert r.status_code == 204
    assert g.revogados == (["renova-1"] if google_no_ar else [])
    assert await _titulos(ana) == ["Dentista"]
    async with user_session(ana.uid) as db:
        for tabela in (
            "calendar_connections",
            "calendar_selections",
            "calendar_sync_state",
            "calendar_sync_queue",
            "calendar_mirrors",
            "events_shadow",
        ):
            restou = await db.scalar(text(f"SELECT count(*) FROM core.{tabela}"))
            assert restou == 0, tabela


async def test_encerrar_a_conta_solta_o_google(ana, g) -> None:  # noqa: F811
    await _marca(ana)
    con = await _liga(ana, g, espelho=True)
    await _le(ana, con["id"])
    previa = await ana.le("/privacy/deletion-preview", scope="account")
    assert previa["external_events_created"] == 1
    email = (await ana.le("/auth/me"))["email"]
    r = await ana.c.post(
        f"{V1}/privacy/delete-account",
        headers=ana.auth,
        json={"confirm_email": email, "understood_external_events": True},
    )
    assert r.status_code < 300, r.text
    assert g.revogados == ["renova-1"]
