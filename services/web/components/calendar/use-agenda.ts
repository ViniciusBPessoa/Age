/**
 * O que a agenda mostra: a visão, o dia, a janela buscada e o que há nela.
 */

"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  addDays,
  addMonths,
  addWeeks,
  endOfMonth,
  endOfWeek,
  format,
  startOfMonth,
  startOfWeek,
} from "date-fns";
import { ptBR } from "date-fns/locale";
import { useCallback, useEffect, useMemo, useState } from "react";

import {
  type Proposal,
  type TimelineView,
} from "@/components/calendar-timeline/calendar-timeline";
import { api } from "@/lib/api-client";
import { guardarUltimaVista, lerUltimaVista } from "@/lib/ultimo-lugar";
import type { AgeEvent, EventList, Plan } from "@/lib/types";

/** Dias que a visão de lista mostra a partir do dia escolhido. */
const DIAS_DA_LISTA = 30;

export function useAgenda() {
  const queryClient = useQueryClient();
  const [view, setViewState] = useState<TimelineView>("week");
  /*
   * A data de hoje so e decidida no CLIENTE: `new Date()` no render roda
   * no servidor e no navegador com relogios diferentes, e o React
   * acusava divergencia de hidratacao em `date={Date}`.
   */
  const [cursor, setCursor] = useState<Date | null>(null);

  useEffect(() => {
    const salva = lerUltimaVista();
    if (salva !== null) {
      setViewState(salva);
    } else if (globalThis.matchMedia?.("(max-width: 640px)").matches) {
      // No celular, sete colunas em 390px nao cabem: o padrao e o dia.
      setViewState("day");
    }
    setCursor(new Date());
  }, []);

  const setView = useCallback((proxima: TimelineView) => {
    setViewState(proxima);
    guardarUltimaVista(proxima);
  }, []);

  const dia = cursor ?? new Date(0);

  // A janela buscada é maior que a visível nas bordas do mês.
  const janela = useMemo(() => {
    if (view === "agenda") {
      return {
        start: dia.toISOString(),
        end: addDays(dia, DIAS_DA_LISTA).toISOString(),
      };
    }
    const base =
      view === "month"
        ? { from: startOfMonth(dia), to: endOfMonth(dia) }
        : { from: dia, to: dia };
    return {
      start: startOfWeek(base.from, { locale: ptBR }).toISOString(),
      end: endOfWeek(base.to, { locale: ptBR }).toISOString(),
    };
  }, [dia, view]);

  const events = useQuery({
    queryKey: ["events", janela.start, janela.end],
    queryFn: () =>
      api.get<EventList>("/calendar/events", {
        start: janela.start,
        end: janela.end,
      }),
  });

  const plans = useQuery({
    queryKey: ["plans", "proposed"],
    queryFn: () => api.get<Plan[]>("/plans", { status: "proposed" }),
  });

  const proposals = useMemo<Proposal[]>(() => {
    const out: Proposal[] = [];
    for (const plan of plans.data ?? []) {
      for (const item of plan.items) {
        if (item.status !== "pending" || item.target !== "event") continue;
        const after = item.after as {
          start?: string;
          end?: string;
          title?: string;
          serie?: unknown;
        } | null;
        if (!after?.start || !after.end) continue;
        out.push({
          id: item.id,
          title: after.title ?? "(proposto)",
          start: after.start,
          end: after.end,
          repete: Boolean(after.serie),
        });
      }
    }
    return out;
  }, [plans.data]);

  const planosPendentes = useMemo(
    () =>
      (plans.data ?? []).filter(
        (p) => p.status === "proposed" && p.items.some((i) => i.status === "pending"),
      ),
    [plans.data],
  );

  const byId = useMemo(() => {
    const map = new Map<string, AgeEvent>();
    for (const event of events.data?.events ?? []) map.set(event.id, event);
    return map;
  }, [events.data]);

  const recarregarEventos = useCallback(
    () => queryClient.invalidateQueries({ queryKey: ["events"] }),
    [queryClient],
  );
  const recarregarPropostas = useCallback(
    () => queryClient.invalidateQueries({ queryKey: ["plans", "proposed"] }),
    [queryClient],
  );

  const periodLabel = useMemo(() => {
    if (view === "month") return format(dia, "MMMM yyyy", { locale: ptBR });
    if (view === "day") {
      // No celular o nome inteiro do dia não cabe ao lado dos botões.
      const curto = globalThis.matchMedia?.("(max-width: 640px)").matches;
      return curto
        ? `${["dom", "seg", "ter", "qua", "qui", "sex", "sáb"][dia.getDay()]}, ${format(dia, "d MMM", { locale: ptBR })}`
        : format(dia, "EEEE, d 'de' MMMM", { locale: ptBR });
    }
    if (view === "agenda")
      return `${format(dia, "d 'de' MMM", { locale: ptBR })} – ${format(
        addDays(dia, DIAS_DA_LISTA),
        "d 'de' MMM",
        { locale: ptBR },
      )}`;
    const from = startOfWeek(dia, { locale: ptBR });
    const to = addDays(from, 6);
    return from.getMonth() === to.getMonth()
      ? `${format(from, "d")} – ${format(to, "d 'de' MMMM", { locale: ptBR })}`
      : `${format(from, "d 'de' MMM", { locale: ptBR })} – ${format(to, "d 'de' MMM", {
          locale: ptBR,
        })}`;
  }, [dia, view]);

  const shift = useCallback(
    (direction: -1 | 1) => {
      setCursor((current) => {
        const base = current ?? new Date();
        if (view === "month") return addMonths(base, direction);
        if (view === "day") return addDays(base, direction);
        if (view === "agenda") return addDays(base, direction * 7);
        return addWeeks(base, direction);
      });
    },
    [view],
  );

  return {
    view,
    setView,
    cursor,
    setCursor,
    shift,
    periodLabel,
    janela,
    events,
    proposals,
    planosPendentes,
    byId,
    recarregarEventos,
    recarregarPropostas,
  };
}

export type Agenda = ReturnType<typeof useAgenda>;
