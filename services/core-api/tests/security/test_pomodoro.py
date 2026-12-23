"""O contrato do Pomodoro e o alcance do token dele (§7.4).

Contra o Postgres e o Redis de verdade, como o aplicativo usa: só com o
Bearer, sem cookie.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from app.core.config import get_settings
from app.core.db import user_session
from app.main import app
from tests.contract.test_pomodoro_contrato import CONTRATO
from tests.security.test_autorizacao import (  # noqa: F401
    ROTAS,
    V1,
    Banco,
    banco,
    fila_parada,
    pytestmark,
)
from tests.security.test_seguranca_api import (  # noqa: F401
    SENHA,
    _cliente,
    _conta,
    _recursos_limpos,
)

POMO = "/api/integracoes/pomodoro/v1"
DIA = {"inicio": "2027-01-15T00:00:00-03:00", "fim": "2027-01-16T00:00:00-03:00"}
FOCO = {
    "item_id": None,
    "item_tipo": None,
    "inicio": "2027-01-15T14:00:00-03:00",
    "fim": "2027-01-15T14:25:00-03:00",
    "segundos": 1500,
    "completo": True,
}


async def _conecta(c, auth) -> dict[str, str]:
    r = await c.post(f"{V1}/pomodoro/connection", headers=auth)
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


class Conta:
    """Uma conta com sessão ligada a evento, evento solto e tarefa."""

    def __init__(self, c, auth, pomo) -> None:
        self.c, self.auth, self.pomo = c, auth, pomo

    async def itens(self, **query) -> list[dict]:
        r = await self.c.get(
            f"{POMO}/itens", params={**DIA, **query}, headers=self.pomo
        )
        assert r.status_code == 200, r.text
        return r.json()["itens"]

    async def foca(self, foco_id=None, **mudancas):
        return await self.c.put(
            f"{POMO}/focos/{foco_id or uuid.uuid4()}",
            json={**FOCO, **mudancas},
            headers=self.pomo,
        )

    async def apaga(self, foco_id):
        return await self.c.delete(f"{POMO}/focos/{foco_id}", headers=self.pomo)

    async def le(self, url, **params):
        r = await self.c.get(V1 + url, headers=self.auth, params=params)
        assert r.status_code == 200, r.text
        return r.json()

    async def conclui(self, tipo, item_id, segundos=None):
        return await self.c.post(
            f"{POMO}/itens/{tipo}/{item_id}/concluir",
            json={"segundos_reais": segundos},
            headers=self.pomo,
        )

    async def linha(self, sql: str, **p):
        async with user_session(self.uid) as db:
            return (await db.execute(text(sql), p)).one()


async def _pronta(c, banco) -> Conta:  # noqa: F811
    auth = await _conta(c)
    conta = Conta(c, auth, await _conecta(c, auth))

    async def ok(metodo, url, **kw):
        r = await c.request(metodo, V1 + url, headers=auth, **kw)
        assert r.status_code < 300, r.text
        return r.json()

    conta.uid = uuid.UUID((await ok("GET", "/auth/me"))["id"])
    hora = {"start": "2027-01-15T17:00:00Z", "end": "2027-01-15T18:00:00Z"}
    bloco = await ok("POST", "/calendar/events", json={"title": "Estudo", **hora})
    conta.bloco = bloco["id"]
    conta.evento = (
        await ok(
            "POST",
            "/calendar/events",
            json={
                "title": "Dentista",
                "start": "2027-01-15T13:00:00Z",
                "end": "2027-01-15T13:30:00Z",
            },
        )
    )["id"]
    conta.tarefa = (
        await ok(
            "POST",
            "/tasks",
            json={
                "title": "Lista 3",
                "due_at": "2027-01-15T21:00:00Z",
                "estimated_min": 40,
            },
        )
    )["id"]
    await ok(
        "POST",
        "/study/subjects",
        json={
            "subject": "Cálculo II",
            "topics": [{"name": "Integrais", "estimated_min": 120}],
            "start_from": "2027-01-15T00:00:00Z",
        },
    )
    async with user_session(conta.uid) as db:
        ids = (
            await db.execute(
                text(
                    "SELECT id::text FROM core.study_sessions "
                    "WHERE kind = 'study' ORDER BY scheduled_start"
                )
            )
        ).scalars()
        conta.sessao, *conta.outras = list(ids)
        await db.execute(
            text(
                "UPDATE core.study_sessions SET event_ref = :e, "
                "scheduled_start = :i, scheduled_end = :f WHERE id = :s"
            ),
            {
                "e": conta.bloco,
                "s": conta.sessao,
                "i": datetime(2027, 1, 15, 17, tzinfo=UTC),
                "f": datetime(2027, 1, 15, 18, tzinfo=UTC),
            },
        )
        # As demais, longe do dia que os testes leem.
        await db.execute(
            text(
                "UPDATE core.study_sessions "
                "SET scheduled_start = scheduled_start + interval '60 days', "
                "    scheduled_end = scheduled_end + interval '60 days' "
                "WHERE id <> :s"
            ),
            {"s": conta.sessao},
        )
    return conta


@pytest.fixture
async def ana(banco):  # noqa: F811
    async with _cliente() as c:
        yield await _pronta(c, banco)


# ---------------------------------------------------------------
# GET /itens
# ---------------------------------------------------------------
async def test_itens_no_formato_do_contrato(ana) -> None:
    r = await ana.c.get(f"{POMO}/itens", params=DIA, headers=ana.pomo)
    assert r.status_code == 200, r.text
    assert r.json() == {
        "conta_id": str(ana.uid),
        "usuario": "Seg",
        "fuso": "America/Sao_Paulo",
        "itens": [
            {
                "id": ana.evento,
                "tipo": "evento",
                "titulo": "Dentista",
                "inicio": "2027-01-15T10:00:00-03:00",
                "fim": "2027-01-15T10:30:00-03:00",
                "prazo": None,
                "duracao_prevista_min": 30,
                "concluido": None,
                "dia_inteiro": False,
                "data_inicio": None,
                "data_fim": None,
                "prazo_data": None,
            },
            {
                "id": ana.sessao,
                "tipo": "sessao_estudo",
                "titulo": "Estudo",
                "inicio": "2027-01-15T14:00:00-03:00",
                "fim": "2027-01-15T15:00:00-03:00",
                "prazo": None,
                "duracao_prevista_min": 60,
                "concluido": False,
                "dia_inteiro": False,
                "data_inicio": None,
                "data_fim": None,
                "prazo_data": None,
            },
            {
                "id": ana.tarefa,
                "tipo": "tarefa",
                "titulo": "Lista 3",
                "inicio": None,
                "fim": None,
                "prazo": "2027-01-15T18:00:00-03:00",
                "duracao_prevista_min": 40,
                "concluido": False,
                "dia_inteiro": False,
                "data_inicio": None,
                "data_fim": None,
                "prazo_data": None,
            },
        ],
    }


@pytest.mark.parametrize(
    ("query", "status"),
    [
        ({"fim": "2027-02-15T00:00:00-03:00"}, 200),  # 31 dias
        ({"fim": "2027-02-15T00:00:01-03:00"}, 400),
        ({"fim": "2027-01-15T00:00:00-03:00"}, 400),
        ({"fim": "2027-01-16T00:00:00"}, 422),  # sem fuso
        ({"fim": "amanhã"}, 422),
    ],
)
async def test_periodo(ana, query, status) -> None:
    r = await ana.c.get(f"{POMO}/itens", params={**DIA, **query}, headers=ana.pomo)
    assert r.status_code == status, r.text


async def test_sessao_segue_o_bloco_movido_na_agenda(ana) -> None:
    amanha = {"start": "2027-01-16T17:00:00Z", "end": "2027-01-16T18:00:00Z"}
    r = await ana.c.patch(
        f"{V1}/calendar/events/{ana.bloco}", json=amanha, headers=ana.auth
    )
    assert r.status_code == 200, r.text
    assert ana.sessao not in [i["id"] for i in await ana.itens()]
    depois = await ana.itens(
        inicio="2027-01-16T00:00:00-03:00", fim="2027-01-17T00:00:00-03:00"
    )
    assert [(i["id"], i["inicio"]) for i in depois] == [
        (ana.sessao, "2027-01-16T14:00:00-03:00")
    ]


async def test_conta_id_nao_muda_com_o_nome_nem_com_o_email(ana, banco) -> None:  # noqa: F811
    async def cabecalho(conta) -> tuple[str, str]:
        r = await conta.c.get(f"{POMO}/itens", params=DIA, headers=conta.pomo)
        return r.json()["conta_id"], r.json()["usuario"]

    antes, _ = await cabecalho(ana)
    async with user_session(ana.uid) as db:
        await db.execute(
            text("UPDATE core.users SET name = 'Outro nome', email = :e"),
            {"e": f"{uuid.uuid4().hex}@exemplo.com"},
        )
    assert await cabecalho(ana) == (antes, "Outro nome")
    # Nem com um token novo.
    await ana.c.delete(f"{V1}/pomodoro/connection", headers=ana.auth)
    ana.pomo = await _conecta(ana.c, ana.auth)
    assert (await cabecalho(ana))[0] == antes
    async with _cliente() as c:
        assert (await cabecalho(await _pronta(c, banco)))[0] != antes


async def test_dia_inteiro_e_prazo_sem_hora(ana) -> None:
    async def cria(url, **corpo) -> str:
        r = await ana.c.post(V1 + url, headers=ana.auth, json=corpo)
        assert r.status_code < 300, r.text
        return r.json()["id"]

    def dia(de: str, ate: str) -> dict:
        return {
            "all_day": True,
            "start": f"{de}T00:00:00-03:00",
            "end": f"{ate}T00:00:00-03:00",
        }

    um = await cria(
        "/calendar/events", title="Feriado", **dia("2027-01-15", "2027-01-16")
    )
    varios = await cria(
        "/calendar/events", title="Viagem", **dia("2027-01-14", "2027-01-17")
    )
    so_dia = await cria("/tasks", title="Ler", due_date="2027-01-15")

    itens = {i["id"]: i for i in await ana.itens()}
    datas = ("dia_inteiro", "data_inicio", "data_fim", "prazo_data")
    assert {i: tuple(itens[i][c] for c in datas) for i in itens} == {
        um: (True, "2027-01-15", "2027-01-15", None),
        varios: (True, "2027-01-14", "2027-01-16", None),
        so_dia: (False, None, None, "2027-01-15"),
        ana.evento: (False, None, None, None),
        ana.sessao: (False, None, None, None),
        ana.tarefa: (False, None, None, None),
    }
    assert itens[so_dia]["prazo"] == "2027-01-15T23:59:59-03:00"


# ---------------------------------------------------------------
# PUT e DELETE /focos
# ---------------------------------------------------------------
async def test_apagar_o_foco_tira_o_tempo_de_todo_lugar(ana) -> None:
    na_sessao = {"item_id": ana.sessao, "item_tipo": "sessao_estudo"}
    na_tarefa = {"item_id": ana.tarefa, "item_tipo": "tarefa"}
    fica, sai, da_tarefa = (uuid.uuid4() for _ in range(3))
    await ana.foca(fica, **na_sessao, segundos=600)
    await ana.foca(sai, **na_sessao)
    await ana.foca(da_tarefa, **na_tarefa)
    (assunto,) = await ana.le("/study/subjects")

    async def tempos() -> tuple[int, int, int]:
        (tarefa,) = await ana.le("/tasks")
        relatorio = await ana.le("/reports/period", start=DIA["inicio"], end=DIA["fim"])
        return (
            (await ana.le(f"/study/subjects/{assunto['id']}"))["focused_min"],
            tarefa["focused_minutes"],
            relatorio["focus_minutes"],
        )

    assert await tempos() == (35, 25, 60)
    for foco in (sai, da_tarefa):
        for _ in range(2):  # repetir responde igual
            r = await ana.apaga(foco)
            assert (r.status_code, r.content) == (204, b"")
    assert await tempos() == (10, 0, 10)

    # O desfazer do aplicativo: o mesmo uuid volta.
    assert (await ana.foca(sai, **na_sessao)).status_code == 200
    assert await tempos() == (35, 0, 35)


async def test_apagar_o_foco_nao_reabre_nem_muda_o_tempo_da_conclusao(ana) -> None:
    focos = {
        ana.sessao: ("sessao_estudo", uuid.uuid4()),
        ana.tarefa: ("tarefa", uuid.uuid4()),
    }
    for item, (tipo, foco) in focos.items():
        await ana.foca(foco, item_id=item, item_tipo=tipo)
        assert (await ana.conclui(tipo, item)).status_code == 200
    antes = await ana.linha(_SESSAO, id=ana.sessao)
    assert tuple(antes)[:2] == ("done", 25)
    for _tipo, foco in focos.values():
        assert (await ana.apaga(foco)).status_code == 204
    assert await ana.linha(_SESSAO, id=ana.sessao) == antes
    concluidos = {i["id"]: i["concluido"] for i in await ana.itens()}
    assert concluidos[ana.sessao] is concluidos[ana.tarefa] is True


async def test_apagar_foco_de_outra_conta_responde_igual_e_nao_apaga(
    ana,
    banco,  # noqa: F811
) -> None:
    foco = uuid.uuid4()
    await ana.foca(foco)
    antes = await banco.tudo_de(str(ana.uid))
    async with _cliente() as c:
        bia = await _pronta(c, banco)
        respostas = [await bia.apaga(foco), await bia.apaga(uuid.uuid4())]
        assert [(r.status_code, r.content) for r in respostas] == [(204, b"")] * 2
        assert {*respostas[0].headers} == {*respostas[1].headers}
        # Com o mesmo uuid nas duas contas, some só o de quem pediu.
        await bia.foca(foco, segundos=60)
        assert (await bia.apaga(foco)).status_code == 204
        assert (await bia.linha("SELECT count(*) FROM core.focus_sessions"))[0] == 0
    assert await banco.tudo_de(str(ana.uid)) == antes


async def test_foco_que_cruza_a_meia_noite_e_do_dia_em_que_comecou(ana) -> None:
    r = await ana.foca(
        inicio="2027-01-15T23:50:00-03:00", fim="2027-01-16T00:15:00-03:00"
    )
    assert r.status_code == 200, r.text

    async def focado(start: str, end: str) -> int:
        r = await ana.le("/reports/period", start=start, end=end)
        return r["focus_minutes"]

    meia_noite = "2027-01-{}T00:00:00-03:00".format
    assert await focado(meia_noite(15), meia_noite(16)) == 25
    assert await focado(meia_noite(16), meia_noite(17)) == 0
    # A tela pede "agora menos 7 dias": o primeiro dia entra inteiro.
    assert await focado("2027-01-15T23:55:00-03:00", "2027-01-22T23:55:00-03:00") == 25
    assert await focado("2027-01-16T00:05:00-03:00", "2027-01-23T00:05:00-03:00") == 0


async def test_o_mesmo_uuid_nao_duplica(ana) -> None:
    foco = uuid.uuid4()
    na_tarefa = {"item_id": ana.tarefa, "item_tipo": "tarefa"}
    respostas = await asyncio.gather(*(ana.foca(foco, **na_tarefa) for _ in range(5)))
    assert [r.status_code for r in respostas] == [200] * 5
    # Repetir com mais tempo corrige o mesmo foco.
    assert (await ana.foca(foco, **na_tarefa, segundos=1800)).status_code == 200
    n, segundos = await ana.linha(
        "SELECT count(*), sum(seconds) FROM core.focus_sessions"
    )
    assert (n, segundos) == (1, 1800)


async def test_foco_sem_item_e_foco_em_evento(ana) -> None:
    assert (await ana.foca()).status_code == 200
    r = await ana.foca(item_id=ana.evento, item_tipo="evento")
    assert r.status_code == 200, r.text


@pytest.mark.parametrize("tipo", ["sessao_estudo", "evento", "tarefa"])
@pytest.mark.parametrize("item", [str(uuid.UUID(int=1)), "não é um uuid"])
async def test_foco_em_item_que_nao_existe(ana, tipo, item) -> None:
    r = await ana.foca(item_id=item, item_tipo=tipo)
    assert r.status_code == 404, r.text


async def test_reenvio_vale_mesmo_se_o_item_ja_saiu(ana) -> None:
    foco, na_tarefa = uuid.uuid4(), {"item_id": ana.tarefa, "item_tipo": "tarefa"}
    assert (await ana.foca(foco, **na_tarefa)).status_code == 200
    await ana.c.delete(f"{V1}/tasks/{ana.tarefa}", headers=ana.auth)
    assert (await ana.foca(foco, **na_tarefa)).status_code == 200
    assert (await ana.foca(**na_tarefa)).status_code == 404


@pytest.mark.parametrize(
    "mudanca",
    [
        {"item_tipo": "tarefa"},
        {"item_id": "x"},
        {"segundos": -1},
        {"segundos": 86401},
        {"fim": "2027-01-15T13:00:00-03:00"},
        {"inicio": "2027-01-15T14:00:00"},
    ],
)
async def test_foco_incoerente(ana, mudanca) -> None:
    assert (await ana.foca(**mudanca)).status_code == 422


# ---------------------------------------------------------------
# POST /concluir
# ---------------------------------------------------------------
_SESSAO = (
    "SELECT status, actual_min, recorded_at FROM core.study_sessions WHERE id = :id"
)


@pytest.mark.parametrize(("informado", "minutos"), [(3000, 50), (4200, 70), (None, 50)])
async def test_concluir_sessao_usa_o_maior_e_nao_soma(ana, informado, minutos) -> None:
    na_sessao = {"item_id": ana.sessao, "item_tipo": "sessao_estudo"}
    for _ in range(2):
        assert (await ana.foca(**na_sessao)).status_code == 200
    r = await ana.conclui("sessao_estudo", ana.sessao, informado)
    assert r.status_code == 200, r.text
    linha = await ana.linha(_SESSAO, id=ana.sessao)
    assert tuple(linha)[:2] == ("done", minutos)
    assert [i["concluido"] for i in await ana.itens() if i["id"] == ana.sessao] == [
        True
    ]


async def test_concluir_duas_vezes_nao_muda_nada(ana) -> None:
    for tipo, item, tabela in (
        ("sessao_estudo", ana.sessao, "study_sessions"),
        ("tarefa", ana.tarefa, "local_tasks"),
    ):
        sql = f"SELECT x::text FROM core.{tabela} x WHERE id = :id"
        assert (await ana.conclui(tipo, item, 1500)).status_code == 200
        antes = await ana.linha(sql, id=item)
        assert (await ana.conclui(tipo, item, 9000)).status_code == 200
        assert await ana.linha(sql, id=item) == antes


async def test_a_conclusao_recalibra_a_estimativa(ana) -> None:
    """A recalibração que já existe, com duas sessões 30% mais longas."""
    assert ana.outras, "o plano precisa ter mais de uma sessão"
    for sessao in (ana.sessao, ana.outras[0]):
        planejado = await ana.linha(
            "SELECT extract(epoch FROM scheduled_end - scheduled_start)::int "
            "FROM core.study_sessions WHERE id = :id",
            id=sessao,
        )
        r = await ana.conclui("sessao_estudo", sessao, int(planejado[0] * 1.3))
        assert r.status_code == 200, r.text
    estimado, calibrado = await ana.linha(
        "SELECT estimated_min, calibrated_min FROM core.study_topics"
    )
    assert calibrado == pytest.approx(estimado * 1.3, abs=1)


async def test_sessao_pulada_no_age_da_409(ana) -> None:
    r = await ana.c.post(
        f"{V1}/study/sessions/{ana.sessao}/mark",
        json={"status": "skipped"},
        headers=ana.auth,
    )
    assert r.status_code == 200
    r = await ana.conclui("sessao_estudo", ana.sessao, 1500)
    assert r.status_code == 409, r.text
    assert (await ana.linha(_SESSAO, id=ana.sessao))[0] == "skipped"


async def test_evento_nao_se_conclui_e_a_agenda_nao_muda(ana) -> None:
    agenda = "SELECT string_agg(e::text, '|' ORDER BY id) FROM core.local_events e"
    antes = await ana.linha(agenda)
    assert (await ana.conclui("evento", ana.evento, 1)).status_code == 422
    for tipo in ("sessao_estudo", "tarefa"):
        assert (await ana.conclui(tipo, uuid.uuid4(), 1)).status_code == 404
        assert (await ana.conclui(tipo, "nada", 1)).status_code == 404
    await ana.foca(item_id=ana.evento, item_tipo="evento")
    await ana.conclui("sessao_estudo", ana.sessao, 1500)
    await ana.conclui("tarefa", ana.tarefa, 1500)
    assert await ana.linha(agenda) == antes
    planos = await ana.linha("SELECT count(*) FROM core.plans")
    assert planos[0] == 0


# ---------------------------------------------------------------
# O token
# ---------------------------------------------------------------
async def test_token_aparece_uma_vez_e_so_o_hash_fica(ana, banco) -> None:  # noqa: F811
    token = ana.pomo["Authorization"].removeprefix("Bearer ")
    segredo = token.split(".")[1]
    assert segredo not in json.dumps(await banco.tudo_de(str(ana.uid)))

    r = await ana.c.get(f"{V1}/pomodoro/connection", headers=ana.auth)
    assert r.json()["connected"] is True and r.json()["last_used_at"] is None
    assert segredo not in r.text
    await ana.itens()
    r = await ana.c.get(f"{V1}/pomodoro/connection", headers=ana.auth)
    assert r.json()["last_used_at"] is not None

    # Já conectado: outro token só depois de revogar.
    r = await ana.c.post(f"{V1}/pomodoro/connection", headers=ana.auth)
    assert r.status_code == 409


async def _recusado(ana, pomo) -> bool:
    respostas = [
        await ana.c.get(f"{POMO}/itens", params=DIA, headers=pomo),
        await ana.c.put(f"{POMO}/focos/{uuid.uuid4()}", json=FOCO, headers=pomo),
        await ana.c.delete(f"{POMO}/focos/{uuid.uuid4()}", headers=pomo),
        await ana.c.post(
            f"{POMO}/itens/tarefa/{ana.tarefa}/concluir",
            json={"segundos_reais": 1},
            headers=pomo,
        ),
    ]
    recusas = {r.status_code == 401 for r in respostas}
    assert len(recusas) == 1, respostas
    return recusas.pop()


async def test_token_revogado(ana) -> None:
    r = await ana.c.delete(f"{V1}/pomodoro/connection", headers=ana.auth)
    assert r.status_code == 204
    assert await _recusado(ana, ana.pomo)
    novo = await _conecta(ana.c, ana.auth)
    assert not await _recusado(ana, novo)
    assert await _recusado(ana, ana.pomo)


async def test_token_errado(ana) -> None:
    certo = ana.pomo["Authorization"]
    conta, segredo = certo.removeprefix("Bearer ").split(".")
    async with _cliente() as c:
        outra = (await _conecta(c, await _conta(c)))["Authorization"].split(".")[1]
    for errado in (
        "",
        "Bearer ",
        ana.auth["Authorization"],  # o login da pessoa não abre a integração
        f"Basic {conta}.{segredo}",
        f"Bearer {conta}.{segredo[:-1]}",
        f"Bearer {conta}.{outra}",  # segredo válido, de outra conta
        f"Bearer agepomo_{uuid.uuid4()}.{segredo}",
        f"Bearer {segredo}",
    ):
        assert await _recusado(ana, {"Authorization": errado}), errado


async def test_token_nao_abre_mais_nada(ana) -> None:
    """Todas as rotas da API, com o token do Pomodoro no lugar do login."""
    abertas = []
    for rota in ROTAS:
        metodo, caminho = rota.split(" ")
        if ROTAS[rota] == "publica" or caminho.startswith(POMO):
            continue
        url = re.sub(r"\{\w+\}", str(uuid.uuid4()), caminho)
        r = await ana.c.request(metodo, url, headers=ana.pomo)
        if r.status_code != 401:
            abertas.append(f"{rota}: {r.status_code}")
    assert abertas == []
    do_token = [p for p in app.openapi()["paths"] if p.startswith(POMO)]
    assert len(do_token) == 3


async def test_o_mesmo_uuid_em_duas_contas(ana, banco) -> None:  # noqa: F811
    foco = uuid.uuid4()
    async with _cliente() as c:
        bia = await _pronta(c, banco)
        assert (await ana.foca(foco)).status_code == 200
        assert (await bia.foca(foco, segundos=60)).status_code == 200
        for conta, segundos in ((ana, 1500), (bia, 60)):
            linha = await conta.linha("SELECT seconds FROM core.focus_sessions")
            assert linha[0] == segundos


async def test_conta_b_nao_alcanca_a_conta_a(ana, banco) -> None:  # noqa: F811
    antes = await banco.tudo_de(str(ana.uid))
    async with _cliente() as c:
        bia = await _pronta(c, banco)
        for tipo, item in (
            ("sessao_estudo", ana.sessao),
            ("tarefa", ana.tarefa),
            ("evento", ana.evento),
        ):
            r = await bia.foca(item_id=item, item_tipo=tipo)
            assert r.status_code == 404
            if tipo != "evento":
                assert (await bia.conclui(tipo, item, 60)).status_code == 404
        assert not {i["id"] for i in await bia.itens()} & {
            ana.sessao,
            ana.tarefa,
            ana.evento,
        }
    assert await banco.tudo_de(str(ana.uid)) == antes


async def test_limite_por_token(ana, banco, monkeypatch) -> None:  # noqa: F811
    monkeypatch.setattr(get_settings(), "rate_limit_pomodoro_per_token", "3/60")
    async with _cliente() as c:
        bia = await _pronta(c, banco)
        for _ in range(3):
            await ana.itens()
        r = await ana.c.get(f"{POMO}/itens", params=DIA, headers=ana.pomo)
        assert r.status_code == 429
        assert 0 < int(r.headers["Retry-After"]) <= 60
        await bia.itens()  # o limite de uma conta não pega a outra


async def test_os_erros_do_contrato_sao_estes(ana, monkeypatch) -> None:
    """Provoca cada um e compara com o arquivo que o outro lado recebeu."""
    longo = {"inicio": DIA["inicio"], "fim": "2027-03-15T00:00:00-03:00"}
    await ana.c.post(
        f"{V1}/study/sessions/{ana.sessao}/mark",
        json={"status": "skipped"},
        headers=ana.auth,
    )
    ler = f"{POMO}/itens"
    provocados = {
        "periodo_invalido": await ana.c.get(ler, params=longo, headers=ana.pomo),
        "token_invalido": await ana.c.get(ler, params=DIA),
        "item_nao_existe": await ana.foca(
            item_id=str(uuid.uuid4()), item_tipo="tarefa"
        ),
        "item_mudou": await ana.conclui("sessao_estudo", ana.sessao),
        "campo_invalido": await ana.c.get(
            ler, params={"inicio": DIA["inicio"]}, headers=ana.pomo
        ),
        "corpo_grande": await ana.c.put(
            f"{POMO}/focos/{uuid.uuid4()}",
            content=b"x" * (512 * 1024 + 1),
            headers=ana.pomo,
        ),
    }
    monkeypatch.setattr(get_settings(), "rate_limit_pomodoro_per_token", "1/60")
    provocados["limite"] = await ana.c.get(ler, params=DIA, headers=ana.pomo)

    def quebra(*_a, **_k):
        raise RuntimeError("de propósito")

    monkeypatch.setattr(get_settings(), "rate_limit_pomodoro_per_token", "999/60")
    monkeypatch.setattr("app.api.pomodoro.pomodoro.itens", quebra)
    transporte = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transporte, base_url="http://teste") as c:
        provocados["erro_interno"] = await c.get(ler, params=DIA, headers=ana.pomo)

    # Os dois que faltam são do BFF: `bff-pomodoro.test.ts`.
    assert set(CONTRATO["erros"]) - set(provocados) == {
        "rota_desconhecida",
        "fora_do_ar",
    }
    for nome, r in provocados.items():
        exemplo = CONTRATO["erros"][nome]
        assert r.status_code == exemplo["status"], (nome, r.text)
        corpo = r.json()
        if nome == "limite":
            espera = int(r.headers["Retry-After"])
            detalhes = corpo["detail"]["error"]["details"]
            assert detalhes.pop("retry_after_seconds") == espera > 0
            detalhes["retry_after_seconds"] = 42
        assert corpo == exemplo["corpo"], nome
        for cabecalho in exemplo.get("cabecalhos", {}):
            assert cabecalho in r.headers, nome


# ---------------------------------------------------------------
# O tempo focado no resto do Age
# ---------------------------------------------------------------
async def test_tempo_focado_na_tarefa_na_sessao_e_no_relatorio(ana) -> None:
    await ana.foca(item_id=ana.tarefa, item_tipo="tarefa")
    # O id pode vir em maiúsculas: continua sendo o mesmo item.
    await ana.foca(item_id=ana.sessao.upper(), item_tipo="sessao_estudo")
    await ana.foca()

    async def le(url, **params):
        r = await ana.c.get(V1 + url, headers=ana.auth, params=params)
        assert r.status_code == 200, r.text
        return r.json()

    assert [t["focused_minutes"] for t in await le("/tasks")] == [25]
    (assunto,) = await le("/study/subjects")
    assert (await le(f"/study/subjects/{assunto['id']}"))["focused_min"] == 25
    relatorio = await le("/reports/period", start=DIA["inicio"], end=DIA["fim"])
    assert relatorio["focus_minutes"] == 75
    assert "1.2h no Pomodoro" in relatorio["summary_text"]

    # Concluída pela tela, sem dizer quanto durou: valem os focos.
    r = await ana.c.post(
        f"{V1}/study/sessions/{ana.sessao}/mark",
        json={"status": "done"},
        headers=ana.auth,
    )
    assert r.status_code == 200
    assert (await ana.linha(_SESSAO, id=ana.sessao))[1] == 25


async def test_sessao_que_passou_mostra_o_tempo_focado(ana) -> None:
    async with user_session(ana.uid) as db:
        await db.execute(
            text(
                "UPDATE core.study_sessions SET "
                "scheduled_start = now() - interval '3 hours', "
                "scheduled_end = now() - interval '2 hours' WHERE id = :s"
            ),
            {"s": ana.sessao},
        )
    await ana.foca(item_id=ana.sessao, item_tipo="sessao_estudo")
    r = await ana.c.get(f"{V1}/study/sessions/pending", headers=ana.auth)
    assert [(s["id"], s["focused_min"]) for s in r.json()] == [(ana.sessao, 25)]


# ---------------------------------------------------------------
# Exportar, encerrar a conta e trocar a senha
# ---------------------------------------------------------------
async def test_exportacao_traz_os_focos(ana) -> None:
    await ana.foca(item_id=ana.tarefa, item_tipo="tarefa")
    await ana.foca(item_id=ana.sessao, item_tipo="sessao_estudo")
    r = await ana.c.get(f"{V1}/privacy/export", headers=ana.auth)
    assert sorted(
        (f["item_type"], f["item_title"], f["seconds"]) for f in r.json()["focus"]
    ) == [("sessao_estudo", "Integrais", 1500), ("tarefa", "Lista 3", 1500)]
    r = await ana.c.get(
        f"{V1}/privacy/deletion-preview", params={"scope": "account"}, headers=ana.auth
    )
    assert r.json()["will_delete"]["focus_sessions"] == 2


async def test_encerrar_a_conta_derruba_o_token(ana) -> None:
    email = (await ana.c.get(f"{V1}/auth/me", headers=ana.auth)).json()["email"]
    r = await ana.c.post(
        f"{V1}/privacy/delete-account", json={"confirm_email": email}, headers=ana.auth
    )
    assert r.status_code == 200, r.text
    assert await _recusado(ana, ana.pomo)


async def test_apagar_a_conta_leva_focos_e_token(ana) -> None:
    """O expurgo apaga `core.users`; as tabelas novas saem em cascata."""
    from sqlalchemy.ext.asyncio import create_async_engine

    await ana.foca()
    dono = create_async_engine(os.environ["MIGRATION_DATABASE_URL"])
    try:
        async with dono.begin() as conn:
            regras = await conn.execute(
                text(
                    "SELECT conrelid::regclass::text, confdeltype::text "
                    "FROM pg_constraint WHERE contype = 'f' "
                    "AND confrelid = 'core.users'::regclass AND conrelid IN "
                    "('core.focus_sessions'::regclass, "
                    " 'core.pomodoro_tokens'::regclass)"
                )
            )
            assert {r[1] for r in regras} == {"c"}
            await conn.execute(
                text("SELECT set_config('app.user_id', :u, true)"), {"u": str(ana.uid)}
            )
            await conn.execute(
                text("DELETE FROM core.users WHERE id = :u"), {"u": ana.uid}
            )
            for tabela in ("focus_sessions", "pomodoro_tokens"):
                n = await conn.execute(text(f"SELECT count(*) FROM core.{tabela}"))
                assert n.scalar_one() == 0
    finally:
        await dono.dispose()


async def test_trocar_a_senha_pelo_link_revoga_o_token(ana) -> None:
    from app.services.password_reset import create_reset_token, reset_password

    email = (await ana.c.get(f"{V1}/auth/me", headers=ana.auth)).json()["email"]
    pedido = await create_reset_token(email)
    assert pedido is not None
    await reset_password(pedido.token, SENHA + "nova")
    assert await _recusado(ana, ana.pomo)


async def test_tarefa_atrasada_vem_com_o_dia_de_hoje(ana) -> None:
    hoje = datetime.now(UTC)
    tres_dias = hoje - timedelta(days=3)

    async def cria(titulo: str, **prazo) -> str:
        r = await ana.c.post(
            f"{V1}/tasks", headers=ana.auth, json={"title": titulo, **prazo}
        )
        assert r.status_code < 300, r.text
        return r.json()["id"]

    atrasada = await cria("Atrasada", due_at=tres_dias.isoformat())
    await cria("Sem prazo")
    periodo = {
        "inicio": (hoje - timedelta(hours=1)).isoformat(),
        "fim": (hoje + timedelta(hours=1)).isoformat(),
    }
    (item,) = await ana.itens(**periodo)
    assert (item["id"], item["tipo"], item["concluido"]) == (atrasada, "tarefa", False)
    assert datetime.fromisoformat(item["prazo"]) == tres_dias
    # Outro dia não a repete.
    assert atrasada not in {i["id"] for i in await ana.itens()}

    assert (await ana.conclui("tarefa", atrasada)).status_code == 200
    assert await ana.itens(**periodo) == []
