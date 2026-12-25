"""Grade importada e prova, da proposta à agenda, contra o banco (§5.5.1, §5.11)."""

from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from app.core.db import user_session
from app.services.plan_store import build_plan_from_items
from tests.integration.test_estudo_pela_conversa import (  # noqa: F401
    INTEGRAIS,
    ana,
)
from tests.security.test_aprovacao_de_plano import _aplicar
from tests.security.test_autorizacao import V1, _interno, pytestmark  # noqa: F401
from tests.security.test_seguranca_api import _conta, _recursos_limpos  # noqa: F401

SP = ZoneInfo("America/Sao_Paulo")
# Segunda que vem, para o teste não vencer.
_hoje = datetime.now(SP).replace(hour=8, minute=0, second=0, microsecond=0)
SEGUNDA = _hoje + timedelta(days=7 - _hoje.weekday())
# Mais longo que os 90 dias que uma leitura aceita.
SEMANAS = 18


def _aula(titulo="Cálculo I", inicio=SEGUNDA, **mais) -> dict:
    return {
        "op": "CREATE",
        "target": "event",
        "reason": "aula da sua grade",
        "payload": {
            "title": titulo,
            "start": inicio.isoformat(),
            "duration_min": 120,
            "rrule": f"FREQ=WEEKLY;BYDAY=MO,WE;COUNT={SEMANAS * 2}",
            "flexibility": "fixed",
            "location": "Sala 12",
            **mais,
        },
    }


def _prova(assunto="Cálculo I", dias=30, peso=4.0) -> dict:
    dia = SEGUNDA + timedelta(days=dias)
    return {
        "op": "CREATE",
        "target": "event",
        "reason": "você disse a data",
        "payload": {
            "title": f"Prova de {assunto}",
            "start": dia.isoformat(),
            "end": (dia + timedelta(hours=2)).isoformat(),
            "flexibility": "fixed",
            "exam": {"assunto": assunto, "peso": peso},
        },
    }


async def _propoe(ana, *itens) -> dict:  # noqa: F811
    async with user_session(ana.uid) as db:
        plano = await build_plan_from_items(
            db, ana.uid, summary="x", raw_items=list(itens)
        )
    return await ana.le(f"/plans/{plano}")


async def _eventos(ana) -> list[dict]:  # noqa: F811
    achados = []
    for n in range(3):
        inicio = SEGUNDA - timedelta(days=1) + timedelta(days=60 * n)
        r = await ana.le(
            "/calendar/events",
            start=inicio.isoformat(),
            end=(inicio + timedelta(days=60)).isoformat(),
        )
        achados += r["events"]
    return achados


async def test_a_grade_aprovada_ocupa_todas_as_semanas(ana) -> None:  # noqa: F811
    plano = await _propoe(ana, _aula())
    (item,) = plano["items"]
    assert item["after"]["serie"]["vezes"] == SEMANAS * 2
    assert item["after"]["serie"]["dias"] == [0, 2]
    assert item["conflicts"] == []
    assert await _eventos(ana) == []

    await ana.aprova(plano["id"])
    aulas = await _eventos(ana)
    assert len(aulas) == SEMANAS * 2
    assert len({a["series_id"] for a in aulas}) == 1
    assert {(a["location"], a["flexibility"]) for a in aulas} == {("Sala 12", "fixed")}
    assert {datetime.fromisoformat(a["start"]).astimezone(SP).hour for a in aulas} == {
        8
    }

    # Ocupa de verdade: a décima semana não é oferecida para estudo.
    dia = SEGUNDA + timedelta(weeks=9)
    livres = await ana.le(
        "/calendar/free-slots",
        start=dia.isoformat(),
        end=(dia + timedelta(hours=2)).isoformat(),
        duration_min=60,
    )
    assert livres["count"] == 0


async def test_desfazer_tira_a_serie_inteira(ana) -> None:  # noqa: F811
    plano = await _propoe(ana, _aula())
    await ana.aprova(plano["id"])
    r = await ana.c.post(f"{V1}/plans/{plano['id']}/undo", headers=ana.auth)
    assert r.status_code == 200, r.text
    assert await _eventos(ana) == []


async def test_choque_no_meio_do_semestre_aparece_no_cartao(ana) -> None:  # noqa: F811
    longe = SEGUNDA + timedelta(weeks=15, hours=1)
    r = await ana.c.post(
        f"{V1}/calendar/events",
        headers=ana.auth,
        json={
            "title": "Dentista",
            "start": longe.isoformat(),
            "end": (longe + timedelta(hours=1)).isoformat(),
        },
    )
    assert r.status_code == 201
    plano = await _propoe(ana, _aula())
    (choque,) = plano["items"][0]["conflicts"]
    assert f"{longe:%d/%m} com 'Dentista'" in choque["message"]
    assert choque["severity"] == "blocking"


async def test_duas_aulas_da_mesma_foto_no_mesmo_horario(ana) -> None:  # noqa: F811
    plano = await _propoe(ana, _aula(), _aula("Física I"))
    limpo, choca = plano["items"]
    assert limpo["conflicts"] == []
    assert "Cálculo I" in choca["conflicts"][0]["message"]


async def test_apagar_uma_as_seguintes_ou_todas(ana) -> None:  # noqa: F811
    await ana.aprova((await _propoe(ana, _aula()))["id"])
    aulas = await _eventos(ana)

    async def apaga(evento, **q):
        r = await ana.c.delete(
            f"{V1}/calendar/events/{evento['id']}", headers=ana.auth, params=q
        )
        assert r.status_code == 204, r.text
        return len(await _eventos(ana))

    async def volta(evento, auth=ana.auth):
        url = f"{V1}/calendar/events/{evento['id']}/restore"
        return (await ana.c.post(url, headers=auth)).status_code

    assert await apaga(aulas[3]) == SEMANAS * 2 - 1
    assert await apaga(aulas[10], scope="seguintes") == 9
    # Desfazer devolve o que saiu junto, e não a aula tirada antes.
    assert await volta(aulas[10], await _conta(ana.c)) == 404
    assert await volta(aulas[10]) == 204
    assert len(await _eventos(ana)) == SEMANAS * 2 - 1
    assert await volta(aulas[10]) == 404
    assert await apaga(aulas[0], scope="todos") == 0


async def test_serie_de_outra_conta_nao_e_apagada(ana) -> None:  # noqa: F811
    await ana.aprova((await _propoe(ana, _aula()))["id"])
    aulas = await _eventos(ana)
    outra = await _conta(ana.c)
    await ana.c.delete(
        f"{V1}/calendar/events/{aulas[0]['id']}",
        headers=outra,
        params={"scope": "todos"},
    )
    assert len(await _eventos(ana)) == SEMANAS * 2


# ---------------------------------------------------------------
async def test_prova_aprovada_vira_prazo_do_estudo(ana) -> None:  # noqa: F811
    plano = await _propoe(ana, _prova())
    assert await ana.le("/study/exams") == []
    await ana.aprova(plano["id"])

    (prova,) = await ana.le("/study/exams")
    assert (prova["subject"], prova["weight"]) == ("Cálculo I", 4.0)

    montado = await ana.monta("calculo i", [INTEGRAIS], start_from=None)
    assert montado["deadline_from_exam"] is True
    assert datetime.fromisoformat(montado["deadline"]) == datetime.fromisoformat(
        prova["start"]
    )

    r = await ana.c.post(f"{V1}/plans/{plano['id']}/undo", headers=ana.auth)
    assert r.status_code == 200
    assert await ana.le("/study/exams") == []


async def test_arrastar_a_prova_na_agenda_muda_a_data_dela(ana) -> None:  # noqa: F811
    await ana.aprova((await _propoe(ana, _prova()))["id"])
    (prova,) = await ana.le("/study/exams")
    novo = SEGUNDA + timedelta(days=35)
    r = await ana.c.patch(
        f"{V1}/calendar/events/{prova['event_id']}",
        headers=ana.auth,
        json={
            "start": novo.isoformat(),
            "end": (novo + timedelta(hours=2)).isoformat(),
        },
    )
    assert r.status_code == 200, r.text
    (depois,) = await ana.le("/study/exams")
    assert datetime.fromisoformat(depois["start"]) == novo


async def test_prova_criada_editada_e_apagada_pela_tela(ana) -> None:  # noqa: F811
    dia = SEGUNDA + timedelta(days=10)
    corpo = {
        "subject": "  Física ",
        "start": dia.isoformat(),
        "end": (dia + timedelta(hours=2)).isoformat(),
        "weight": 30,
    }
    r = await ana.c.post(f"{V1}/study/exams", headers=ana.auth, json=corpo)
    assert r.status_code == 201, r.text
    prova = r.json()
    assert (prova["subject"], prova["title"]) == ("Física", "Prova de Física")

    url = f"{V1}/study/exams/{prova['id']}"
    r = await ana.c.patch(
        url, headers=ana.auth, json={"subject": "Física II", "weight": None}
    )
    assert r.json()["title"] == "Prova de Física II" and r.json()["weight"] is None

    velha = SEGUNDA - timedelta(days=60)
    r = await ana.c.patch(
        url,
        headers=ana.auth,
        json={
            "start": velha.isoformat(),
            "end": (velha + timedelta(hours=2)).isoformat(),
        },
    )
    assert r.status_code == 400
    assert (await ana.le("/study/exams"))[0]["start"] == prova["start"]

    outra = await _conta(ana.c)
    for metodo, extra in (("patch", {"json": {"weight": 1}}), ("delete", {})):
        r = await getattr(ana.c, metodo)(url, headers=outra, **extra)
        assert r.status_code == 404

    assert (await ana.c.delete(url, headers=ana.auth)).status_code == 204
    assert await ana.le("/study/exams") == []


async def test_o_worker_le_as_provas_so_da_conta_dele(ana) -> None:  # noqa: F811
    await ana.aprova((await _propoe(ana, _prova()))["id"])
    r = await ana.c.get("/internal/study/exams", headers=_interno(str(ana.uid)))
    assert [p["subject"] for p in r.json()["exams"]] == ["Cálculo I"]


async def test_exportacao_leva_as_provas(ana) -> None:  # noqa: F811
    await ana.aprova((await _propoe(ana, _prova()))["id"])
    exportado = await ana.le("/privacy/export")
    assert [p["subject"] for p in exportado["exams"]] == ["Cálculo I"]


async def test_desfazer_a_remocao_devolve_a_prova(ana) -> None:  # noqa: F811
    await ana.aprova((await _propoe(ana, _prova()))["id"])
    (prova,) = await ana.le("/study/exams")
    evento = f"{V1}/calendar/events/{prova['event_id']}"
    await ana.c.delete(evento, headers=ana.auth)
    assert await ana.le("/study/exams") == []
    await ana.c.post(f"{evento}/restore", headers=ana.auth)
    assert (await ana.le("/study/exams"))[0]["id"] == prova["id"]


async def test_proposta_que_se_repete_nao_muda_de_dia(ana) -> None:  # noqa: F811
    (item,) = (await _propoe(ana, _aula()))["items"]
    r = await ana.c.patch(
        f"{V1}/plans/items/{item['id']}",
        headers=ana.auth,
        json={
            "start": (SEGUNDA + timedelta(days=1)).isoformat(),
            "end": (SEGUNDA + timedelta(days=1, hours=2)).isoformat(),
        },
    )
    assert r.status_code == 404


async def test_plano_nao_se_repete(ana) -> None:  # noqa: F811
    plano = await _propoe(ana, _aula(), _prova())
    await ana.aprova(plano["id"])
    r = await _aplicar(ana.c, ana.auth, plano["id"])
    assert r.status_code == 409
    assert len(await ana.le("/study/exams")) == 1
