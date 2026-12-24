"""A aprovação de um plano vale uma vez, para o dono e para o que ele viu.

Reproduzido contra o sistema no ar antes da correção: repetir o pedido de
aprovação criava o evento de novo (5 pedidos simultâneos, 5 eventos), e
aprovar uma tela desatualizada aplicava o horário novo sem ninguém ver.
"""

from __future__ import annotations

import asyncio
import os
from uuid import UUID

import pytest

from tests.security.test_seguranca_api import (  # noqa: F401  (fixture)
    _cliente,
    _conta,
    _recursos_limpos,
)

pytestmark = pytest.mark.skipif(
    not os.getenv("MIGRATION_DATABASE_URL"), reason="precisa do Postgres (make up)"
)
DIA = {"start": "2027-01-11T00:00:00-03:00", "end": "2027-01-16T00:00:00-03:00"}


def _item(hora: int, titulo: str = "Estudar") -> dict:
    return {
        "id": str(hora),
        "op": "CREATE",
        "target": "event",
        "reason": "horário livre",
        "payload": {
            "title": titulo,
            "start": f"2027-01-12T{hora:02d}:00:00-03:00",
            "end": f"2027-01-12T{hora + 1:02d}:00:00-03:00",
        },
    }


async def _plano(cliente, auth, *horas: int) -> str:
    """Um plano só de agenda, como o que nasce da conversa."""
    from app.core.db import user_session
    from app.services.plan_store import build_plan_from_items

    uid = UUID((await cliente.get("/api/v1/auth/me", headers=auth)).json()["id"])
    async with user_session(uid) as db:
        itens = [_item(h) for h in horas]
        return str(await build_plan_from_items(db, uid, summary="x", raw_items=itens))


async def _ver(cliente, auth, plano: str) -> dict:
    r = await cliente.get(f"/api/v1/plans/{plano}", headers=auth)
    assert r.status_code == 200, r.text
    return r.json()


async def _aplicar(cliente, auth, plano: str, **corpo):
    return await cliente.post(
        f"/api/v1/plans/{plano}/apply", headers=auth, json=corpo
    )


async def _eventos(cliente, auth) -> int:
    r = await cliente.get("/api/v1/calendar/events", headers=auth, params=DIA)
    assert r.status_code == 200, r.text
    return len(r.json()["events"])


def _codigo(r) -> str:
    return r.json()["detail"]["error"]["code"]


async def test_repetir_a_aprovacao_nao_cria_de_novo() -> None:
    async with _cliente() as c:
        auth = await _conta(c)
        plano = await _plano(c, auth, 14)
        assert (await _aplicar(c, auth, plano)).json()["applied_count"] == 1
        de_novo = await _aplicar(c, auth, plano)
        assert de_novo.status_code == 409
        assert _codigo(de_novo) == "plan_already_decided"
        assert await _eventos(c, auth) == 1


async def test_cinco_aprovacoes_ao_mesmo_tempo_valem_uma() -> None:
    async with _cliente() as c:
        auth = await _conta(c)
        plano = await _plano(c, auth, 14, 16)
        rs = await asyncio.gather(*[_aplicar(c, auth, plano) for _ in range(5)])
        assert sorted(r.status_code for r in rs) == [200, 409, 409, 409, 409]
        assert await _eventos(c, auth) == 2


async def test_outra_conta_nao_aprova_nem_rejeita() -> None:
    async with _cliente() as c:
        dono, outra = await _conta(c), await _conta(c)
        plano = await _plano(c, dono, 14)
        assert (await _aplicar(c, outra, plano)).status_code == 404
        r = await c.post(f"/api/v1/plans/{plano}/reject", headers=outra)
        assert r.status_code == 404
        assert (await _ver(c, dono, plano))["status"] == "proposed"
        assert await _eventos(c, dono) == 0


async def test_versao_antiga_nao_e_aplicada() -> None:
    """Outra aba mudou o horário depois de esta tela ter carregado."""
    async with _cliente() as c:
        auth = await _conta(c)
        plano = await _plano(c, auth, 14)
        visto = (await _ver(c, auth, plano))["items"][0]
        r = await c.patch(
            f"/api/v1/plans/items/{visto['id']}",
            headers=auth,
            json={
                "start": "2027-01-13T09:00:00-03:00",
                "end": "2027-01-13T10:00:00-03:00",
            },
        )
        assert r.status_code == 204, r.text

        velha = {visto["id"]: visto["versao"]}
        r = await _aplicar(c, auth, plano, versoes=velha)
        assert (r.status_code, _codigo(r)) == (409, "plan_changed")
        # Omitir a versão de um item também não serve: ele não foi visto.
        r = await _aplicar(c, auth, plano, versoes={})
        assert (r.status_code, _codigo(r)) == (409, "plan_changed")
        assert await _eventos(c, auth) == 0

        agora = (await _ver(c, auth, plano))["items"][0]
        assert agora["versao"] != visto["versao"]
        r = await _aplicar(c, auth, plano, versoes={agora["id"]: agora["versao"]})
        assert r.json()["applied_count"] == 1


async def test_item_descartado_nao_volta_pela_aprovacao() -> None:
    async with _cliente() as c:
        auth = await _conta(c)
        plano = await _plano(c, auth, 14, 16)
        a, b = [i["id"] for i in (await _ver(c, auth, plano))["items"]]
        await c.delete(f"/api/v1/plans/items/{a}", headers=auth)
        r = await _aplicar(c, auth, plano, item_ids=[a, b])
        assert (r.status_code, _codigo(r)) == (409, "plan_changed")
        r = await _aplicar(c, auth, plano, item_ids=[b])
        assert r.json()["applied_count"] == 1
        assert await _eventos(c, auth) == 1


async def test_id_que_nao_e_do_plano_nao_rejeita_a_proposta() -> None:
    """Antes, nenhum item casava e o plano saía como rejeitado."""
    async with _cliente() as c:
        auth = await _conta(c)
        plano = await _plano(c, auth, 14)
        alheio = "00000000-0000-4000-8000-000000000001"
        r = await _aplicar(c, auth, plano, item_ids=[alheio])
        assert r.status_code == 409
        assert (await _ver(c, auth, plano))["status"] == "proposed"


async def test_rejeitar_nao_muda_plano_ja_aplicado() -> None:
    async with _cliente() as c:
        auth = await _conta(c)
        plano = await _plano(c, auth, 14)
        await _aplicar(c, auth, plano)
        await c.post(f"/api/v1/plans/{plano}/reject", headers=auth)
        assert (await _ver(c, auth, plano))["status"] == "applied"


async def test_desfazer_duas_vezes_ao_mesmo_tempo_desfaz_uma() -> None:
    async with _cliente() as c:
        auth = await _conta(c)
        plano = await _plano(c, auth, 14)
        await _aplicar(c, auth, plano)
        url = f"/api/v1/plans/{plano}/undo"
        rs = await asyncio.gather(*[c.post(url, headers=auth) for _ in range(3)])
        assert sorted(r.status_code for r in rs) == [200, 404, 404]
        assert await _eventos(c, auth) == 0


async def test_a_resposta_so_sai_depois_de_gravar() -> None:
    """O que foi confirmado precisa existir no pedido seguinte."""
    async with _cliente() as c:
        auth = await _conta(c)
        for i in range(25):
            r = await c.post("/api/v1/tasks", headers=auth, json={"title": f"t{i}"})
            assert r.status_code == 201, r.text
            lista = (await c.get("/api/v1/tasks", headers=auth)).json()
            assert r.json()["id"] in {t["id"] for t in lista}


def test_a_transacao_fecha_antes_da_resposta() -> None:
    """A corrida acima depende do relógio; a declaração, não."""
    from typing import get_args

    from app.core.deps import DbSession

    assert get_args(DbSession)[1].scope == "function"
