"""O lembrete contra o banco: quem recebe, quantas vezes, e quando para (§5.12)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text

from app.adapters.push import Entrega
from app.core.db import system_session, user_session
from app.services import lembretes
from tests.integration.test_estudo_pela_conversa import ana  # noqa: F401
from tests.security.aparelho import aparelho_de_teste
from tests.security.test_autorizacao import V1, pytestmark  # noqa: F401
from tests.security.test_seguranca_api import _conta, _recursos_limpos  # noqa: F401


@pytest.fixture
def caixa(monkeypatch):
    """O que chegou aos aparelhos. `resposta` muda o que o serviço diz."""

    class Caixa(list):
        resposta = Entrega.OK

    recebidos = Caixa()

    async def finge(aparelho, mensagem, *, validade, transporte=None):
        recebidos.append((aparelho.endpoint, mensagem, validade))
        return recebidos.resposta

    monkeypatch.setattr(lembretes, "enviar", finge)
    return recebidos


async def _liga(c, auth, minutos=30) -> dict:
    r = await c.put(f"{V1}/reminders", headers=auth, json={"minutes": minutos})
    assert r.status_code == 200, r.text
    r = await c.post(
        f"{V1}/reminders/devices", headers=auth, json=aparelho_de_teste()
    )
    assert r.status_code == 201, r.text
    return r.json()


async def _marca(ana, titulo: str, inicio: datetime, **mais) -> str:  # noqa: F811
    r = await ana.c.post(
        f"{V1}/calendar/events",
        headers=ana.auth,
        json={
            "title": titulo,
            "start": inicio.isoformat(),
            "end": (inicio + timedelta(hours=1)).isoformat(),
            **mais,
        },
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def _da_conta(ana, agora) -> int:  # noqa: F811
    return await lembretes._da_conta(ana.uid, agora)


AMANHA = datetime.now(UTC).replace(microsecond=0) + timedelta(days=1)


async def test_avisa_uma_vez_na_hora_certa(ana, caixa) -> None:  # noqa: F811
    evento = await _marca(ana, "Dentista", AMANHA)
    await _liga(ana.c, ana.auth)

    assert await _da_conta(ana, AMANHA - timedelta(minutes=31)) == 0
    assert await _da_conta(ana, AMANHA - timedelta(minutes=30)) == 1
    assert await _da_conta(ana, AMANHA - timedelta(minutes=29)) == 0
    ((_, mensagem, validade),) = caixa
    assert mensagem["title"] == "Dentista"
    assert mensagem["url"].endswith(evento)
    assert validade == 1800


async def test_dois_processos_ao_mesmo_tempo_avisam_uma_vez(ana, caixa) -> None:  # noqa: F811
    await _marca(ana, "Dentista", AMANHA)
    await _liga(ana.c, ana.auth)
    quando = AMANHA - timedelta(minutes=20)
    feitos = await asyncio.gather(*[_da_conta(ana, quando) for _ in range(5)])
    assert sum(feitos) == len(caixa) == 1


async def test_o_que_nao_avisa(ana, caixa) -> None:  # noqa: F811
    await _liga(ana.c, ana.auth)
    await _marca(ana, "Feriado", AMANHA, all_day=True)
    apagado = await _marca(ana, "Cancelado", AMANHA)
    await ana.c.delete(f"{V1}/calendar/events/{apagado}", headers=ana.auth)
    assert await _da_conta(ana, AMANHA - timedelta(minutes=10)) == 0

    # Marcado agora para daqui a 10 minutos: a pessoa acabou de escrever.
    agora = datetime.now(UTC)
    await _marca(ana, "Já já", agora + timedelta(minutes=10))
    assert await _da_conta(ana, agora) == 0
    assert list(caixa) == []


async def test_remarcado_avisa_no_horario_novo(ana, caixa) -> None:  # noqa: F811
    evento = await _marca(ana, "Dentista", AMANHA)
    await _liga(ana.c, ana.auth)
    assert await _da_conta(ana, AMANHA - timedelta(minutes=10)) == 1
    novo = AMANHA + timedelta(hours=3)
    await ana.c.patch(
        f"{V1}/calendar/events/{evento}",
        headers=ana.auth,
        json={
            "start": novo.isoformat(),
            "end": (novo + timedelta(hours=1)).isoformat(),
        },
    )
    assert await _da_conta(ana, novo - timedelta(minutes=10)) == 1


async def test_falha_passageira_tenta_de_novo(ana, caixa) -> None:  # noqa: F811
    await _marca(ana, "Dentista", AMANHA)
    await _liga(ana.c, ana.auth)
    caixa.resposta = Entrega.FALHOU
    assert await _da_conta(ana, AMANHA - timedelta(minutes=20)) == 0
    caixa.resposta = Entrega.OK
    assert await _da_conta(ana, AMANHA - timedelta(minutes=19)) == 1


async def test_aparelho_que_sumiu_sai_da_lista(ana, caixa) -> None:  # noqa: F811
    await _marca(ana, "Dentista", AMANHA)
    assert len((await _liga(ana.c, ana.auth))["devices"]) == 1
    caixa.resposta = Entrega.ACABOU
    await _da_conta(ana, AMANHA - timedelta(minutes=20))
    assert (await ana.le("/reminders"))["devices"] == []


async def test_desligar_e_sair_da_conta_calam_o_aparelho(ana, caixa) -> None:  # noqa: F811
    await _marca(ana, "Dentista", AMANHA)
    await _liga(ana.c, ana.auth)
    await ana.c.put(f"{V1}/reminders", headers=ana.auth, json={"minutes": None})
    assert await _da_conta(ana, AMANHA - timedelta(minutes=20)) == 0

    await ana.c.put(f"{V1}/reminders", headers=ana.auth, json={"minutes": 30})
    async with user_session(ana.uid) as db:
        await db.execute(text("UPDATE core.sessions SET revoked_at = now()"))
    assert await _da_conta(ana, AMANHA - timedelta(minutes=20)) == 0
    assert list(caixa) == []


async def test_a_varredura_so_ve_quem_ligou_e_nada_alem_dos_minutos(ana) -> None:  # noqa: F811
    outra = await _conta(ana.c)
    await _liga(ana.c, ana.auth)
    async with system_session() as db:
        vistas = (
            await db.scalars(text("SELECT user_id FROM core.reminder_settings"))
        ).all()
        assert ana.uid in vistas
        for tabela in ("push_devices", "reminders_sent", "local_events"):
            n = await db.scalar(text(f"SELECT count(*) FROM core.{tabela}"))
            assert n == 0, tabela
    # E com usuário, cada um só enxerga a própria escolha.
    r = await ana.c.get(f"{V1}/reminders", headers=outra)
    assert r.json()["minutes"] is None and r.json()["devices"] == []


async def test_endereco_de_dentro_da_rede_e_recusado(ana) -> None:  # noqa: F811
    ruim = {**aparelho_de_teste(), "endpoint": "https://redis:6379/x"}
    r = await ana.c.post(f"{V1}/reminders/devices", headers=ana.auth, json=ruim)
    assert r.status_code == 400
    r = await ana.c.post(
        f"{V1}/reminders/devices",
        headers=ana.auth,
        json={**aparelho_de_teste(), "p256dh": "AAAA"},
    )
    assert r.status_code == 400


async def test_o_endereco_do_aparelho_fica_cifrado(ana) -> None:  # noqa: F811
    await _liga(ana.c, ana.auth)
    ((blob,),) = await ana.sql("SELECT subscription_enc FROM core.push_devices")
    assert b"googleapis" not in bytes(blob)


async def test_testar_agora(ana, caixa) -> None:  # noqa: F811
    r = await ana.c.post(f"{V1}/reminders/test", headers=ana.auth)
    assert r.status_code == 400
    await _liga(ana.c, ana.auth)
    r = await ana.c.post(f"{V1}/reminders/test", headers=ana.auth)
    assert r.json() == {"delivered": 1} and len(caixa) == 1
