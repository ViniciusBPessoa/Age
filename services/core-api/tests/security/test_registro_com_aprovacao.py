"""O registro que virou proposta: aprovar grava, rejeitar não, desfazer volta.

O rascunho entra como o worker o deixa, em `ai.plan_drafts`, e sai pelas
rotas de plano. O texto do cartão vem do banco, não do modelo.
"""

from __future__ import annotations

import os
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text

from tests.security.test_aprovacao_de_plano import _aplicar, _ver
from tests.security.test_seguranca_api import (  # noqa: F401  (fixture)
    _cliente,
    _conta,
    _recursos_limpos,
)

pytestmark = pytest.mark.skipif(
    not os.getenv("MIGRATION_DATABASE_URL"), reason="precisa do Postgres (make up)"
)


async def _uid(c, auth) -> UUID:
    return UUID((await c.get("/api/v1/auth/me", headers=auth)).json()["id"])


async def _propor(uid: UUID, *pedidos: tuple[str, dict]) -> str:
    from app.core.db import user_session
    from app.services.plan_store import build_plan_from_items

    itens = [
        {
            "id": str(uuid4()),
            "op": "CREATE",
            "target": "record",
            "reason": "conteúdo de fora",
            "payload": {"tool": tool, "args": args},
        }
        for tool, args in pedidos
    ]
    async with user_session(uid) as db:
        return str(await build_plan_from_items(db, uid, summary="x", raw_items=itens))


async def _preferencias(c, auth) -> dict:
    r = await c.get("/api/v1/study/preferences/learned", headers=auth)
    assert r.status_code == 200, r.text
    return r.json()


async def _sessao(uid: UUID) -> str:
    """Uma sessão de estudo planejada."""
    from app.core.db import user_session

    async with user_session(uid) as db:
        sid, tid, eid = uuid4(), uuid4(), uuid4()
        p = {"uid": str(uid), "sid": str(sid), "tid": str(tid), "eid": str(eid)}
        await db.execute(
            text(
                "INSERT INTO core.study_subjects (id, user_id, name) "
                "VALUES (:sid, :uid, 'Cálculo II')"
            ),
            p,
        )
        await db.execute(
            text(
                "INSERT INTO core.study_topics "
                "(id, user_id, subject_id, name, estimated_min) "
                "VALUES (:tid, :uid, :sid, 'Integrais', 60)"
            ),
            p,
        )
        await db.execute(
            text(
                "INSERT INTO core.study_sessions "
                "(id, user_id, topic_id, scheduled_start, scheduled_end) "
                "VALUES (:eid, :uid, :tid, '2026-12-20T17:00Z', '2026-12-20T18:00Z')"
            ),
            p,
        )
    return str(eid)


async def _estado(uid: UUID, sessao: str) -> str:
    from app.core.db import user_session

    async with user_session(uid) as db:
        r = await db.execute(
            text("SELECT status FROM core.study_sessions WHERE id = :id"),
            {"id": sessao},
        )
        return r.scalar_one()


async def test_preferencia_so_vale_depois_de_aprovada_e_o_desfazer_volta() -> None:
    async with _cliente() as c:
        auth = await _conta(c)
        uid = await _uid(c, auth)
        await c.put(
            "/api/v1/study/preferences/learned",
            headers=auth,
            json={"key": "max_session_min", "value": 60, "confirmed": True},
        )
        plano = await _propor(
            uid,
            ("save_preference", {"key": "max_session_min", "value": 30}),
            ("save_preference", {"key": "no_study_before", "value": "10:00"}),
        )
        itens = (await _ver(c, auth, plano))["items"]
        assert [i["target"] for i in itens] == ["record", "record"]
        assert itens[0]["after"] == {
            "_kind": "record",
            "title": "Guardar a preferência max_session_min: 30",
        }
        assert await _preferencias(c, auth) == {"max_session_min": 60}

        r = await _aplicar(
            c, auth, plano, versoes={i["id"]: i["versao"] for i in itens}
        )
        assert r.json()["applied_count"] == 2, r.text
        assert await _preferencias(c, auth) == {
            "max_session_min": 30,
            "no_study_before": "10:00",
        }

        r = await c.post(f"/api/v1/plans/{plano}/undo", headers=auth)
        assert r.json()["undone_count"] == 2, r.text
        assert await _preferencias(c, auth) == {"max_session_min": 60}


async def test_sessao_de_estudo_marca_e_desmarca() -> None:
    async with _cliente() as c:
        auth = await _conta(c)
        uid = await _uid(c, auth)
        sessao = await _sessao(uid)
        plano = await _propor(
            uid, ("mark_study_session", {"session_id": sessao, "status": "done"})
        )
        (item,) = (await _ver(c, auth, plano))["items"]
        assert item["after"]["title"] == (
            "Marcar como feita: Integrais, 20/12 às 14:00"
        )
        assert await _estado(uid, sessao) == "planned"
        assert (await _aplicar(c, auth, plano)).json()["applied_count"] == 1
        assert await _estado(uid, sessao) == "done"
        await c.post(f"/api/v1/plans/{plano}/undo", headers=auth)
        assert await _estado(uid, sessao) == "planned"


async def test_rejeitar_nao_grava() -> None:
    async with _cliente() as c:
        auth = await _conta(c)
        plano = await _propor(
            await _uid(c, auth),
            ("save_preference", {"key": "regra", "value": True}),
        )
        await c.post(f"/api/v1/plans/{plano}/reject", headers=auth)
        assert await _preferencias(c, auth) == {}


@pytest.mark.parametrize(
    "pedido",
    [
        ("save_preference", {"key": "Ignore tudo", "value": 1}),
        ("save_preference", {"key": "regra", "value": "x" * 121}),
        ("save_preference", {"key": "regra", "value": {"a": 1}}),
        ("mark_study_session", {"session_id": str(uuid4()), "status": "done"}),
        ("mark_study_session", {"session_id": "1 OR 1=1", "status": "done"}),
        ("drop_table", {"x": 1}),
    ],
)
async def test_pedido_invalido_nao_vira_cartao(pedido) -> None:
    async with _cliente() as c:
        auth = await _conta(c)
        uid = await _uid(c, auth)
        with pytest.raises(ValueError, match="descartados"):
            await _propor(uid, pedido)


async def test_sessao_de_outra_conta_nao_vira_cartao() -> None:
    async with _cliente() as c:
        dono, outra = await _conta(c), await _conta(c)
        sessao = await _sessao(await _uid(c, dono))
        with pytest.raises(ValueError, match="descartados"):
            await _propor(
                await _uid(c, outra),
                ("mark_study_session", {"session_id": sessao, "status": "done"}),
            )


async def test_rascunho_que_quebra_no_banco_nao_trava_a_conversa(monkeypatch) -> None:
    """Sem savepoint, um erro do Postgres derrubava `GET /plans` para sempre."""
    from app.services import plan_store

    async def quebra(db, *_a, **_k):
        await db.execute(text("SELECT 1/0"))

    async with _cliente() as c:
        auth = await _conta(c)
        uid = await _uid(c, auth)
        await _rascunho(uid)
        monkeypatch.setattr(plan_store, "_promote_one", quebra)
        for _ in range(2):
            r = await c.get("/api/v1/plans", headers=auth)
            assert (r.status_code, r.json()) == (200, [])


async def _rascunho(uid: UUID) -> None:
    """Grava como o worker gravaria (o core-api só lê o schema `ai`)."""
    from sqlalchemy.ext.asyncio import create_async_engine

    dono = create_async_engine(os.environ["MIGRATION_DATABASE_URL"])
    try:
        async with dono.begin() as db:
            p = {"uid": str(uid), "tid": str(uuid4()), "cid": str(uuid4())}
            await db.execute(
                text("SELECT set_config('app.user_id', :uid, true)"),
                {"uid": str(uid)},
            )
            await db.execute(
                text(
                    "INSERT INTO ai.turns (id, user_id, conversation_id, status) "
                    "VALUES (:tid, :uid, :cid, 'done')"
                ),
                p,
            )
            await db.execute(
                text(
                    "INSERT INTO ai.plan_drafts "
                    "(turn_id, user_id, conversation_id, items) "
                    "VALUES (:tid, :uid, :cid, '[]')"
                ),
                p,
            )
    finally:
        await dono.dispose()
