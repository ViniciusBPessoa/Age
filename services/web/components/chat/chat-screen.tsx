/**
 * A tela principal (§8.1): conversa à esquerda, sidebar, e o plano
 * aparecendo inline quando é proposto.
 *
 * O ciclo de um turno, do ponto de vista desta tela:
 *
 *   1. POST /conversations/{id}/messages  -> 202 {turn_id, stream_url}
 *   2. abre o SSE em /turns/{id}/stream
 *   3. tool_start/tool_end  -> linhas de progresso (§8.1)
 *   4. token                -> texto crescendo
 *   5. plan                 -> busca o plano e mostra o diff
 *   6. done                 -> recarrega a conversa e encerra
 *
 * Sair da tela fecha o SSE e não o turno. Ao voltar, a conversa traz
 * `pending_turn_id` e o passo 2 recomeça do primeiro evento.
 *
 * O passo 5 merece nota, e já custou um bug que chegou ao usuário.
 * O diff completo vem por HTTP, não pelo stream, porque ele é grande e
 * porque ter endereço é o que permite recarregar a página sem perder a
 * proposta. Mas o `plan_id` do evento **não serve** como endereço:
 *
 * O worker publica `plan_id=turn_id` (ver `run_turn.py`, com o
 * comentário "resolvido na promoção"), porque ele não pode saber o id
 * final — quem converte o rascunho em plano é o core-api, em
 * `promote_drafts`, gerando um id NOVO. A resolução que o comentário
 * prometia nunca existiu aqui, então esta tela pedia
 * `GET /plans/{turn_id}`, levava 404, e o cartão de aprovação
 * simplesmente não aparecia.
 *
 * O efeito para quem usa foi pior que uma tela vazia: o Age respondia
 * em texto que ia agendar as coisas, e nada aparecia para aprovar.
 * Parecia que tinha agendado sozinho, sem pedir licença — exatamente o
 * contrário do que §5.8 garante. (Nada era escrito na agenda; medido:
 * zero eventos até o `/apply`.)
 *
 * A correção busca o plano `proposed` mais recente DESTA conversa, que
 * é o que o `GET /plans?status=proposed` já promove e ordena. Filtrar
 * por conversa importa: um plano antigo não resolvido em outra
 * conversa faria esta tela mostrar a proposta errada.
 */

"use client";

import { useQuery } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";

import { ChatEmptyState, MessageList } from "@/components/chat/messages";
import { Composer } from "@/components/chat/composer";
import { ConversationSidebar } from "@/components/conversation-list/sidebar";
import { PlanReviewNaAgenda } from "@/components/plan-review/plan-review";
import { BarraDaConversa } from "@/components/chat/barra-da-conversa";
import { ProximosDias } from "@/components/chat/proximos-dias";
import { PropostasPendentes } from "@/components/chat/propostas-pendentes";
import { Alerta, Gaveta, LoadError } from "@/components/ui";
import { useAnexos } from "./anexos-do-composer";
import { SobreposicaoDeArraste } from "./arrastar-imagem";
import { api } from "@/lib/api-client";
import { guardarUltimaConversa } from "@/lib/ultimo-lugar";
import { AvisoDeAplicado } from "./aviso-de-aplicado";
import { useArrasteNaConversa } from "./use-arraste-na-conversa";
import { useConversas } from "./use-conversas";
import { useProposta } from "./use-proposta";
import { useTurno } from "./use-turno";
import type {
  CalendarRef,
  Credential,
  ExternalChanges,
  KeySource,
  Me,
  MessagePage,
  ProviderInfo,
  Target,
} from "@/lib/types";
import { comEcoLocal, mostraEstadoVazio } from "@/components/chat/regras";
import { usePedido } from "@/lib/pedido";
import { ROTEIROS, type Roteiro } from "@/lib/roteiro";

export {
  rotaDoPlano,
  insistirAteAparecer,
  comEcoLocal,
  mostraEstadoVazio,
  planoDaConversa,
  podeNavegarParaNova,
} from "@/components/chat/regras";

export function ChatScreen({
  me,
  conversationId,
  providers,
  credentials,
  keySource,
  calendars,
  accountTarget,
  pedido,
}: {
  me: Me;
  conversationId: string | null;
  providers: ProviderInfo[];
  credentials: Credential[];
  /**
   * De onde vem a chave desta conta (§3451).
   *
   * Necessário porque quem usa a chave da INSTÂNCIA não tem credencial
   * própria: `credentials` vem vazio, e o seletor do composer fica em
   * `"::"`. Sem isto, o composer não sabe qual modelo vai rodar — e o
   * botão de anexo sumia justamente para quem usa o Age sem chave
   * própria, que é o caminho padrão.
   */
  keySource: KeySource | null;
  calendars: CalendarRef[];
  /** Camada 1 de §5.7.2: a preferência da conta. */
  accountTarget: Target;
  /** O que outra tela pediu para abrir (`lib/pedido.ts`). */
  pedido?: { roteiro: Roteiro };
}) {
  const router = useRouter();
  /*
   * O turno limpa o "entrou na sua agenda" da proposta, e a proposta conta
   * o erro dela no lugar do erro do turno. A referência quebra o círculo.
   */
  const esquecer = useRef<() => void>(() => {});
  const turno = useTurno({ conversationId, aoEnviar: () => esquecer.current() });
  const { idAtivo, streaming, turnError, setTurnError, send, retomar } = turno;
  const proposta = useProposta({ idAtivo, aoFalhar: setTurnError });
  useEffect(() => {
    esquecer.current = proposta.esquecerAplicado;
  }, [proposta.esquecerAplicado]);
  const { aplicado, planoNaTela } = proposta;
  const [roteiro, setRoteiro] = useState<{ texto: string } | null>(null);
  const usarRoteiro = (qual: Roteiro) => setRoteiro({ texto: ROTEIROS[qual] });
  usePedido(pedido, (p) => usarRoteiro(p.roteiro));
  const conversas = useConversas({ idAtivo, aoMudar: setTurnError });

  /*
   * A credencial que REALMENTE vale: `is_active`, como `key-source` e o
   * `usable` do composer ja exigem.
   *
   * `GET /llm/credentials` devolve as inativas tambem -- e uma
   * credencial desativada vinha na frente da chave da instancia,
   * fazendo a tela anunciar um modelo que nao vai rodar. Na conta real
   * era uma chave DeepSeek desligada com o nome aposentado
   * `deepseek-chat`, e foi o que escondeu o botao de anexo.
   */
  const timezone = me.timezone;
  const credencialAtiva = credentials.find((c) => c.is_active) ?? null;

  /*
   * Lembra qual conversa estava aberta, para o item "Conversa" da
   * navegação voltar para ela em vez da tela vazia (§8.1).
   *
   * Guarda só quando a conversa já tem id na URL: durante o primeiro
   * turno o id vive em `novaConversa`, e gravar ali faria a navegação
   * apontar para uma conversa que ainda pode falhar.
   */
  useEffect(() => {
    if (conversationId) guardarUltimaConversa(conversationId);
  }, [conversationId]);

  const messages = useQuery({
    queryKey: ["messages", idAtivo],
    queryFn: () =>
      api.get<MessagePage>(`/conversations/${idAtivo}/messages`, {
        limit: 100,
      }),
    enabled: idAtivo !== null,
    // A resposta pode ter chegado com a pessoa em outra tela. Com os 30 s de
    // cache das outras consultas, ela voltava e via só a própria pergunta.
    refetchOnMount: "always",
  });

  const semResposta = messages.data?.pending_turn_id ?? null;
  useEffect(() => {
    if (semResposta && idAtivo) retomar(semResposta, idAtivo);
  }, [semResposta, idAtivo, retomar]);

  const active = conversas.itens.find((c) => c.id === idAtivo);

  const providerEfetivo =
    active?.provider_key ??
    credencialAtiva?.provider_key ??
    (keySource?.source === "instance" ? keySource.provider_key : null) ??
    null;
  const modeloEfetivo =
    active?.model ??
    credencialAtiva?.default_model ??
    (keySource?.source === "instance" ? keySource.model : null) ??
    null;
  // A MESMA regra do composer: so arrasta para modelo que ve imagem.
  const modeloVeImagem = Boolean(
    modeloEfetivo &&
      providers
        .find((p) => p.key === providerEfetivo)
        ?.vision_models?.includes(modeloEfetivo),
  );

  /*
   * Os anexos vivem AQUI, nao no composer.
   *
   * A zona de arrastar e a coluna da conversa inteira, e as miniaturas ficam no
   * composer: com o hook dentro dele, soltar uma imagem no meio da
   * conversa cairia numa lista que ninguem mostra.
   */
  const estadoDeAnexos = useAnexos();
  const { arraste, avisoDeArraste } = useArrasteNaConversa(
    modeloVeImagem,
    estadoDeAnexos.adicionar,
  );

  /**
   * §5.10: reativo, nunca notificação.
   *
   * Chamado ao abrir o chat, com `acknowledge=true`. A mudança externa
   * é reconhecida **uma vez** — sem isso a mesma reunião voltaria em
   * toda abertura, e o produto deixaria de ser reativo para passar a
   * perseguir o usuário.
   */
  const changes = useQuery({
    queryKey: ["external-changes"],
    queryFn: () =>
      api.get<ExternalChanges>("/calendar/external-changes", {
        acknowledge: true,
      }),
    staleTime: Infinity,
    refetchOnWindowFocus: false,
  });

  const primaryCalendar =
    calendars.find((c) => c.is_primary)?.name ??
    calendars[0]?.name ??
    "Calendário do Age";

  // §5.7.2, camadas 1 e 2: a conversa sobrepõe a conta; `null` na
  // conversa significa herdar, e é por isso que a coluna é nullable.
  const [gaveta, setGaveta] = useState(false);
  const fecharGaveta = useCallback(() => setGaveta(false), []);

  const effectiveTarget: Target = active?.target_default ?? accountTarget;

  /*
   * Uma lista só, em dois lugares: coluna a partir de 1024px, gaveta
   * abaixo disso. Nunca as duas montadas juntas, porque os campos têm
   * id. Entre 768 e 1024px a coluna espremia o chat a 270px.
   */
  const listaDeConversas = (
    <ConversationSidebar
      conversations={conversas.itens}
      counts={Object.fromEntries(
        conversas.itens.map((c) => [
          c.id,
          { events: c.applied_events, tasks: c.applied_tasks },
        ]),
      )}
      activeId={idAtivo}
      timezone={timezone}
      loading={conversas.carregando}
      onNew={() => {
        fecharGaveta();
        router.push("/chat");
      }}
      onSearch={conversas.buscar}
      onRename={conversas.renomear}
      onPin={conversas.fixar}
      onArchive={conversas.arquivar}
      onDelete={conversas.apagar}
      onDeleteMany={conversas.apagarVarias}
      onFork={conversas.ramificar}
    />
  );

  return (
    <div className="flex h-dvh">
      <div className="hidden w-[17rem] shrink-0 lg:block">
        {gaveta ? null : listaDeConversas}
      </div>
      <Gaveta aberta={gaveta} onFechar={fecharGaveta} rotulo="Conversas">
        <div
          className="h-full"
          onClick={(e) => {
            // Escolher uma conversa leva até ela, inclusive a que já
            // está aberta, em que a rota não muda.
            if ((e.target as HTMLElement).closest("a[href^='/chat/']")) fecharGaveta();
          }}
        >
          {listaDeConversas}
        </div>
      </Gaveta>

      {/* `relative` ancora a sobreposicao de arraste no `inset-0`. */}
      <div
        className="relative flex min-w-0 flex-1 flex-col pb-[calc(3.25rem+env(safe-area-inset-bottom))] md:pb-0"
        {...arraste.props}
      >
        <h1 className="sr-only">{active?.title ?? "Nova conversa"}</h1>
        <BarraDaConversa
          titulo={active?.title ?? null}
          onConversas={() => setGaveta(true)}
          onNova={() => router.push("/chat")}
        />
        <SobreposicaoDeArraste
          visivel={arraste.sobre}
          cheio={estadoDeAnexos.anexos.length >= 4}
        />

        {avisoDeArraste ? (
          <Alerta tom="aviso" className="mx-4 mt-3 md:mx-9 lg:mx-11">
            {avisoDeArraste}
          </Alerta>
        ) : null}

        {/* §5.10: o reconhecimento aparece uma vez, no topo, e não como
            notificação. */}
        {changes.data && changes.data.changes.length > 0 ? (
          <Alerta
            tom={changes.data.conflict_count > 0 ? "aviso" : "info"}
            className="mx-4 mt-3 md:mx-9 lg:mx-11"
          >
            {changes.data.summary_text}
          </Alerta>
        ) : null}

        {/*
         * O estado vazio sai de cena assim que o turno comeca.
         *
         * A condicao so olhava a lista de mensagens, que so e
         * recarregada quando o turno termina — entao quem mandava a
         * primeira mensagem via os quatro exemplos continuarem ali
         * durante os segundos de espera, como se o envio nao tivesse
         * acontecido.
         */}
        {mostraEstadoVazio(
          idAtivo,
          messages.data?.items.length ?? 0,
          streaming,
          turno.streamingText !== "",
          proposta.temProposta,
        ) ? (
          <ChatEmptyState
            calendarName={primaryCalendar}
            onPick={(text) => void send(text)}
            onPlanejar={() => usarRoteiro("semana")}
            onGrade={() => usarRoteiro("grade")}
          >
            <ProximosDias timezone={timezone} />
          </ChatEmptyState>
        ) : messages.isError ? (
          <div className="flex-1 px-4 pt-5 md:px-9 lg:px-11">
            <LoadError
              message="Não consegui carregar esta conversa."
              onRetry={() => void messages.refetch()}
            />
          </div>
        ) : (
          <>
            <PropostasPendentes propostos={proposta.propostos} idAtivo={idAtivo} />
            <MessageList
              messages={comEcoLocal(messages.data?.items ?? [], turno.ecoLocal)}
              streaming={streaming}
              streamingText={turno.streamingText}
              traces={turno.traces}
              timezone={timezone}
            >
              {planoNaTela ? (
                <PlanReviewNaAgenda
                  key={planoNaTela.id}
                  plan={planoNaTela}
                  timezone={timezone}
                  applying={proposta.applying}
                  confirmado={
                    aplicado
                      ? {
                          ids: aplicado.itemIds,
                          aviso: (
                            <AvisoDeAplicado
                              count={aplicado.count}
                              desfazendo={proposta.desfazendo}
                              onDesfazer={proposta.desfazer}
                              onDispensar={proposta.esquecerAplicado}
                            />
                          ),
                        }
                      : null
                  }
                  onApply={proposta.applyPlan}
                  onReject={proposta.rejeitarPlano(planoNaTela)}
                  onReschedule={async (itemId, start, end) => {
                    await api.patch(`/plans/items/${itemId}`, { start, end });
                    // Recarrega o plano: os horários exibidos vêm do
                    // servidor, e manter o valor antigo na tela depois de
                    // salvar faria a pessoa duvidar se gravou.
                    await proposta.recarregar();
                  }}
                  onAskChange={(texto) => {
                    // Vira uma mensagem comum: o Age já sabe que a
                    // proposta está na tela, então "tira os de sábado"
                    // chega com o contexto inteiro do turno anterior.
                    void send(texto);
                  }}
                />
              ) : null}
            </MessageList>
          </>
        )}

        {turnError ? (
          <div className="px-4 pb-1 md:px-9 lg:px-11">
            <Alerta className="max-w-[66rem]" onFechar={() => setTurnError(null)}>
              {turnError}
            </Alerta>
          </div>
        ) : null}

        <Composer
          conversaId={idAtivo}
          roteiro={roteiro}
          estadoDeAnexos={estadoDeAnexos}
          providers={providers}
          credentials={credentials}
          providerKey={
            active?.provider_key ??
            credencialAtiva?.provider_key ??
            // A chave da instância é o último recurso, e para a maioria
            // das contas é o ÚNICO: sem credencial ATIVA, os dois acima
            // são `undefined`.
            (keySource?.source === "instance" ? keySource.provider_key : null) ??
            null
          }
          model={
            active?.model ??
            credencialAtiva?.default_model ??
            (keySource?.source === "instance" ? keySource.model : null) ??
            null
          }
          target={effectiveTarget}
          sending={streaming}
          onSend={send}
          onProviderChange={(providerKey, model) => {
            if (!idAtivo) return;
            void conversas.mudar(idAtivo, { provider_key: providerKey, model });
          }}
          onTargetChange={(target) => {
            if (!idAtivo) return;
            void conversas.mudar(idAtivo, { target_default: target });
          }}
        />
      </div>
    </div>
  );
}
