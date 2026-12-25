/**
 * Edição direta (§8.0): arrastar, cor, flexibilidade, apagar e duplicar.
 * Toda mudança oferece volta.
 */

"use client";

import { useQueryClient } from "@tanstack/react-query";
import { format } from "date-fns";
import { useState } from "react";

import { type AvisoAgenda } from "@/components/calendar/aviso";
import { api } from "@/lib/api-client";
import { range } from "@/lib/format";
import type { AgeEvent, AlcanceDaSerie, EventColor, Flexibility } from "@/lib/types";

import { mensagem } from "./mensagem";
import type { Agenda } from "./use-agenda";

type Avisar = (texto: string, extra?: Omit<AvisoAgenda, "id" | "texto">) => void;

export function useEdicao({
  agenda,
  timezone,
  avisar,
  aoSumir,
}: {
  agenda: Agenda;
  timezone: string;
  avisar: Avisar;
  /** O evento saiu do lugar em que estava aberto. */
  aoSumir: () => void;
}) {
  const queryClient = useQueryClient();
  const { byId, janela, recarregarEventos, recarregarPropostas } = agenda;
  const [ocupado, setOcupado] = useState(false);

  async function patchEvento(id: string, corpo: Record<string, unknown>) {
    await api.patch<AgeEvent>(`/calendar/events/${id}`, corpo);
    await recarregarEventos();
  }

  async function aoSoltar(
    id: string,
    kind: "event" | "proposal",
    inicio: Date,
    fim: Date,
    acao: "mover" | "duracao",
  ) {
    if (kind === "proposal") {
      // Continua proposta: só muda o horário sugerido, como o "Remarcar".
      try {
        await api.patch(`/plans/items/${id}`, {
          start: inicio.toISOString(),
          end: fim.toISOString(),
        });
        await recarregarPropostas();
        avisar("Proposta remarcada. Ela ainda espera sua aprovação.");
      } catch (err) {
        avisar(mensagem(err, "Não consegui remarcar a proposta."), { tom: "erro" });
      }
      return;
    }
    const antes = byId.get(id);
    if (!antes) return;
    // Otimista: a grade já mostra onde o bloco caiu, sem esperar a rede.
    queryClient.setQueryData<{ events: AgeEvent[] }>(
      ["events", janela.start, janela.end],
      (velho) =>
        velho
          ? {
              ...velho,
              events: velho.events.map((e) =>
                e.id === id
                  ? { ...e, start: inicio.toISOString(), end: fim.toISOString() }
                  : e,
              ),
            }
          : velho,
    );
    try {
      await patchEvento(id, { start: inicio.toISOString(), end: fim.toISOString() });
      avisar(
        acao === "mover"
          ? `"${antes.title}" foi para ${range(inicio.toISOString(), fim.toISOString(), timezone)}.`
          : `"${antes.title}" agora vai até ${format(fim, "HH:mm")}.`,
        {
          desfazer: async () => {
            await patchEvento(id, { start: antes.start, end: antes.end });
          },
        },
      );
    } catch (err) {
      await recarregarEventos();
      avisar(mensagem(err, "Não consegui mudar o horário."), { tom: "erro" });
    }
  }

  async function mudarCor(ev: AgeEvent, cor: EventColor | null) {
    try {
      await patchEvento(ev.id, { color: cor });
    } catch (err) {
      avisar(mensagem(err, "Não consegui trocar a cor."), { tom: "erro" });
    }
  }

  async function mudarFlex(ev: AgeEvent, flexibility: Flexibility) {
    try {
      await api.patch<AgeEvent>(`/calendar/events/${ev.id}/flexibility`, {
        flexibility,
      });
      await recarregarEventos();
    } catch (err) {
      avisar(mensagem(err, "Não consegui mudar a flexibilidade."), { tom: "erro" });
    }
  }

  function corpoDe(ev: AgeEvent) {
    return {
      title: ev.title,
      start: ev.start,
      end: ev.end,
      description: ev.description,
      location: ev.location,
      all_day: ev.all_day,
      flexibility: ev.flexibility,
      color: ev.color,
    };
  }

  async function apagar(ev: AgeEvent, alcance: AlcanceDaSerie = "este") {
    setOcupado(true);
    try {
      await api.del(`/calendar/events/${ev.id}?scope=${alcance}`);
      aoSumir();
      await recarregarEventos();
      avisar(
        alcance === "este"
          ? `"${ev.title}" apagado.`
          : alcance === "seguintes"
            ? `"${ev.title}" apagado deste dia em diante.`
            : `"${ev.title}" apagado em todas as datas.`,
        {
          desfazer: async () => {
            await api.post(`/calendar/events/${ev.id}/restore`);
            await recarregarEventos();
          },
        },
      );
    } catch (err) {
      avisar(mensagem(err, "Não consegui apagar."), { tom: "erro" });
    } finally {
      setOcupado(false);
    }
  }

  async function duplicar(ev: AgeEvent) {
    // Mesmo horário na semana seguinte: é o "repetir isto" mais comum.
    const semana = 7 * 86_400_000;
    setOcupado(true);
    try {
      const copia = await api.post<AgeEvent>("/calendar/events", {
        ...corpoDe(ev),
        start: new Date(new Date(ev.start).getTime() + semana).toISOString(),
        end: new Date(new Date(ev.end).getTime() + semana).toISOString(),
      });
      aoSumir();
      await recarregarEventos();
      avisar(`Cópia criada na semana seguinte.`, {
        desfazer: async () => {
          await api.del(`/calendar/events/${copia.id}`);
          await recarregarEventos();
        },
      });
    } catch (err) {
      avisar(mensagem(err, "Não consegui duplicar."), { tom: "erro" });
    } finally {
      setOcupado(false);
    }
  }

  return { ocupado, aoSoltar, mudarCor, mudarFlex, apagar, duplicar };
}
