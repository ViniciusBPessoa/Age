/**
 * Um turno, do envio ao fim: o eco da mensagem, o texto chegando, as
 * ferramentas e o erro. O ciclo está descrito em `chat-screen.tsx`.
 */

"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";

import { type ToolTrace } from "@/components/chat/messages";
import { migrarRascunho } from "@/lib/rascunho";
import { RequestFailed, api } from "@/lib/api-client";
import { subscribeToTurn, toolLabel, type StreamEvent } from "@/lib/sse";
import { guardarUltimaConversa } from "@/lib/ultimo-lugar";
import type { Conversation, Plan } from "@/lib/types";
import {
  insistirAteAparecer,
  planoDaConversa,
  podeNavegarParaNova,
} from "@/components/chat/regras";

export function useTurno({
  conversationId,
  aoEnviar,
}: {
  conversationId: string | null;
  /** Antes de cada envio: o que era reação ao turno passado sai da tela. */
  aoEnviar: () => void;
}) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const [streaming, setStreaming] = useState(false);
  /*
   * A mensagem que acabou de ser enviada, enquanto o servidor nao a
   * devolve. Sem isto o texto digitado SOME ao apertar Enter: a lista
   * vem do banco e so e recarregada depois, entao durante toda a
   * primeira ida a rede a tela nao mostra o que a pessoa escreveu.
   */
  const [ecoLocal, setEcoLocal] = useState<string | null>(null);
  const [streamingText, setStreamingText] = useState("");
  const [traces, setTraces] = useState<ToolTrace[]>([]);
  const [turnError, setTurnError] = useState<string | null>(null);
  const unsubscribe = useRef<(() => void) | null>(null);
  // Em ref: na primeira mensagem a conversa nasce no meio do envio, e o
  // `handleEvent` daquele turno já foi criado sem o id dela.
  const conversaDoTurno = useRef<string | null>(null);
  // Um turno por vez nesta tela, contado desde antes do POST.
  const ocupado = useRef(false);
  const montada = useRef(false);
  // Turno que já chegou ao fim aqui: o servidor ainda pode apontá-lo como
  // sem resposta (o que falhou), e religar repetiria o erro sem parar.
  const encerrados = useRef(new Set<string>());

  /*
   * A conversa criada DENTRO desta tela, antes de a URL mudar.
   *
   * Relato: "na primeira mensagem o feedback não aparece, e só consigo
   * ver a resposta se der F5; a partir da segunda funciona".
   *
   * A causa era o `router.replace(/chat/<id>)` disparado assim que a
   * conversa nascia, no meio do turno. `/chat` e `/chat/[id]` são duas
   * páginas diferentes, então a troca REMONTA o ChatScreen: o
   * `useState` do streaming volta a `false`, o texto acumulado se
   * perde, e o `useEffect` de limpeza fecha o EventSource do turno que
   * estava em curso. O turno continuava no servidor e terminava bem —
   * por isso o F5 mostrava a resposta — mas a tela que o acompanhava
   * já não existia.
   *
   * A navegação agora espera o turno acabar (`done`). Até lá o id vive
   * aqui, o que mantém as queries de mensagens e de plano apontando
   * para a conversa certa sem trocar de página.
   */
  const [novaConversa, setNovaConversa] = useState<string | null>(null);
  const idAtivo = conversationId ?? novaConversa;

  // A URL alcançou o id que estava só no estado: a página certa montou
  // e a muleta não é mais necessária.
  useEffect(() => {
    if (conversationId && conversationId === novaConversa) {
      setNovaConversa(null);
    }
  }, [conversationId, novaConversa]);

  // A URL só muda depois que o turno termina. Remontar a tela aqui é
  // inofensivo: não há mais stream aberto nem texto parcial a perder, e
  // a mensagem já foi recarregada do banco.
  useEffect(() => {
    if (podeNavegarParaNova(streaming, novaConversa, conversationId)) {
      router.replace(`/chat/${novaConversa}`);
    }
  }, [streaming, novaConversa, conversationId, router]);

  // Encerra o stream ao sair da tela. Sem isto, trocar de conversa
  // deixaria o EventSource anterior vivo, e os tokens do turno antigo
  // continuariam chegando na conversa nova.
  useEffect(() => {
    montada.current = true;
    return () => {
      montada.current = false;
      ocupado.current = false;
      unsubscribe.current?.();
    };
  }, []);

  const handleEvent = useCallback(
    (event: StreamEvent) => {
      switch (event.type) {
        case "tool_start":
          setTraces((previous) => [
            ...previous,
            { name: event.name, label: toolLabel(event.name), done: false },
          ]);
          break;
        case "tool_end":
          setTraces((previous) => {
            const next = [...previous];
            // De trás para frente: a mesma tool pode rodar duas vezes
            // num turno, e marcar a primeira ocorrência deixaria a
            // segunda girando para sempre.
            for (let i = next.length - 1; i >= 0; i -= 1) {
              if (next[i].name === event.name && !next[i].done) {
                next[i] = {
                  ...next[i],
                  done: true,
                  ok: event.ok,
                  summary: event.summary,
                  fontes: event.fontes,
                };
                break;
              }
            }
            return next;
          });
          break;
        case "token":
          setStreamingText((previous) => previous + event.delta);
          break;
        case "plan":
          /*
           * Gatilho, nao porta.
           *
           * A promocao de `ai.plan_drafts` para `core.plans` e preguicosa
           * e roda DENTRO do `GET /plans`, entao a primeira busca pode
           * chegar antes de o plano existir. Antes isso era fatal, porque
           * este evento era a UNICA coisa que ligava a consulta; agora a
           * consulta vive por conta propria e isto so apressa a descoberta.
           */
          void insistirAteAparecer(async () => {
            await queryClient.invalidateQueries({ queryKey: ["plan"] });
            const propostos = queryClient.getQueryData<Plan[]>(["plan", "propostos"]);
            return planoDaConversa(propostos ?? [], conversaDoTurno.current);
          });
          break;
        case "done":
          setStreaming(false);
          // A mensagem ja esta no banco: o eco sai para nao duplicar.
          setEcoLocal(null);
          // Recarrega do banco: a mensagem persistida é a fonte, e o
          // texto acumulado no cliente era só a pré-visualização.
          void queryClient.invalidateQueries({ queryKey: ["messages"] });
          void queryClient.invalidateQueries({ queryKey: ["conversations"] });
          setStreamingText("");
          break;
        case "error":
          setStreaming(false);
          setTurnError(event.message);
          break;
      }
    },
    [queryClient],
  );

  const acompanhar = useCallback(
    (turnId: string, conversa: string) => {
      conversaDoTurno.current = conversa;
      unsubscribe.current?.();
      unsubscribe.current = subscribeToTurn(turnId, {
        onEvent: (event) => {
          if (event.type === "done" || event.type === "error") {
            encerrados.current.add(turnId);
          }
          handleEvent(event);
        },
        onClose: () => {
          ocupado.current = false;
          setStreaming(false);
        },
        onError: () => {
          ocupado.current = false;
          setStreaming(false);
          setTurnError(
            "Perdi a conexão com a resposta. O turno pode ter continuado, recarregue para ver.",
          );
        },
      });
    },
    [handleEvent],
  );

  /**
   * Religa num turno que começou antes de esta tela existir (§7.1).
   *
   * Relato: "fiz uma solicitação, fui para a rotina, e quando voltei não
   * tinha resposta, raciocínio, nada". Sair fecha o stream, e nada o abria
   * de novo. Ler do começo refaz os passos e o texto como estavam.
   */
  const retomar = useCallback(
    (turnId: string, conversa: string) => {
      if (ocupado.current || encerrados.current.has(turnId)) return;
      ocupado.current = true;
      setTurnError(null);
      setTraces([]);
      setStreamingText("");
      setStreaming(true);
      acompanhar(turnId, conversa);
    },
    [acompanhar],
  );

  async function send(text: string, attachmentIds: string[] = [], deepSearch = false) {
    setTurnError(null);
    // O aviso de "entrou na agenda" vale para o que acabou de
    // acontecer. Mantê-lo durante o turno seguinte o transformaria em
    // mobília, e o botão de desfazer apontaria para um plano velho.
    aoEnviar();
    setTraces([]);
    setStreamingText("");
    /*
     * O cartao de aprovacao NAO e limpo aqui.
     *
     * Havia um `setTurnoComPlano(null)` nesta linha, e ele era um dos
     * caminhos do relato: fazer uma pergunta de acompanhamento ("e se
     * fosse mais cedo?") apagava da tela a proposta pendente, embora
     * ela continuasse viva no banco. Quem decide se o cartao fica e o
     * servidor, pelo status do plano.
     */
    /*
     * O turno COMECA aqui, antes de qualquer ida a rede.
     *
     * `setStreaming(true)` ficava depois de criar a conversa, e a
     * criacao so acontece na PRIMEIRA mensagem. O efeito era o relato:
     * "toda vez que um usuario inicia um chat novo, ele nao traz aquela
     * mensagem de feedback na parte de baixo [...] so a partir da segunda
     * mensagem que isso acontece".
     *
     * Era literal. Da segunda em diante o ramo de criar conversa e
     * pulado e o indicador aparecia no mesmo tique do clique; na
     * primeira, ele esperava duas idas a rede, e durante elas a tela
     * continuava mostrando os quatro exemplos, como se o envio nao
     * tivesse acontecido.
     */
    ocupado.current = true;
    setStreaming(true);
    setEcoLocal(text);
    let targetId = idAtivo;
    try {
      // Primeira mensagem sem conversa: cria uma. O título vem depois,
      // automático (§6.2.2).
      if (!targetId) {
        const created = await api.post<Conversation>("/conversations", {});
        targetId = created.id;
        // Guarda em estado e NÃO navega: trocar de página agora
        // remontaria esta tela e mataria o turno que está por começar.
        // A URL é acertada no `done`.
        setNovaConversa(created.id);
        // O rascunho foi escrito antes de a conversa existir, na chave
        // `nova`. Sem migrar, ele ficaria preso lá e a marca de
        // pendente apareceria na conversa errada.
        migrarRascunho(created.id);
        // Sem `await`: a lista de conversas da barra lateral nao e
        // requisito para o turno comecar, e esperar por ela atrasava a
        // primeira resposta por uma ida a rede inteira.
        void queryClient.invalidateQueries({ queryKey: ["conversations"] });
      }

      const accepted = await api.post<{ turn_id: string }>(
        `/conversations/${targetId}/messages`,
        {
          content: text,
          client_turn_id: crypto.randomUUID(),
          // Só vai no corpo quando há anexo: mandar `[]` em toda
          // mensagem mudaria o payload de 100% dos envios por causa de
          // um caso que é minoria.
          ...(attachmentIds.length > 0 ? { attachment_ids: attachmentIds } : {}),
          // Mesmo criterio do anexo: so vai no corpo quando ligado, para
          // o payload da mensagem comum nao mudar.
          ...(deepSearch ? { deep_search: true } : {}),
        },
      );

      // A mensagem foi aceita: quem sair agora volta para esta conversa, e
      // não para a tela vazia, mesmo que a URL ainda seja `/chat`.
      guardarUltimaConversa(targetId);

      await queryClient.invalidateQueries({ queryKey: ["messages", targetId] });

      // Saiu durante a ida à rede: um stream aberto aqui ficaria sem dono.
      if (!montada.current) return;
      acompanhar(accepted.turn_id, targetId);
    } catch (err) {
      ocupado.current = false;
      setStreaming(false);
      setEcoLocal(null);
      setTurnError(
        err instanceof RequestFailed ? err.message : "Não consegui enviar a mensagem.",
      );
    }
  }

  return {
    idAtivo,
    streaming,
    ecoLocal,
    streamingText,
    traces,
    turnError,
    setTurnError,
    send,
    retomar,
  };
}
