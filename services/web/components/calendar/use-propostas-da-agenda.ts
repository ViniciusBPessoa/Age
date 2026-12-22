/**
 * As propostas vistas da agenda: aprovar, descartar e remarcar.
 */

"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import { type Proposal } from "@/components/calendar-timeline/calendar-timeline";
import { api } from "@/lib/api-client";
import { mensagemDeFalha, versoesVistas } from "@/lib/resultado-do-apply";
import type { AgeEvent, ApplyResult, Plan } from "@/lib/types";

import { mensagem } from "./mensagem";
import type { Agenda } from "./use-agenda";

export function usePropostasDaAgenda(agenda: Agenda, avisar: (texto: string) => void) {
  const queryClient = useQueryClient();
  const { janela, proposals, planosPendentes, recarregarPropostas } = agenda;
  /** Os eventos que a última aprovação criou, para a passagem de cor. */
  const [recem, setRecem] = useState<Set<string>>();
  useEffect(() => {
    if (!recem) return;
    const t = setTimeout(() => setRecem(undefined), 2500);
    return () => clearTimeout(t);
  }, [recem]);

  const [gerenciando, setGerenciando] = useState(false);
  const [remarcando, setRemarcando] = useState<Proposal | null>(null);
  const [novoInicio, setNovoInicio] = useState("");
  const [ocupado, setOcupado] = useState(false);
  const [erroDescarte, setErroDescarte] = useState<string | null>(null);

  async function descartar(itemId: string) {
    setOcupado(true);
    setErroDescarte(null);
    try {
      await api.del(`/plans/items/${itemId}`);
      await recarregarPropostas();
    } catch (err) {
      setErroDescarte(
        mensagem(err, "Não consegui descartar essa proposta. Tente de novo."),
      );
    } finally {
      setOcupado(false);
    }
  }

  async function descartarPlano(plano: Plan) {
    setOcupado(true);
    setErroDescarte(null);
    try {
      await api.post(`/plans/${plano.id}/reject`);
      await queryClient.invalidateQueries({ queryKey: ["plans"] });
    } catch (err) {
      setErroDescarte(mensagem(err, "Não consegui descartar esta proposta."));
    } finally {
      setOcupado(false);
    }
  }

  async function aplicar(plano: Plan, itemIds: string[], confirmBlocking: boolean) {
    setOcupado(true);
    setErroDescarte(null);
    const chave = ["events", janela.start, janela.end];
    const naTela = () =>
      queryClient.getQueryData<{ events: AgeEvent[] }>(chave)?.events ?? [];
    const antes = new Set(naTela().map((e) => e.id));
    try {
      const result = await api.post<ApplyResult>(`/plans/${plano.id}/apply`, {
        item_ids: itemIds,
        confirm_blocking: confirmBlocking,
        versoes: versoesVistas(plano),
      });
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["plans"] }),
        queryClient.invalidateQueries({ queryKey: ["events"] }),
        queryClient.invalidateQueries({ queryKey: ["tasks"] }),
      ]);
      const falha = mensagemDeFalha(result);
      if (falha !== null) {
        setErroDescarte(falha);
      } else if (planosPendentes.length <= 1) {
        setGerenciando(false);
        setRecem(new Set(naTela().flatMap((e) => (antes.has(e.id) ? [] : [e.id]))));
        avisar("Pronto, está na sua agenda.");
      }
    } catch (err) {
      setErroDescarte(mensagem(err, "Não consegui aplicar."));
      // Recusado porque a proposta mudou: a tela mostra a de agora.
      void queryClient.invalidateQueries({ queryKey: ["plans"] });
    } finally {
      setOcupado(false);
    }
  }

  async function descartarTudo() {
    setOcupado(true);
    try {
      // Em série: o rate limit do core-api responde 429 ao excedente.
      let falhas = 0;
      for (const proposta of proposals) {
        try {
          await api.del(`/plans/items/${proposta.id}`);
        } catch {
          falhas += 1;
        }
      }
      await recarregarPropostas();
      if (falhas > 0) {
        setErroDescarte(
          falhas === proposals.length
            ? "Não consegui descartar as propostas. Tente de novo."
            : `Descartei parte delas: ${falhas} não saíram.`,
        );
        return;
      }
      setErroDescarte(null);
      setGerenciando(false);
    } finally {
      setOcupado(false);
    }
  }

  async function salvarRemarcacao() {
    if (!remarcando || !novoInicio) return;
    const duracao =
      new Date(remarcando.end).getTime() - new Date(remarcando.start).getTime();
    const inicio = new Date(novoInicio);
    setOcupado(true);
    try {
      await api.patch(`/plans/items/${remarcando.id}`, {
        start: inicio.toISOString(),
        end: new Date(inicio.getTime() + duracao).toISOString(),
      });
      await recarregarPropostas();
      setRemarcando(null);
    } finally {
      setOcupado(false);
    }
  }

  return {
    recem,
    gerenciando,
    setGerenciando,
    remarcando,
    setRemarcando,
    novoInicio,
    setNovoInicio,
    ocupado,
    erroDescarte,
    descartar,
    descartarPlano,
    aplicar,
    descartarTudo,
    salvarRemarcacao,
  };
}

export type PropostasDaAgenda = ReturnType<typeof usePropostasDaAgenda>;
