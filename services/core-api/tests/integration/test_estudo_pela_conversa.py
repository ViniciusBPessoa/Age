"""O plano de estudo que nasce na conversa vira sessão ao ser aprovado (§5.5).

O caminho é o de verdade: `/internal/study/plan`, que o worker chama, um
rascunho com o que ela devolve, e a aprovação do cartão.
"""

from __future__ import annotations

import asyncio
from uuid import UUID

import pytest
from sqlalchemy import text

from app.core.db import user_session
from app.jobs import converte_estudo
from app.services.plan_store import build_plan_from_items
from tests.security.test_aprovacao_de_plano import _aplicar
from tests.security.test_autorizacao import V1, _interno, pytestmark  # noqa: F401
from tests.security.test_seguranca_api import (  # noqa: F401
    _cliente,
    _conta,
    _recursos_limpos,
)

INTEGRAIS = {"name": "Integrais", "estimated_min": 120}
SERIES = {"name": "Séries", "estimated_min": 60, "prerequisites": ["Integrais"]}
MES = {"start": "2027-01-11T00:00:00-03:00", "end": "2027-02-10T00:00:00-03:00"}


class Conta:
    def __init__(self, c, auth, uid: UUID) -> None:
        self.c, self.auth, self.uid = c, auth, uid

    async def le(self, url: str, **params):
        r = await self.c.get(V1 + url, headers=self.auth, params=params)
        assert r.status_code == 200, r.text
        return r.json()

    async def monta(self, assunto="Cálculo II", topicos=None, **extra) -> dict:
        r = await self.c.post(
            "/internal/study/plan",
            headers=_interno(str(self.uid)),
            json={
                "subject": assunto,
                "topics": topicos or [INTEGRAIS, SERIES],
                "start_from": "2027-01-11T00:00:00-03:00",
                "include_reviews": False,
                **extra,
            },
        )
        assert r.status_code == 200, r.text
        return r.json()

    async def propoe(self, *args, antigo: bool = False, **kw) -> str:
        """Como `propose_study_plan` encena no worker.

        `antigo` é como ele encenava antes: só o evento.
        """
        montado = await self.monta(*args, **kw)
        itens = [
            {
                "id": str(n),
                "op": "CREATE",
                "target": "event",
                "reason": s["reason"],
                "payload": {
                    "title": s["title"],
                    "start": s["start"],
                    "end": s["end"],
                    "flexibility": "flexible",
                    "study": None if antigo else s["study"],
                },
            }
            for n, s in enumerate(montado["sessions"])
        ]
        async with user_session(self.uid) as db:
            return str(
                await build_plan_from_items(db, self.uid, summary="x", raw_items=itens)
            )

    async def aprova(self, plano: str, **corpo) -> dict:
        r = await _aplicar(self.c, self.auth, plano, **corpo)
        assert r.status_code == 200, r.text
        return r.json()

    async def sql(self, sql: str, **p):
        async with user_session(self.uid) as db:
            return (await db.execute(text(sql), p)).all()

    async def sessoes(self):
        return await self.sql(
            "SELECT s.id::text AS id, t.name AS topico, s.status, s.event_ref, "
            "s.scheduled_start, s.scheduled_end, s.part, s.of_parts, a.name AS assunto "
            "FROM core.study_sessions s "
            "JOIN core.study_topics t ON t.id = s.topic_id "
            "JOIN core.study_subjects a ON a.id = t.subject_id "
            "ORDER BY s.scheduled_start, s.created_at"
        )


@pytest.fixture
async def ana():
    async with _cliente() as c:
        auth = await _conta(c)
        eu = (await c.get(f"{V1}/auth/me", headers=auth)).json()["id"]
        yield Conta(c, auth, UUID(eu))


async def test_aprovar_cria_assunto_topicos_e_sessoes(ana) -> None:
    plano = await ana.propoe()
    assert await ana.sessoes() == []
    assert await ana.le("/study/subjects") == []

    aplicado = await ana.aprova(plano)

    sessoes = await ana.sessoes()
    assert len(sessoes) == aplicado["applied_count"] > 1
    eventos = {e["id"]: e for e in (await ana.le("/calendar/events", **MES))["events"]}
    assert {s.event_ref for s in sessoes} == set(eventos)
    assert {s.topico for s in sessoes} == {"Integrais", "Séries"}
    partes = [(s.part, s.of_parts) for s in sessoes if s.topico == "Integrais"]
    assert partes == [(1, 2), (2, 2)]
    (assunto,) = await ana.le("/study/subjects")
    assert (assunto["name"], assunto["total_estimated_min"]) == ("Cálculo II", 180)


async def test_rejeitar_nao_deixa_rastro(ana) -> None:
    plano = await ana.propoe()
    await ana.c.post(f"{V1}/plans/{plano}/reject", headers=ana.auth)
    assert await ana.le("/study/subjects") == []


async def test_aprovacao_parcial_cria_so_o_aprovado(ana) -> None:
    plano = await ana.propoe()
    itens = (await ana.le(f"/plans/{plano}"))["items"]
    so = [i["id"] for i in itens if "Séries" in i["after"]["title"]]
    await ana.aprova(plano, item_ids=so)

    assert [s.topico for s in await ana.sessoes()] == ["Séries"]
    assert await ana.sql("SELECT name FROM core.study_topics") == [("Séries",)]


async def test_assunto_e_topico_que_existem_sao_reaproveitados(ana) -> None:
    await ana.aprova(await ana.propoe())
    novo = {"name": "Equações", "estimated_min": 60}
    outra_vez = await ana.propoe(
        "calculo  ii", [{**INTEGRAIS, "name": "INTEGRAIS"}, novo]
    )
    await ana.aprova(outra_vez)

    assert len(await ana.le("/study/subjects")) == 1
    nomes = await ana.sql("SELECT name FROM core.study_topics ORDER BY order_index")
    assert [n for (n,) in nomes] == ["Integrais", "Séries", "Equações"]


async def test_dois_planos_do_mesmo_assunto_ao_mesmo_tempo(ana) -> None:
    planos = [await ana.propoe(), await ana.propoe(topicos=[SERIES])]
    await asyncio.gather(*[ana.aprova(p) for p in planos])
    assert len(await ana.le("/study/subjects")) == 1


async def test_aprovar_de_novo_nao_duplica(ana) -> None:
    plano = await ana.propoe()
    rs = await asyncio.gather(*[_aplicar(ana.c, ana.auth, plano) for _ in range(4)])
    assert sorted(r.status_code for r in rs) == [200, 409, 409, 409]
    assert len(await ana.sessoes()) == 3


async def test_falha_ao_criar_a_sessao_desfaz_a_aprovacao(ana, monkeypatch) -> None:
    """Uma transação só: evento sem a sessão dele é o defeito de antes."""
    from app.repositories import sessoes_do_plano

    async def quebra(*a, **k):
        raise RuntimeError("banco caiu")

    plano = await ana.propoe()
    with monkeypatch.context() as m:
        m.setattr(sessoes_do_plano, "criar_sessao", quebra)
        with pytest.raises(RuntimeError):
            await _aplicar(ana.c, ana.auth, plano)
    assert (await ana.le("/calendar/events", **MES))["events"] == []
    assert (await ana.le(f"/plans/{plano}"))["status"] == "proposed"
    await ana.aprova(plano)
    assert len(await ana.sessoes()) == 3


async def test_compromisso_comum_continua_so_evento(ana) -> None:
    comum = [
        {
            "id": "1",
            "op": "CREATE",
            "target": "event",
            "reason": "você pediu",
            "payload": {
                "title": "Dentista",
                "start": "2027-01-12T15:00:00-03:00",
                "end": "2027-01-12T16:00:00-03:00",
            },
        }
    ]
    # Uma sessão solta no MESMO horário, criada pela API sem plano.
    await ana.c.post(
        f"{V1}/study/subjects",
        headers=ana.auth,
        json={"subject": "Física", "topics": [SERIES | {"prerequisites": []}]},
    )
    await ana.sql(
        "UPDATE core.study_sessions SET scheduled_start = '2027-01-12T18:00:00Z', "
        "scheduled_end = '2027-01-12T19:00:00Z' RETURNING 1"
    )
    async with user_session(ana.uid) as db:
        plano = await build_plan_from_items(db, ana.uid, summary="x", raw_items=comum)
    assert (await ana.aprova(str(plano)))["applied_count"] == 1
    assert {s.event_ref for s in await ana.sessoes()} == {None}


# ---------------------------------------------------------------
# Desfazer
# ---------------------------------------------------------------
async def _desfaz(ana, plano: str) -> None:
    r = await ana.c.post(f"{V1}/plans/{plano}/undo", headers=ana.auth)
    assert r.status_code == 200, r.text


async def _foca(ana, sessao: str, segundos: int = 1500) -> None:
    await ana.sql(
        "INSERT INTO core.focus_sessions (user_id, id, item_kind, item_id, "
        "started_at, ended_at, seconds, completed) VALUES (:u, ext.gen_random_uuid(), "
        "'sessao_estudo', :s, now() - interval '1 hour', now(), :n, true) RETURNING 1",
        u=str(ana.uid),
        s=sessao,
        n=segundos,
    )


async def test_desfazer_leva_o_estudo_junto(ana) -> None:
    plano = await ana.propoe()
    await ana.aprova(plano)
    await _desfaz(ana, plano)
    assert await ana.sessoes() == []
    assert await ana.le("/study/subjects") == []


async def test_desfazer_guarda_o_que_ja_aconteceu(ana) -> None:
    plano = await ana.propoe()
    await ana.aprova(plano)
    focada, feita, _ = await ana.sessoes()
    await _foca(ana, focada.id)
    await ana.c.post(
        f"{V1}/study/sessions/{feita.id}/mark",
        headers=ana.auth,
        json={"status": "done", "actual_min": 50},
    )
    await _desfaz(ana, plano)

    assert {s.id for s in await ana.sessoes()} == {focada.id, feita.id}
    (assunto,) = await ana.le("/study/subjects")
    progresso = await ana.le(f"/study/subjects/{assunto['id']}")
    assert (progresso["focused_min"], progresso["total_done_min"]) == (25, 50)
    # A focada não tem mais bloco: não é algo a fazer.
    assert progresso["sessions_planned"] == 1


async def test_desfazer_devolve_o_assunto_como_era(ana) -> None:
    antes = "2027-02-05T12:00:00+00:00"
    await ana.aprova(await ana.propoe(deadline=antes))
    originais = {s.id for s in await ana.sessoes()}
    segundo = await ana.propoe(
        topicos=[{"name": "Equações", "estimated_min": 60}],
        deadline="2027-02-08T12:00:00+00:00",
    )
    await ana.aprova(segundo)
    assert (await ana.le("/study/subjects"))[0]["deadline"].startswith("2027-02-08")

    await _desfaz(ana, segundo)
    (assunto,) = await ana.le("/study/subjects")
    assert assunto["deadline"].startswith("2027-02-05")
    assert assunto["total_estimated_min"] == 180
    assert {s.id for s in await ana.sessoes()} == originais


# ---------------------------------------------------------------
# O evento muda
# ---------------------------------------------------------------
async def _move(ana, evento: str, dia: str) -> None:
    r = await ana.c.patch(
        f"{V1}/calendar/events/{evento}",
        headers=ana.auth,
        json={"start": f"{dia}T10:00:00-03:00", "end": f"{dia}T11:00:00-03:00"},
    )
    assert r.status_code == 200, r.text


async def _uma(ana):
    await ana.aprova(
        await ana.propoe(topicos=[{"name": "Séries", "estimated_min": 60}])
    )
    (sessao,) = await ana.sessoes()
    return sessao


async def test_mover_o_evento_move_a_sessao(ana) -> None:
    sessao = await _uma(ana)
    await _move(ana, sessao.event_ref, "2027-01-20")
    (depois,) = await ana.sessoes()
    assert depois.id == sessao.id
    assert depois.scheduled_start.isoformat() == "2027-01-20T13:00:00+00:00"


async def test_mover_pela_conversa_tambem(ana) -> None:
    sessao = await _uma(ana)
    mover = {
        "id": "1",
        "op": "MOVE",
        "target": "event",
        "reason": "você pediu",
        "payload": {
            "event_id": sessao.event_ref,
            "new_start": "2027-01-21T10:00:00-03:00",
            "new_end": "2027-01-21T11:00:00-03:00",
        },
    }
    async with user_session(ana.uid) as db:
        plano = await build_plan_from_items(db, ana.uid, summary="x", raw_items=[mover])
    assert (await ana.aprova(str(plano)))["applied_count"] == 1
    assert (await ana.sessoes())[0].scheduled_start.day == 21
    await _desfaz(ana, str(plano))
    assert (await ana.sessoes())[0].scheduled_start == sessao.scheduled_start


async def test_a_concluida_nao_muda_de_dia(ana) -> None:
    sessao = await _uma(ana)
    await ana.sql(
        "UPDATE core.study_sessions SET status = 'done', actual_min = 40 RETURNING 1"
    )
    await _move(ana, sessao.event_ref, "2027-01-20")
    assert (await ana.sessoes())[0].scheduled_start == sessao.scheduled_start


async def test_remarcar_a_pulada_e_uma_sessao_nova(ana) -> None:
    """A falta continua contando: é o que dispara o aviso de §5.9.8."""
    sessao = await _uma(ana)
    await ana.sql("UPDATE core.study_sessions SET status = 'skipped' RETURNING 1")
    await _move(ana, sessao.event_ref, "2027-01-20")
    pulada, nova = await ana.sessoes()
    assert (pulada.id, pulada.status, pulada.event_ref) == (sessao.id, "skipped", None)
    assert (nova.status, nova.event_ref) == ("planned", sessao.event_ref)
    await _move(ana, sessao.event_ref, "2027-01-22")
    assert len(await ana.sessoes()) == 2


async def test_apagar_o_evento_tira_a_sessao_do_que_ha_a_fazer(ana) -> None:
    sessao = await _uma(ana)
    ontem = "now() - interval '1 day'"
    await ana.sql(
        f"UPDATE core.study_sessions SET scheduled_start = {ontem}, "
        f"scheduled_end = {ontem} + interval '1 hour' RETURNING 1"
    )
    assert len(await ana.le("/study/sessions/pending")) == 1
    r = await ana.c.delete(f"{V1}/calendar/events/{sessao.event_ref}", headers=ana.auth)
    assert r.status_code == 204
    assert await ana.le("/study/sessions/pending") == []
    assert (await ana.le("/study/subjects"))[0]["sessions_planned"] == 0
    assert (await ana.le("/reports/period"))["study_planned"] == 0


# ---------------------------------------------------------------
# O tempo real corrige a próxima estimativa
# ---------------------------------------------------------------
async def _conclui_todas(ana, minutos: int) -> None:
    for s in await ana.sessoes():
        if s.status == "planned":
            r = await ana.c.post(
                f"{V1}/study/sessions/{s.id}/mark",
                headers=ana.auth,
                json={"status": "done", "actual_min": minutos},
            )
            assert r.status_code == 200, r.text


async def test_o_tempo_real_corrige_o_proximo_plano(ana) -> None:
    await ana.aprova(await ana.propoe(topicos=[INTEGRAIS]))
    duas = await ana.sessoes()
    assert len(duas) == 2
    # Planejadas 120, feitas em 90: três quartos do previsto.
    await _conclui_todas(ana, 45)

    seguinte = await ana.monta(
        topicos=[INTEGRAIS, {"name": "Séries", "estimated_min": 80}]
    )
    assert seguinte["adjusted_topics"] == [
        {"topic": "Integrais", "estimated_min": 120, "calibrated_min": 90},
        {"topic": "Séries", "estimated_min": 80, "calibrated_min": 60},
    ]
    assert seguinte["estimated_hours"] == 2.5
    assert (await ana.monta("História", [INTEGRAIS]))["adjusted_topics"] == []


async def test_acertar_o_plano_corrigido_nao_desfaz_a_correcao(ana) -> None:
    await ana.aprova(await ana.propoe(topicos=[INTEGRAIS]))
    await _conclui_todas(ana, 45)
    await ana.aprova(await ana.propoe(topicos=[INTEGRAIS]))
    novas = [s for s in await ana.sessoes() if s.status == "planned"]
    previsto = sum((s.scheduled_end - s.scheduled_start).seconds for s in novas) // 60
    assert previsto == 90
    # A pessoa leva exatamente o que o plano corrigido previu.
    await _conclui_todas(ana, previsto // len(novas))
    assert await ana.sql(
        "SELECT estimated_min, calibrated_min FROM core.study_topics"
    ) == [(120, 90)]


async def test_outra_conta_nao_ve_nem_reaproveita(ana) -> None:
    await ana.aprova(await ana.propoe())
    auth = await _conta(ana.c)
    eu = (await ana.c.get(f"{V1}/auth/me", headers=auth)).json()["id"]
    bia = Conta(ana.c, auth, UUID(eu))
    assert await bia.le("/study/subjects") == []
    await bia.aprova(await bia.propoe(topicos=[SERIES]))
    assert len(await bia.sessoes()) == 1
    assert len(await ana.sessoes()) == 3


# ---------------------------------------------------------------
# Planos de antes (`jobs/converte_estudo.py`)
# ---------------------------------------------------------------
async def test_plano_antigo_so_vira_sessao_quando_mandam(ana, capsys) -> None:
    plano = await ana.propoe(antigo=True)
    await ana.aprova(plano)
    outro = await ana.propoe("Física", [SERIES], antigo=True)
    await ana.aprova(outro)
    assert await ana.sessoes() == []
    contas = [(ana.uid, "ana")]

    assert await converte_estudo.mostra(contas) == 4
    assert plano in capsys.readouterr().out
    assert await ana.sessoes() == []

    assert await converte_estudo.grava(contas, [UUID(plano)]) == {UUID(plano): 3}
    sessoes = await ana.sessoes()
    assert {(s.assunto, s.topico) for s in sessoes} == {
        ("Cálculo II", "Integrais"),
        ("Cálculo II", "Séries"),
    }
    assert None not in {s.event_ref for s in sessoes}
    assert (await ana.le("/study/subjects"))[0]["total_estimated_min"] == 180

    # De novo não duplica, e o que já virou sessão sai da lista.
    assert await converte_estudo.grava(contas, [UUID(plano)]) == {UUID(plano): 0}
    assert await converte_estudo.mostra(contas) == 1
    await _desfaz(ana, plano)
    assert await ana.sessoes() == []


async def test_plano_antigo_de_outra_conta_nao_e_tocado(ana) -> None:
    plano = await ana.propoe(antigo=True)
    await ana.aprova(plano)
    auth = await _conta(ana.c)
    bia = UUID((await ana.c.get(f"{V1}/auth/me", headers=auth)).json()["id"])
    feitos = await converte_estudo.grava([(bia, "bia")], [UUID(plano)])
    assert feitos == {UUID(plano): 0}
    assert await ana.sessoes() == []
