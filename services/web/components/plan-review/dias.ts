/** Em que dias a proposta cai, e o que há em cada um. */

import { diaDe, diaMais } from "@/lib/parede";
import type { AgeEvent, PlanItem } from "@/lib/types";

export interface Payload {
  _kind?: string;
  title?: string;
  start?: string;
  end?: string;
  due_at?: string | null;
  due_date?: string | null;
  estimated_min?: number | null;
  flexibility?: string;
}

export function payload(value: Record<string, unknown> | null): Payload | null {
  return (value as Payload | null) ?? null;
}

/** Os dias em que a proposta mexe, em ordem. Um dia só ganha os vizinhos. */
export function diasDoPlano(items: PlanItem[], timezone: string): string[] {
  const dias = new Set<string>();
  for (const item of items) {
    if (item.target !== "event") continue;
    for (const p of [payload(item.before), payload(item.after)]) {
      if (p?.start) dias.add(diaDe(p.start, timezone));
    }
  }
  const ordem = [...dias].sort();
  if (ordem.length !== 1) return ordem;
  return [diaMais(ordem[0], -1), ordem[0], diaMais(ordem[0], 1)];
}

export function chaveDe(titulo: string | undefined, inicio: string): string {
  return `${titulo ?? ""}@${new Date(inicio).getTime()}`;
}

export function diaDoItem(item: PlanItem, timezone: string): string | null {
  if (item.target !== "event") return null;
  const inicio = payload(item.after)?.start ?? payload(item.before)?.start;
  return inicio ? diaDe(inicio, timezone) : null;
}

const NOMES = ["domingo", "segunda", "terça", "quarta", "quinta", "sexta", "sábado"];

/** `segunda, 21/12` */
export function nomeDoDia(dia: string): string {
  const [, mes, d] = dia.split("-");
  return `${NOMES[new Date(`${dia}T12:00:00`).getDay()]}, ${d}/${mes}`;
}

/** As sessões do dia e os compromissos em volta, na ordem do relógio. */
export function linhasDoDia(
  dia: string,
  items: PlanItem[],
  vizinhos: AgeEvent[],
  timezone: string,
): { quando: string; item?: PlanItem; ev?: AgeEvent }[] {
  const doPlano = items
    .filter((item) => diaDoItem(item, timezone) === dia)
    .map((item) => ({
      quando: payload(item.after)?.start ?? payload(item.before)?.start ?? "",
      item,
    }));
  const emVolta = vizinhos
    .filter((ev) => !ev.all_day && diaDe(ev.start, timezone) === dia)
    .map((ev) => ({ quando: ev.start, ev }));
  return [...doPlano, ...emVolta].sort(
    (a, b) => new Date(a.quando).getTime() - new Date(b.quando).getTime(),
  );
}
