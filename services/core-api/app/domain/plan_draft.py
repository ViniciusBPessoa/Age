"""Do rascunho do modelo ao item do plano (§5.7).

Sem I/O: o evento e a tarefa que o rascunho cita já chegam resolvidos.
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from uuid import UUID, uuid4

from app.domain.plan_diff import (
    DiffItem,
    Op,
    Target,
)
from app.ports.calendar import Event, Flexibility
from app.ports.tasks import Priority, Task

log = logging.getLogger("core-api.plan_store")


def build_item(
    *,
    op: str,
    target: str,
    reason: str,
    payload: dict,
    sequence: int,
    existing: dict[str, Event],
    existing_tasks: dict[str, Task],
    timezone: str,
    write_calendar_id: str,
    write_list_id: str,
    blocos_resolvidos: dict[str, tuple[str, datetime]] | None = None,
) -> DiffItem | None:
    from zoneinfo import ZoneInfo

    tz = ZoneInfo(timezone)

    def parse(value: str) -> datetime:
        moment = datetime.fromisoformat(value)
        # Modelo às vezes manda sem fuso; assume o do usuário em vez de
        # recusar, porque recusar perderia a proposta inteira.
        return moment if moment.tzinfo else moment.replace(tzinfo=tz)

    if target == "task":
        return build_task_item(
            op=op,
            reason=reason,
            payload=payload,
            sequence=sequence,
            existing_tasks=existing_tasks,
            write_list_id=write_list_id,
            parse=parse,
            blocos_resolvidos=blocos_resolvidos or {},
        )

    match op:
        case "CREATE":
            start = parse(payload["start"])
            if payload.get("duration_min"):
                end = start + timedelta(minutes=int(payload["duration_min"]))
            else:
                end = parse(payload["end"])

            return DiffItem(
                id=uuid4(),
                target=Target.EVENT,
                op=Op.CREATE,
                reason=reason,
                sequence=sequence,
                after=Event(
                    id=None,
                    calendar_id=write_calendar_id,
                    title=payload["title"],
                    start=start,
                    end=end,
                    description=payload.get("description"),
                    recurrence=payload.get("rrule"),
                    flexibility=Flexibility(
                        payload.get("flexibility", "flexible")
                    ),
                    source="age",
                    # Ocorrência de série: o evento sabe de qual rotina
                    # veio, e é isso que permite mover uma ocorrência
                    # sem perder a aderência dela.
                    routine_id=payload.get("routine_id"),
                ),
            )

        case "MOVE":
            before = existing.get(payload["event_id"])
            if before is None:
                # O modelo pode alucinar um evento. Descartar é melhor
                # que propor mudança em algo que não existe (§9.5).
                raise ValueError(
                    f"evento {payload['event_id']} não existe na agenda"
                )

            from dataclasses import replace

            return DiffItem(
                id=uuid4(),
                target=Target.EVENT,
                op=Op.MOVE,
                reason=reason,
                sequence=sequence,
                target_ref=before.id,
                before=before,
                after=replace(
                    before,
                    start=parse(payload["new_start"]),
                    end=parse(payload["new_end"]),
                ),
            )

        case "DELETE":
            before = existing.get(payload["event_id"])
            if before is None:
                raise ValueError(
                    f"evento {payload['event_id']} não existe na agenda"
                )
            return DiffItem(
                id=uuid4(),
                target=Target.EVENT,
                op=Op.DELETE,
                reason=reason,
                sequence=sequence,
                target_ref=before.id,
                before=before,
            )

        case _:
            raise ValueError(f"operação não suportada: {op}")


def relink(
    items: list[DiffItem],
    raw_items: list[dict],
    draft_to_item: dict[str, UUID],
) -> list[DiffItem]:
    """Reconstrói os vínculos do par ligado (§5.7.1)."""
    from dataclasses import replace as _replace

    links_by_item: dict[UUID, list[UUID]] = {}
    for raw in raw_items:
        source = draft_to_item.get(str(raw.get("id")))
        if source is None:
            continue
        for linked_draft_id in raw.get("links") or []:
            target_item = draft_to_item.get(str(linked_draft_id))
            if target_item is not None:
                links_by_item.setdefault(source, []).append(target_item)

    if not links_by_item:
        return items

    return [
        _replace(item, links=tuple(links_by_item[item.id]))
        if item.id in links_by_item
        else item
        for item in items
    ]


def build_task_item(
    *,
    op: str,
    reason: str,
    payload: dict,
    sequence: int,
    existing_tasks: dict[str, Task],
    write_list_id: str,
    parse,
    blocos_resolvidos: dict[str, tuple[str, datetime]] | None = None,
) -> DiffItem | None:
    """Monta um item de tarefa a partir do rascunho (§5.7)."""
    from dataclasses import replace as _replace

    def refs_de_blocos() -> tuple[tuple[str, str], ...]:
        """Os blocos existentes que esta tarefa passa a cobrir (§5.7.1).

        Revalidado AQUI, e não só na ferramenta que empilhou: entre
        propor e aprovar o usuário pode ter apagado o bloco, e um
        vínculo para evento que não existe mais faria a lista dizer
        "tempo reservado" apontando para o vazio.

        Bloco que não resolve é DESCARTADO, não erro: perder o vínculo
        é degradação (a tarefa nasce sem horário, visível na tela);
        levantar aqui mataria a tarefa inteira junto, que é pior e não
        é o que o usuário pediu.
        """
        resolvidos = blocos_resolvidos or {}
        out: list[tuple[str, str]] = []
        for bruto in payload.get("event_refs") or []:
            ref = str(bruto)
            achado = resolvidos.get(ref)
            if achado is None:
                log.info("vínculo descartado: bloco %s não existe mais", ref)
                continue
            kind, _fim = achado
            if (kind, ref) not in out:
                out.append((kind, ref))
        return tuple(out)

    def due_fields() -> dict:
        out: dict = {}
        if payload.get("due_at"):
            moment = parse(payload["due_at"])
            out["due_at"] = moment
            out["due_date"] = moment.date()
        elif payload.get("due_date"):
            out["due_date"] = date.fromisoformat(payload["due_date"])
            out["due_at"] = None
        return out

    match op:
        case "CREATE":
            if not payload.get("title"):
                raise ValueError("tarefa sem título")
            estimated = payload.get("estimated_min")
            return DiffItem(
                id=uuid4(),
                target=Target.TASK,
                op=Op.CREATE,
                reason=reason,
                sequence=sequence,
                after=Task(
                    id=None,
                    list_id=payload.get("list_id") or write_list_id,
                    title=payload["title"],
                    notes=payload.get("notes"),
                    priority=(
                        Priority(payload["priority"])
                        if payload.get("priority")
                        else None
                    ),
                    estimated=(
                        timedelta(minutes=int(estimated))
                        if estimated
                        else None
                    ),
                    # O tema que agrupa a tarefa com as irmãs vai aqui,
                    # como primeira etiqueta. `labels` ja atravessa todo
                    # o resto do caminho — coluna, adaptador, capacidade
                    # do provedor, `_task_json` e `TaskOut` — e faltava
                    # so neste ponto, que e justamente onde a tarefa
                    # nasce por proposta. Sem esta linha o tema morre
                    # entre a conversa e o banco, calado.
                    labels=tuple(payload.get("labels") or ()),
                    source="age",
                    **due_fields(),
                ),
                event_refs=refs_de_blocos(),
            )

        case "UPDATE" | "MOVE":
            before = existing_tasks.get(str(payload.get("task_id")))
            if before is None:
                # O modelo pode alucinar uma tarefa. Descartar é melhor
                # que propor mudança em algo que não existe (§9.5).
                raise ValueError(
                    f"tarefa {payload.get('task_id')} não existe na lista"
                )

            changes: dict = due_fields()
            if payload.get("title"):
                changes["title"] = payload["title"]
            if payload.get("priority"):
                changes["priority"] = Priority(payload["priority"])
            if payload.get("estimated_min"):
                changes["estimated"] = timedelta(
                    minutes=int(payload["estimated_min"])
                )
            if payload.get("list_id"):
                changes["list_id"] = payload["list_id"]

            if not changes:
                raise ValueError("UPDATE de tarefa sem nenhuma mudança")

            # `MOVE` em tarefa é mudança de PRAZO ou de LISTA; qualquer
            # outro campo é `UPDATE`. A distinção existe para a UI dar
            # destaque diferente — repactuar prazo merece, mudar nota
            # não.
            touches_schedule = bool(
                {"due_at", "due_date", "list_id"} & set(changes)
            )
            return DiffItem(
                id=uuid4(),
                target=Target.TASK,
                op=Op.MOVE if touches_schedule else Op.UPDATE,
                reason=reason,
                sequence=sequence,
                target_ref=before.id,
                before=before,
                after=_replace(before, **changes),
            )

        case "COMPLETE":
            before = existing_tasks.get(str(payload.get("task_id")))
            if before is None:
                raise ValueError(
                    f"tarefa {payload.get('task_id')} não existe na lista"
                )
            if before.is_done:
                # Já concluída: propor de novo seria um cartão sem
                # efeito, que só gasta a atenção de quem revisa.
                raise ValueError(f"'{before.title}' já está concluída")
            return DiffItem(
                id=uuid4(),
                target=Target.TASK,
                op=Op.COMPLETE,
                reason=reason,
                sequence=sequence,
                target_ref=before.id,
                before=before,
            )

        case "DELETE":
            before = existing_tasks.get(str(payload.get("task_id")))
            if before is None:
                raise ValueError(
                    f"tarefa {payload.get('task_id')} não existe na lista"
                )
            return DiffItem(
                id=uuid4(),
                target=Target.TASK,
                op=Op.DELETE,
                reason=reason,
                sequence=sequence,
                target_ref=before.id,
                before=before,
            )

        case "REORDER":
            ordered = [str(x) for x in (payload.get("ordered_ids") or [])]
            known = [tid for tid in ordered if tid in existing_tasks]
            if not known:
                raise ValueError("REORDER sem nenhuma tarefa conhecida")
            first = existing_tasks[known[0]]
            return DiffItem(
                id=uuid4(),
                target=Target.TASK,
                op=Op.REORDER,
                reason=reason,
                sequence=sequence,
                target_ref=payload.get("list_id") or first.list_id,
                before=first,
                after=first,
                reorder_ids=tuple(known),
            )

        case "LINK":
            before = existing_tasks.get(str(payload.get("task_id")))
            if before is None:
                raise ValueError(
                    f"tarefa {payload.get('task_id')} não existe na lista"
                )
            refs = refs_de_blocos()
            if not refs:
                # Todos os blocos sumiram entre propor e aprovar. Sem
                # nenhum, o item não tem o que fazer: `LINK` sem destino
                # seria um cartão que aplica e não muda nada.
                raise ValueError(
                    f"'{before.title}': nenhum dos blocos existe mais"
                )
            return DiffItem(
                id=uuid4(),
                target=Target.TASK,
                op=Op.LINK,
                reason=reason,
                sequence=sequence,
                target_ref=before.id,
                event_refs=refs,
            )

        case _:
            raise ValueError(f"operação de tarefa não suportada: {op}")
