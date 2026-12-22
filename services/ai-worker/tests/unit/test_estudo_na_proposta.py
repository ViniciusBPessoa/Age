"""O bloco de estudo atravessa a proposta sem o worker mexer nele (§5.5)."""

from __future__ import annotations

import json
from uuid import uuid4

from app.domain.tools.registry import ToolContext
from app.domain.tools.study_tools import propose_study_plan
from app.staging import StagingBuilder

BLOCO = {"assunto": "Cálculo II", "topico": "Integrais", "estimado_min": 60}


async def _propoe(**extra) -> tuple[dict, list[dict]]:
    async def core(_metodo: str, **_kw) -> dict:
        return {
            "sessions": [
                {
                    "title": "Cálculo II: Integrais",
                    "start": "2027-01-12T10:00:00-03:00",
                    "end": "2027-01-12T11:00:00-03:00",
                    "reason": "horário livre",
                    "study": BLOCO,
                }
            ],
            "total_hours": 1.0,
            "days_used": 1,
            "fits": True,
            **extra,
        }

    ids = {"user_id": uuid4(), "conversation_id": uuid4()}
    builder = StagingBuilder(**ids)
    ctx = ToolContext(**ids, timezone="UTC", plan_builder=builder, read_calendar=core)
    resposta = await propose_study_plan(
        ctx, {"subject": "Cálculo II", "topics": [{"name": "x", "estimated_min": 60}]}
    )
    return resposta, json.loads(builder.to_json())


async def test_o_bloco_de_estudo_segue_no_rascunho() -> None:
    _, (item,) = await _propoe()
    assert item["target"] == "event"
    assert item["payload"]["study"] == BLOCO


async def test_correcao_da_estimativa_chega_ao_modelo() -> None:
    ajuste = [{"topic": "Integrais", "estimated_min": 120, "calibrated_min": 90}]
    resposta, _ = await _propoe(adjusted_topics=ajuste)
    assert resposta["adjusted_topics"] == ajuste
    assert "calibration_note" in resposta
    assert "calibration_note" not in (await _propoe(adjusted_topics=[]))[0]


def test_evento_comum_nao_ganha_bloco_de_estudo() -> None:
    builder = StagingBuilder(user_id=uuid4(), conversation_id=uuid4())
    builder.stage_create(title="Dentista", start="a", end="b", reason="c")
    (item,) = json.loads(builder.to_json())
    assert "study" not in item["payload"]
