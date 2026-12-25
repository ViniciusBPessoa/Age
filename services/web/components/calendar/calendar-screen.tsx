/**
 * A agenda (§8.1), repaginada para marcar e organizar sem sair dela.
 *
 * O que a pessoa faz aqui, e de onde veio cada padrão:
 *
 * - **Clicar ou arrastar num horário vazio** abre a criação rápida ao
 *   lado, como no Google Agenda: título, cor, Enter.
 * - **Arrastar um bloco** muda o horário; **puxar a borda** muda a
 *   duração. Grava na hora (§8.0) e oferece "Desfazer" no rodapé, como
 *   o Gmail.
 * - **Arrastar uma tarefa** da barra lateral para a grade vira proposta
 *   de reserva no lugar onde caiu, e abre a revisão para aprovar.
 * - **Cor por categoria** e **cadeado de flexibilidade** num toque, no
 *   balão do evento.
 * - **Atalhos de teclado** (N, T, D/S/M/L, setas), como no Google Agenda
 *   e no Notion Calendar. `?` mostra a lista.
 * - No celular: abre no dia, o botão de criar flutua ao alcance do
 *   polegar (Samsung One UI), e os balões viram folha de baixo.
 * - Abaixo de 1280px, "Sem horário" e a legenda abrem numa gaveta, com
 *   um botão para reservar: arrastar não existe no toque nem no teclado.
 *
 * O que já existia e continua: propostas hachuradas na grade, painel
 * para aprovar, remarcar e descartar, e o cadeado de três estados (§5.6).
 */

"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useCallback, useMemo, useState } from "react";

import {
  CalendarTimeline,
  type Ancora,
  type TimelineView,
} from "@/components/calendar-timeline/calendar-timeline";
import { EventoDialog } from "@/components/calendar-timeline/evento-dialog";
import { Aviso, type AvisoAgenda } from "@/components/calendar/aviso";
import { AvisoDoGoogle } from "@/components/calendar/aviso-do-google";
import { Balao } from "@/components/calendar/balao";
import {
  FerramentasDaAgenda,
  type TarefaArrastada,
} from "@/components/calendar/ferramentas";
import { ReserveTimeDialog } from "@/components/tasks/reserve-time-dialog";
import { CriacaoRapida } from "@/components/calendar/criacao-rapida";
import { DetalhesDoEvento } from "@/components/calendar/detalhes-do-evento";
import {
  AtalhosDoTopo,
  Button,
  Gaveta,
  IconChevronLeft,
  IconChevronRight,
  IconPlus,
  LoadError,
  Segmented,
} from "@/components/ui";
import { api } from "@/lib/api-client";
import { useAtalhos } from "@/lib/atalhos";
import { usePedido } from "@/lib/pedido";
import { lerUltimaVista } from "@/lib/ultimo-lugar";
import type { AgeEvent, EventColor, Task } from "@/lib/types";

import { AjudaDeAtalhos } from "@/components/calendar/ajuda-de-atalhos";
import { DialogosDePropostas } from "@/components/calendar/dialogos-de-propostas";
import { mensagem } from "@/components/calendar/mensagem";
import { useAgenda } from "@/components/calendar/use-agenda";
import { useCarga } from "@/components/calendar/use-carga";
import { useEdicao } from "@/components/calendar/use-edicao";
import { usePropostasDaAgenda } from "@/components/calendar/use-propostas-da-agenda";

const VIEWS: {
  valor: TimelineView;
  rotulo: string;
  tecla: string;
  titulo: string;
}[] = [
  { valor: "day", rotulo: "dia", tecla: "D", titulo: "dia (D)" },
  { valor: "week", rotulo: "semana", tecla: "S", titulo: "semana (S)" },
  { valor: "month", rotulo: "mês", tecla: "M", titulo: "mês (M)" },
  { valor: "agenda", rotulo: "lista", tecla: "L", titulo: "lista (L)" },
];

type Criando = { inicio: Date; fim: Date; ancora: Ancora | null };
type CriandoCompleto = {
  inicio?: Date;
  fim?: Date;
  titulo?: string;
  cor?: EventColor | null;
  /** Ler o dia e a hora do título: só quando a grade não os deu. */
  lerDoTitulo?: boolean;
};

/** O que a busca pediu para abrir (`lib/pedido.ts`). */
export interface PedidoDaAgenda {
  novo?: boolean;
  /** Já escrito na busca: "dentista qui 15h". */
  frase?: string;
  /** `YYYY-MM-DD` */
  dia?: string;
  evento?: string;
}

export function CalendarScreen({
  timezone,
  pedido,
}: {
  timezone: string;
  pedido?: PedidoDaAgenda;
}) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const agenda = useAgenda();
  const { view, setView, cursor, setCursor, shift, periodLabel, events } = agenda;
  const { proposals, planosPendentes, byId } = agenda;
  const { recarregarEventos, recarregarPropostas } = agenda;
  const mes = useCarga(
    new Date(agenda.janela.start),
    new Date(agenda.janela.end),
    view === "month" && cursor !== null,
  );

  // ---------------------------------------------------------------
  // Estado da tela
  // ---------------------------------------------------------------
  const [selecionado, setSelecionado] = useState<{
    id: string;
    ancora: Ancora | null;
  } | null>(null);
  const evento = selecionado ? (byId.get(selecionado.id) ?? null) : null;
  const [editando, setEditando] = useState<AgeEvent | null>(null);
  const [criandoRapido, setCriandoRapido] = useState<Criando | null>(null);
  const [criandoCompleto, setCriandoCompleto] = useState<CriandoCompleto | null>(null);
  const [arrastando, setArrastando] = useState<TarefaArrastada | null>(null);
  const [aviso, setAviso] = useState<AvisoAgenda | null>(null);
  const [ajuda, setAjuda] = useState(false);
  // Abaixo de 1280px a coluna de ferramentas vira gaveta.
  const [ferramentas, setFerramentas] = useState(false);
  const [reservando, setReservando] = useState<Task | null>(null);

  const avisar = useCallback(
    (texto: string, extra?: Omit<AvisoAgenda, "id" | "texto">) =>
      setAviso({ id: Date.now(), texto, ...extra }),
    [],
  );
  const sumirAviso = useCallback(() => setAviso(null), []);

  const propostas = usePropostasDaAgenda(agenda, avisar);
  const { gerenciando, setGerenciando } = propostas;
  const edicao = useEdicao({
    agenda,
    timezone,
    avisar,
    aoSumir: () => setSelecionado(null),
  });

  // Tarefa solta na grade: proposta de reserva + revisão aberta.
  async function soltarTarefa(inicio: Date, fim: Date) {
    const tarefa = arrastando;
    setArrastando(null);
    if (!tarefa) return;
    try {
      await api.post<{ plan_id: string }>(`/tasks/${tarefa.id}/schedule`, {
        start: inicio.toISOString(),
        end: fim.toISOString(),
        title: tarefa.titulo,
      });
      await Promise.all([
        recarregarPropostas(),
        queryClient.invalidateQueries({ queryKey: ["tasks"] }),
      ]);
      setGerenciando(true);
    } catch (err) {
      avisar(mensagem(err, "Não consegui reservar esse horário."), { tom: "erro" });
    }
  }

  // ---------------------------------------------------------------
  // Navegação e atalhos
  // ---------------------------------------------------------------
  const novo = useCallback(
    (frase?: string) => {
      const agora = new Date();
      const inicio = new Date(cursor ?? agora);
      inicio.setHours(agora.getHours() + 1, 0, 0, 0);
      setCriandoCompleto({
        inicio,
        fim: new Date(inicio.getTime() + 3600_000),
        titulo: frase,
        lerDoTitulo: true,
      });
    },
    [cursor],
  );

  usePedido(pedido, ({ novo: criar, frase, dia, evento: id }) => {
    if (criar) novo(frase);
    if (dia) {
      setCursor(new Date(`${dia}T00:00:00`));
      // No mês o compromisso pode estar atrás de um "+3".
      if ((lerUltimaVista() ?? view) === "month") setView("day");
    }
    if (id) setSelecionado({ id, ancora: null });
  });

  const atalhos = useMemo(
    () => ({
      n: () => novo(),
      t: () => setCursor(new Date()),
      d: () => setView("day"),
      s: () => setView("week"),
      w: () => setView("week"),
      m: () => setView("month"),
      l: () => setView("agenda"),
      a: () => setView("agenda"),
      j: () => shift(1),
      k: () => shift(-1),
      ArrowRight: () => shift(1),
      ArrowLeft: () => shift(-1),
      "?": () => setAjuda(true),
    }),
    [novo, setView, shift],
  );
  const algoAberto =
    ferramentas ||
    reservando !== null ||
    evento !== null ||
    criandoRapido !== null ||
    criandoCompleto !== null ||
    editando !== null ||
    gerenciando ||
    ajuda;
  useAtalhos(atalhos, cursor !== null && !algoAberto);

  if (cursor === null) {
    return (
      <div className="flex h-dvh flex-col px-4 pb-[4.5rem] pt-24 md:px-9 md:pb-5 lg:px-11">
        <p role="status" className="sr-only">
          Carregando sua agenda…
        </p>
        <div className="flex-1 rounded-2xl bg-wall" />
      </div>
    );
  }

  const conteudoDasFerramentas = (
    <FerramentasDaAgenda
      cursor={cursor}
      timezone={timezone}
      onEscolherDia={(d) => {
        setCursor(d);
        setFerramentas(false);
        if (view === "month") setView("day");
      }}
      onArrastarTarefa={setArrastando}
      onReservar={(t) => {
        setFerramentas(false);
        setReservando(t);
      }}
      onAjuda={() => {
        setFerramentas(false);
        setAjuda(true);
      }}
    />
  );

  return (
    <div className="flex h-dvh flex-col pb-[calc(3.25rem+env(safe-area-inset-bottom))] md:pb-0">
      <header className="flex flex-wrap items-center gap-x-2 gap-y-2.5 px-4 pb-3 pt-4 md:px-9 md:pb-4 md:pt-7 lg:px-11">
        <h1 className="min-w-0 flex-1 truncate text-2xl first-letter:uppercase md:text-3xl">
          {periodLabel}
        </h1>
        {events.isLoading ? (
          <p role="status" className="text-sm text-muted">
            Carregando…
          </p>
        ) : null}
        <AtalhosDoTopo className="-mr-2" />

        <div className="flex w-full flex-wrap items-center gap-2 xl:w-auto">
          <div className="flex items-center">
            <Button size="sm" variant="secondary" onClick={() => setCursor(new Date())}>
              Hoje
            </Button>
            <Button
              size="icon"
              variant="quiet"
              onClick={() => shift(-1)}
              aria-label="Período anterior"
            >
              <IconChevronLeft />
            </Button>
            <Button
              size="icon"
              variant="quiet"
              onClick={() => shift(1)}
              aria-label="Próximo período"
              className="-ml-1.5"
            >
              <IconChevronRight />
            </Button>
          </div>
          <Segmented
            rotulo="Visão"
            itens={VIEWS}
            valor={view}
            onChange={setView}
            className="max-sm:ml-auto [&>button]:px-2 sm:[&>button]:px-3"
          />
          {proposals.length > 0 ? (
            <button
              type="button"
              onClick={() => setGerenciando(true)}
              className="age-luz h-9 whitespace-nowrap rounded-lg px-3.5 text-sm font-semibold transition-colors hover:bg-proposed/85"
            >
              {proposals.length} proposto{proposals.length === 1 ? "" : "s"}
              <span className="sr-only">. Gerenciar {proposals.length} propostas</span>
            </button>
          ) : null}
          <Button
            size="sm"
            variant="secondary"
            className="xl:hidden"
            onClick={() => setFerramentas(true)}
          >
            Sem horário
          </Button>
          <Button
            size="sm"
            variant="secondary"
            onClick={() => router.push("/chat?roteiro=semana")}
          >
            Planejar a semana
          </Button>
          <Button
            size="sm"
            variant="primary"
            className="ml-auto hidden sm:inline-flex"
            onClick={() => novo()}
            aria-keyshortcuts="N"
          >
            <IconPlus />
            Novo compromisso
          </Button>
        </div>
      </header>

      <AvisoDoGoogle lido={events.data?.external_ready ?? true} />
      {view === "month" && mes.falhou && !events.isError ? (
        <div className="px-4 pb-3 md:px-9 lg:px-11">
          <LoadError
            message="Não consegui ler as horas ocupadas de cada dia."
            onRetry={() => void mes.tentarDeNovo()}
          />
        </div>
      ) : null}

      <div className="flex min-h-0 flex-1">
        <div className="min-h-0 min-w-0 flex-1 px-2 pb-2 md:pb-5 md:pl-6 md:pr-9 lg:pl-7 lg:pr-11 xl:pr-0">
          {events.isError ? (
            <LoadError
              message="Não consegui carregar sua agenda."
              onRetry={() => void events.refetch()}
            />
          ) : (
            <CalendarTimeline
              events={events.data?.events ?? []}
              proposals={proposals}
              timezone={timezone}
              carregando={events.isLoading}
              recem={propostas.recem}
              carga={mes.carga}
              view={view}
              date={cursor}
              onView={setView}
              onNavigate={setCursor}
              onSelectEvent={(id, kind, ancora) => {
                if (kind === "proposal") {
                  setGerenciando(true);
                  return;
                }
                setCriandoRapido(null);
                setSelecionado({ id, ancora });
              }}
              onCriarNoGrid={(inicio, fim, ancora) => {
                setSelecionado(null);
                setCriandoRapido({ inicio, fim, ancora });
              }}
              onEventDrop={(id, kind, inicio, fim, acao) =>
                void edicao.aoSoltar(id, kind, inicio, fim, acao)
              }
              onSoltarDeFora={(inicio, fim) => void soltarTarefa(inicio, fim)}
              arrastandoDeFora={
                arrastando
                  ? { titulo: arrastando.titulo, minutos: arrastando.minutos }
                  : null
              }
            />
          )}
        </div>
        <aside
          aria-label="Ferramentas da agenda"
          className="hidden w-[17rem] shrink-0 overflow-y-auto pb-5 pl-7 pr-8 xl:block"
        >
          {ferramentas ? null : conteudoDasFerramentas}
        </aside>
        <Gaveta
          aberta={ferramentas}
          onFechar={() => setFerramentas(false)}
          rotulo="Ferramentas da agenda"
          lado="baixo"
        >
          <div className="mx-auto max-w-md px-5 pb-[max(1.5rem,env(safe-area-inset-bottom))] pt-5">
            {conteudoDasFerramentas}
          </div>
        </Gaveta>
      </div>

      {/* Botão flutuante no celular, ao alcance do polegar (One UI). */}
      <button
        type="button"
        onClick={() => novo()}
        aria-label="Novo compromisso"
        className="fixed bottom-[calc(4.25rem+env(safe-area-inset-bottom))] right-[max(1rem,env(safe-area-inset-right))] z-30 grid h-14 w-14 place-items-center rounded-xl bg-brand text-brand-ink shadow-raised transition-transform active:scale-95 sm:hidden"
      >
        <IconPlus className="h-6 w-6" />
      </button>

      <Balao
        aberto={criandoRapido !== null}
        ancora={criandoRapido?.ancora ?? null}
        onFechar={() => setCriandoRapido(null)}
        rotulo="Novo compromisso"
      >
        {criandoRapido ? (
          <CriacaoRapida
            inicio={criandoRapido.inicio}
            fim={criandoRapido.fim}
            timezone={timezone}
            onCriado={(ev) => {
              setCriandoRapido(null);
              avisar(`"${ev.title}" marcado.`, {
                desfazer: async () => {
                  await api.del(`/calendar/events/${ev.id}`);
                  await recarregarEventos();
                },
              });
            }}
            onMaisOpcoes={(titulo, cor) => {
              setCriandoCompleto({
                inicio: criandoRapido.inicio,
                fim: criandoRapido.fim,
                titulo,
                cor,
              });
              setCriandoRapido(null);
            }}
          />
        ) : null}
      </Balao>

      <Balao
        aberto={evento !== null}
        ancora={selecionado?.ancora ?? null}
        onFechar={() => setSelecionado(null)}
        rotulo={evento?.title ?? "Compromisso"}
      >
        {evento ? (
          <DetalhesDoEvento
            key={evento.id}
            evento={evento}
            timezone={timezone}
            ocupado={edicao.ocupado}
            onEditar={() => {
              setEditando(evento);
              setSelecionado(null);
            }}
            onDuplicar={() => void edicao.duplicar(evento)}
            onApagar={(alcance) => void edicao.apagar(evento, alcance)}
            onCor={(cor) => void edicao.mudarCor(evento, cor)}
            onFlex={(f) => void edicao.mudarFlex(evento, f)}
          />
        ) : null}
      </Balao>

      {editando ? (
        <EventoDialog
          evento={editando}
          timezone={timezone}
          onClose={() => setEditando(null)}
        />
      ) : null}

      {criandoCompleto ? (
        <EventoDialog
          timezone={timezone}
          inicioSugerido={criandoCompleto.inicio}
          fimSugerido={criandoCompleto.fim}
          tituloSugerido={criandoCompleto.titulo}
          corSugerida={criandoCompleto.cor}
          lerDoTitulo={criandoCompleto.lerDoTitulo}
          onClose={() => setCriandoCompleto(null)}
        />
      ) : null}

      <DialogosDePropostas
        propostas={propostas}
        proposals={proposals}
        planosPendentes={planosPendentes}
        timezone={timezone}
      />

      {reservando ? (
        <ReserveTimeDialog
          task={reservando}
          timezone={timezone}
          onClose={() => setReservando(null)}
          onDone={() => {
            setReservando(null);
            void recarregarPropostas();
            void queryClient.invalidateQueries({ queryKey: ["tasks"] });
            setGerenciando(true);
          }}
        />
      ) : null}

      <AjudaDeAtalhos aberta={ajuda} onFechar={() => setAjuda(false)} />

      <Aviso aviso={aviso} onSumir={sumirAviso} />
    </div>
  );
}
