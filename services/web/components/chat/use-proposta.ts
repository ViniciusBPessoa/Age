/**
 * A proposta desta conversa: qual é, aprovar, recusar e desfazer (§5.8).
 */

"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useState } from "react";

import { RequestFailed, api } from "@/lib/api-client";
import { mensagemDeFalha, versoesVistas } from "@/lib/resultado-do-apply";
import type { ApplyResult, Plan } from "@/lib/types";
import { rotaDoPlano, planoDaConversa } from "@/components/chat/regras";

export function useProposta({
  idAtivo,
  aoFalhar,
}: {
  idAtivo: string | null;
  aoFalhar: (mensagem: string) => void;
}) {
  const queryClient = useQueryClient();
  const [applying, setApplying] = useState(false);
  /*
   * O que acabou de ser aprovado, para oferecer desfazer.
   *
   * `/plans/<id>/undo` existe no core-api desde o M3, com janela de 7
   * dias, e a tela nunca ofereceu o botão: quem aprovava sem querer
   * tinha que apagar item por item na agenda.
   *
   * Vive no estado do turno, não numa lista persistente: desfazer é
   * reação ao que acabou de acontecer. Passou da conversa, o caminho
   * é a tela de agenda.
   */
  const [aplicado, setAplicado] = useState<{
    planId: string;
    count: number;
    plano: Plan;
    itemIds: string[];
  } | null>(null);
  const [desfazendo, setDesfazendo] = useState(false);

  /*
   * A proposta pendente DESTA conversa, buscada sempre.
   *
   * Era `enabled: turnoComPlano !== null`, e o `turnoComPlano` so era
   * preenchido num lugar: o evento `plan` do SSE. Nada o restaurava.
   * O resultado e o relato "tu nunca confirma porra nenhuma": dar F5,
   * trocar de tela, ou mandar a mensagem seguinte (que limpava o
   * estado) destruia o cartao de aprovacao para sempre, mesmo com o
   * plano vivo e `proposed` no banco, respondendo em
   * `GET /plans?status=proposed`. A tela so parava de perguntar.
   *
   * Agora a presenca do cartao e funcao do SERVIDOR, nao de um estado
   * de turno que so existe em memoria. O evento `plan` virou gatilho
   * de refetch: ele diz "olha de novo agora", nao "pode olhar".
   *
   * `status=proposed` faz o core-api promover os rascunhos pendentes
   * antes de listar, entao esta chamada e tambem o que materializa o
   * plano que o worker acabou de propor.
   */
  /*
   * A lista INTEIRA de propostas vivas, não só a da conversa aberta.
   *
   * O cartão usa `planoDaConversa` para achar a desta conversa; o
   * aviso de pendente usa o resto. Antes a query já descartava as
   * outras aqui dentro, e era por isso que uma proposta deixada sem
   * resposta em outra conversa não aparecia em lugar nenhum — o caso
   * do Toy Story que ficou cinco dias esperando.
   *
   * `enabled` sem `idAtivo`: numa conversa nova ainda não existe id, e
   * é justamente aí que avisar importa.
   */
  const propostas = useQuery({
    queryKey: ["plan", "propostos"],
    queryFn: () => api.get<Plan[]>("/plans?status=proposed"),
    staleTime: 10_000,
  });
  // `refetch` continua vindo da query de verdade: quem recalcula um
  // horário precisa recarregar do servidor, e um objeto literal sem
  // ele quebraria na hora do clique — não no `tsc`.
  const plan = {
    data: planoDaConversa(propostas.data ?? [], idAtivo),
    refetch: propostas.refetch,
  };

  /**
   * Recusar a proposta inteira.
   *
   * Recebe o id na renderização, quando `plan.data` comprovadamente
   * existe, em vez de ler `plan.data?.id` dentro do callback: entre o
   * clique e a chamada a consulta pode ter sido invalidada, e o
   * TypeScript estava certo em reclamar.
   *
   * O erro é exibido. Antes havia um `.catch(() => undefined)` aqui, e
   * foi ele que deixou o 404 passar despercebido oito vezes seguidas.
   */
  function rejeitarPlano(plano: Plan) {
    return async () => {
      try {
        await api.post(rotaDoPlano(plano, "reject"));
        // Quem decide se o cartao sai e o servidor: o plano passa a
        // `rejected` e deixa de aparecer na lista de propostos.
        await queryClient.invalidateQueries({ queryKey: ["plan"] });
      } catch (err) {
        aoFalhar(
          err instanceof RequestFailed
            ? err.message
            : "Não consegui descartar esta proposta.",
        );
      }
    };
  }

  async function applyPlan(itemIds: string[], confirmBlocking: boolean) {
    /*
     * `plan.data.id`, NUNCA `turnoComPlano`.
     *
     * O id do plano é outro, descoberto pela consulta acima. Esta
     * linha usava o id do turno, então todo clique em "Aprovar"
     * mandava o número errado para `/plans/<id>/apply` e levava 404.
     * A variável se chamava `planId`, e o nome foi metade da causa.
     *
     * O relato foi "apareceu o pop-up para selecionar, só que não
     * funcionou, deu algum erro". No log: 8 tentativas, 8 respostas
     * 404, e a pessoa clicou oito vezes porque a tela nunca disse o
     * que havia de errado.
     */
    const plano = plan.data;
    if (!plano) {
      aoFalhar(
        "Perdi a referência desta proposta. Recarregue a página para " +
          "vê-la de novo; nada foi agendado.",
      );
      return;
    }
    setApplying(true);
    try {
      const result = await api.post<ApplyResult>(rotaDoPlano(plano, "apply"), {
        item_ids: itemIds,
        confirm_blocking: confirmBlocking,
        versoes: versoesVistas(plano),
      });
      if (result.applied_count > 0) {
        // O plano deixa de ser `proposed` e some da consulta. A cópia
        // segura a proposta na tela para a mudança de estado ser vista.
        const falharam = new Set(result.failed.map((x) => x.item_id));
        setAplicado({
          planId: plano.id,
          count: result.applied_count,
          plano,
          itemIds: itemIds.filter((id) => !falharam.has(id)),
        });
      }
      /*
       * A agenda, a lista e A PROPOSTA mudaram.
       *
       * `["plan"]` entrou aqui porque o cartao deixou de ser apagado a
       * mao: se o plano continuar `proposed` (foi o que acontece numa
       * recusa por conflito), ele VOLTA, que e o certo. Antes um
       * `setTurnoComPlano(null)` apagava o cartao mesmo quando nada
       * tinha sido aplicado.
       */
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["plan"] }),
        queryClient.invalidateQueries({ queryKey: ["plans"] }),
        queryClient.invalidateQueries({ queryKey: ["events"] }),
        queryClient.invalidateQueries({ queryKey: ["tasks"] }),
        queryClient.invalidateQueries({ queryKey: ["conversations"] }),
      ]);
      /*
       * Nada entrou tem de aparecer, SEMPRE.
       *
       * A condicao aqui era `manual_fix_needed.length > 0`, e um
       * FAILED nao popula essa lista: o caso mais comum de fracasso
       * era o unico mudo. Ver `mensagemDeFalha`.
       */
      const aviso = mensagemDeFalha(result);
      if (aviso !== null) aoFalhar(aviso);
    } catch (err) {
      aoFalhar(err instanceof RequestFailed ? err.message : "Não consegui aplicar.");
      // Recusado porque a proposta mudou: a tela mostra a de agora.
      void queryClient.invalidateQueries({ queryKey: ["plan"] });
    } finally {
      setApplying(false);
    }
  }

  const esquecerAplicado = useCallback(() => setAplicado(null), []);

  async function desfazer() {
    if (!aplicado) return;
    setDesfazendo(true);
    try {
      await api.post(`/plans/${aplicado.planId}/undo`);
      setAplicado(null);
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["events"] }),
        queryClient.invalidateQueries({ queryKey: ["tasks"] }),
      ]);
    } catch (err) {
      aoFalhar(err instanceof RequestFailed ? err.message : "Não consegui desfazer.");
    } finally {
      setDesfazendo(false);
    }
  }

  /*
   * A cópia aprovada segura a proposta na tela para a mudança de estado
   * ser vista; depois, manda o que o servidor diz estar proposto.
   */
  const planoNaTela =
    aplicado?.plano ?? (plan.data?.status === "proposed" ? plan.data : null);

  return {
    propostos: propostas.data ?? [],
    recarregar: plan.refetch,
    planoNaTela,
    temProposta: plan.data != null,
    applying,
    applyPlan,
    rejeitarPlano,
    aplicado,
    esquecerAplicado,
    desfazendo,
    desfazer,
  };
}
