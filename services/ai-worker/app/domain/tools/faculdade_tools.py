"""Grade de aulas e provas (§5.5.1 e §5.11).

A grade costuma vir de uma foto ou de um PDF. O modelo lê a tabela; o
código faz a conta que ele erra: em que data cai a primeira segunda-feira,
quando a repetição acaba e se a hora de fim vem depois da de começo. Aula
que não fecha volta como recusada, com o motivo, em vez de sumir.
"""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from app.domain.tools.registry import ToolCategory, ToolContext, register_tool

_DIAS = ("MO", "TU", "WE", "TH", "FR", "SA", "SU")
# Uma grade cheia tem por volta de dez matérias, com até três horários.
MAXIMO_DE_AULAS = 60
# Um ano letivo. Acima disto o core-api recusaria a série.
PERIODO_MAXIMO = timedelta(days=366)


_HORA = re.compile(r"(\d{1,2})(?:[:hH](\d{2})?)?")


def _hora(texto: str) -> time:
    """"08:00", "8h", "8h30" e "8", como aparecem numa grade."""
    achado = _HORA.fullmatch(texto.strip())
    if achado is None:
        raise ValueError("hora ilegível")
    return time(int(achado[1]), int(achado[2] or 0))


def _aula(aula: dict[str, Any], desde: date, ate: date, tz: ZoneInfo) -> dict[str, Any]:
    """Os dados da proposta, ou `ValueError` com o motivo em português."""
    titulo = str(aula.get("title") or "").strip()
    if not titulo:
        raise ValueError("sem o nome da matéria")
    dias = [d for d in _DIAS if d in set(aula.get("weekdays") or [])]
    if not dias:
        raise ValueError("sem dia da semana")
    try:
        comeca, termina = _hora(str(aula["start"])), _hora(str(aula["end"]))
    except (KeyError, ValueError) as exc:
        raise ValueError("horário ilegível") from exc
    if termina <= comeca:
        raise ValueError("termina antes de começar")

    primeira = next(
        (
            dia
            for n in range(7)
            if _DIAS[(dia := desde + timedelta(days=n)).weekday()] in dias
        ),
        desde,
    )
    if primeira > ate:
        raise ValueError("o período acaba antes da primeira aula")

    fim = datetime.combine(ate, time(23, 59, 59), tz).astimezone(UTC)
    return {
        "title": titulo[:300],
        "first_start": datetime.combine(primeira, comeca, tz).isoformat(),
        "duration_min": (termina.hour * 60 + termina.minute)
        - (comeca.hour * 60 + comeca.minute),
        "rrule": f"FREQ=WEEKLY;BYDAY={','.join(dias)};UNTIL={fim:%Y%m%dT%H%M%SZ}",
        "location": str(aula.get("location") or "").strip()[:300] or None,
    }


@register_tool(
    name="propose_class_schedule",
    description=(
        "Propõe a grade de aulas inteira de uma vez: cada matéria vira um "
        "compromisso FIXO que se repete toda semana até o fim do período. "
        "Use quando a pessoa mandar a grade (foto, PDF ou texto). NÃO cria "
        "nada: vira proposta.\n\n"
        "Copie só o que está legível. Nunca complete célula borrada nem "
        "adivinhe sala ou horário: deixe a matéria de fora e diga qual. "
        "Se a mesma matéria tem horários diferentes em dias diferentes, "
        "mande uma linha para cada horário.\n\n"
        "O período vem da PESSOA ou do documento. Sem `last_day`, pergunte "
        "até quando vão as aulas antes de chamar."
    ),
    parameters={
        "type": "object",
        "properties": {
            "first_day": {
                "type": "string",
                "description": "primeiro dia de aula, AAAA-MM-DD. Já passou? Use hoje",
            },
            "last_day": {
                "type": "string",
                "description": "último dia de aula, AAAA-MM-DD",
            },
            "classes": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "title": {"type": "string", "description": "nome da matéria"},
                        "weekdays": {
                            "type": "array",
                            "items": {"type": "string", "enum": list(_DIAS)},
                        },
                        "start": {"type": "string", "description": "HH:MM"},
                        "end": {"type": "string", "description": "HH:MM"},
                        "location": {
                            "type": "string",
                            "description": "sala ou prédio, se estiver escrito",
                        },
                    },
                    "required": ["title", "weekdays", "start", "end"],
                },
            },
        },
        "required": ["first_day", "last_day", "classes"],
    },
    category=ToolCategory.WRITE,
)
async def propose_class_schedule(ctx: ToolContext, args: dict) -> dict:
    if ctx.plan_builder is None:
        return {"error": "não é possível propor mudança neste turno"}
    tz = ZoneInfo(ctx.timezone)
    try:
        desde = max(date.fromisoformat(args["first_day"]), datetime.now(tz).date())
        ate = date.fromisoformat(args["last_day"])
    except (KeyError, TypeError, ValueError):
        return {"error": "diga o primeiro e o último dia no formato AAAA-MM-DD"}
    if ate < desde:
        return {"error": "o período já terminou; confirme as datas com a pessoa"}
    if ate - desde > PERIODO_MAXIMO:
        return {"error": "período maior que um ano; confirme o último dia de aula"}

    aulas = args.get("classes") or []
    if not aulas:
        return {"error": "nenhuma aula informada"}

    propostas, recusadas = [], []
    for aula in aulas[:MAXIMO_DE_AULAS]:
        try:
            pronta = _aula(aula, desde, ate, tz)
        except (ValueError, AttributeError) as exc:
            nome = aula.get("title") if isinstance(aula, dict) else None
            recusadas.append({"title": nome, "why": str(exc)})
            continue
        ctx.plan_builder.stage_recurring(
            **pronta, reason="aula da sua grade", flexibility="fixed"
        )
        propostas.append(pronta["title"])
    recusadas += [
        {"title": a.get("title"), "why": "passou do limite de aulas por vez"}
        for a in aulas[MAXIMO_DE_AULAS:]
        if isinstance(a, dict)
    ]
    return {
        "staged": bool(propostas),
        "staged_classes": propostas,
        "refused": recusadas,
        "instruction": (
            "Nada está na agenda ainda. Peça para a pessoa conferir os "
            "horários no cartão, porque leitura de imagem erra número, e "
            "conte cada item de `refused` pelo nome."
        ),
    }


@register_tool(
    name="get_exams",
    description=(
        "As provas que ainda vêm, JÁ NA ORDEM em que pedem estudo, com quantos "
        "dias faltam, o peso e por que cada uma está nessa posição. Use antes "
        "de planejar estudo e quando perguntarem o que estudar primeiro. A "
        "ordem é calculada: cite, não refaça a conta."
    ),
    parameters={"type": "object", "properties": {}},
    category=ToolCategory.READ,
)
async def get_exams(ctx: ToolContext, args: dict) -> dict:
    if ctx.read_calendar is None:
        return {"error": "agenda não disponível neste turno"}
    return await ctx.read_calendar("exams")


@register_tool(
    name="propose_exam",
    description=(
        "Propõe cadastrar uma PROVA: matéria, data e, se a pessoa disser, "
        "quanto vale. Ela entra na agenda como compromisso fixo e passa a ser "
        "o prazo dos planos de estudo da mesma matéria. Use no lugar de "
        "`propose_event` sempre que for prova. NÃO cria nada: vira proposta."
    ),
    parameters={
        "type": "object",
        "properties": {
            "subject": {
                "type": "string",
                "description": "a matéria, igual ao nome usado no estudo",
            },
            "date": {"type": "string", "description": "AAAA-MM-DD"},
            "start": {
                "type": "string",
                "description": "HH:MM. Sem hora conhecida, não mande",
            },
            "end": {
                "type": "string",
                "description": "HH:MM. Sem fim conhecido, conta 2 horas",
            },
            "weight": {
                "type": "number",
                "description": "peso ou valor, só se a pessoa ou o documento disser",
            },
            "location": {"type": "string"},
            "reason": {
                "type": "string",
                "description": "de onde veio a data, ex. 'você disse que é dia 20'",
            },
        },
        "required": ["subject", "date", "reason"],
    },
    category=ToolCategory.WRITE,
)
async def propose_exam(ctx: ToolContext, args: dict) -> dict:
    if ctx.plan_builder is None:
        return {"error": "não é possível propor mudança neste turno"}
    tz = ZoneInfo(ctx.timezone)
    materia = str(args.get("subject") or "").strip()[:200]
    if not materia:
        return {"error": "diga a matéria"}
    try:
        dia = date.fromisoformat(args["date"])
        comeca = _hora(args["start"]) if args.get("start") else None
        termina = _hora(args["end"]) if args.get("end") else None
        peso = float(args["weight"]) if args.get("weight") is not None else None
    except (KeyError, TypeError, ValueError):
        return {"error": "data AAAA-MM-DD, hora HH:MM e peso em número"}
    if peso is not None and not 0 < peso <= 100:
        return {"error": "o peso vai de 0 a 100"}

    if comeca is None:
        inicio = datetime.combine(dia, time(), tz)
        fim = datetime.combine(dia + timedelta(days=1), time(), tz)
    else:
        inicio = datetime.combine(dia, comeca, tz)
        fim = (
            datetime.combine(dia, termina, tz)
            if termina
            else inicio + timedelta(hours=2)
        )
    if fim <= inicio:
        return {"error": "a prova termina antes de começar; confira os horários"}
    if fim <= datetime.now(tz):
        return {"error": "essa data já passou; confirme com a pessoa"}

    item_id = ctx.plan_builder.stage_exam(
        subject=materia,
        weight=peso,
        start=inicio.isoformat(),
        end=fim.isoformat(),
        all_day=comeca is None,
        location=str(args.get("location") or "").strip()[:300] or None,
        reason=str(args.get("reason") or "prova que você informou"),
    )
    return {"staged": True, "diff_item_id": item_id, "all_day": comeca is None}
