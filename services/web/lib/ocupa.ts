import type { AgeEvent } from "@/lib/types";

/**
 * Se o compromisso tira o horário do livre. Dia inteiro do Age é lembrete e
 * não tira; o do Google diz ele mesmo ("ocupado" ou "disponível"). A mesma
 * regra de `Event.ocupa`, no core-api.
 */
export function ocupa(ev: Pick<AgeEvent, "all_day" | "external">): boolean {
  return ev.external ? ev.external.busy : !ev.all_day;
}
