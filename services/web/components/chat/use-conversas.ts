/**
 * A lista de conversas e as mudanças nela.
 */

"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";

import { RequestFailed, api } from "@/lib/api-client";
import { esquecerUltimaConversa, lerUltimaConversa } from "@/lib/ultimo-lugar";
import type { Conversation } from "@/lib/types";

interface ConversationPage {
  items: Conversation[];
  next_cursor: string | null;
}

export function useConversas({
  idAtivo,
  aoMudar,
}: {
  idAtivo: string | null;
  /** Recebe a frase do erro, ou `null` quando deu certo. */
  aoMudar: (erro: string | null) => void;
}) {
  const router = useRouter();
  const queryClient = useQueryClient();

  const conversations = useQuery({
    queryKey: ["conversations"],
    queryFn: () => api.get<ConversationPage>("/conversations", { limit: 50 }),
    // O título é gerado por um job assíncrono com `_defer_by=3`
    // (§6.2.2): no `done` do turno ele ainda não existe, e a
    // invalidação feita ali traz a conversa sem ele — depois nada mais
    // busca, e a sidebar fica "Sem título" até trocar de tela.
    //
    // A condição vive na query, e não num `setTimeout` após o `done`,
    // porque aqui ela vale para qualquer conversa sem título, não só
    // para a que acabou de ser criada: enquanto houver alguma, a lista
    // volta a buscar; quando todas têm, o polling para sozinho.
    refetchInterval: (query) =>
      query.state.data?.items.some((c) => c.title === null) ? 4000 : false,
    // Sem isto o polling pausa quando a janela perde o foco, e é
    // justamente aí que o título costuma chegar: a pessoa manda a
    // mensagem e troca de aba enquanto espera.
    refetchIntervalInBackground: true,
  });

  async function mutateConversation(run: () => Promise<unknown>) {
    /*
     * Renomear, fixar, arquivar e apagar passam por aqui.
     *
     * O erro aparece em vez de desaparecer. Com o `.catch(() =>
     * undefined)` que havia antes, um rename que falhasse voltava ao
     * título antigo no refetch, sem nada explicando: parecia que o
     * clique não pegou, e a pessoa tentava de novo.
     *
     * A invalidação roda nos dois casos, de propósito: se falhou, a
     * lista volta ao estado real do servidor.
     */
    try {
      await run();
      aoMudar(null);
    } catch (err) {
      aoMudar(
        err instanceof RequestFailed
          ? err.message
          : "Não consegui salvar essa mudança na conversa.",
      );
    } finally {
      await queryClient.invalidateQueries({ queryKey: ["conversations"] });
    }
  }

  function buscar(term: string) {
    void queryClient.fetchQuery({
      queryKey: ["conversations"],
      queryFn: () =>
        api.get<ConversationPage>("/conversations", {
          limit: 50,
          q: term || undefined,
        }),
    });
  }

  const renomear = (id: string, title: string) =>
    mutateConversation(() => api.patch(`/conversations/${id}`, { title }));
  const fixar = (id: string, pinned: boolean) =>
    mutateConversation(() =>
      api.post(`/conversations/${id}/${pinned ? "pin" : "unpin"}`),
    );
  const arquivar = (id: string) =>
    mutateConversation(() => api.post(`/conversations/${id}/archive`));
  const mudar = (id: string, campos: Record<string, unknown>) =>
    mutateConversation(() => api.patch(`/conversations/${id}`, campos));

  async function apagar(id: string) {
    await mutateConversation(() => api.del(`/conversations/${id}`));
    // Esquece antes de navegar: a navegação lê o valor
    // guardado, e apontar para uma conversa apagada daria tela
    // de erro no lugar do chat.
    if (id === lerUltimaConversa()) esquecerUltimaConversa();
    if (id === idAtivo) router.replace("/chat");
  }

  async function apagarVarias(ids: string[]) {
    /*
     * Em série, não com `Promise.all`.
     *
     * Apagar 20 conversas de uma vez dispararia 20 requisições
     * simultâneas, e o rate limit do core-api (§2219) responde
     * 429 ao excedente: o usuário veria "apaguei tudo" com
     * metade ainda na lista. Em série é mais lento e termina.
     */
    for (const id of ids) {
      await api.del(`/conversations/${id}`).catch(() => undefined);
    }
    await queryClient.invalidateQueries({ queryKey: ["conversations"] });
    const lembrada = lerUltimaConversa();
    if (lembrada && ids.includes(lembrada)) esquecerUltimaConversa();
    if (idAtivo && ids.includes(idAtivo)) {
      router.replace("/chat");
    }
  }

  async function ramificar(id: string) {
    try {
      const forked = await api.post<Conversation>(`/conversations/${id}/fork`, {});
      await queryClient.invalidateQueries({ queryKey: ["conversations"] });
      router.push(`/chat/${forked.id}`);
    } catch {
      // Silencioso de propósito: ramificar é ação secundária, e
      // um alerta modal por falha nela interromperia o fluxo
      // principal sem o usuário ter perdido nada.
    }
  }

  return {
    itens: conversations.data?.items ?? [],
    carregando: conversations.isLoading,
    buscar,
    renomear,
    fixar,
    arquivar,
    mudar,
    apagar,
    apagarVarias,
    ramificar,
  };
}
