/**
 * Revisão de plano — a aprovação granular de §8.1 e §5.8.
 *
 * "Aprovação é **granular**: aceitar 4 de 6 itens é válido. Os não
 * aceitos podem alimentar um recálculo."
 *
 * Por isso o botão principal diz "Aplicar N selecionados", e não
 * "Aplicar". A diferença não é cosmética: um botão que diz "aplicar"
 * sobre uma lista parcialmente marcada é ambíguo justamente no momento
 * em que a pessoa está decidindo o que entra na agenda dela.
 *
 * O item com conflito bloqueante exige confirmação separada (§5.6). O
 * backend recusa sem `confirm_blocking`, e a tela precisa dizer o que
 * está em jogo antes de oferecer a caixa — "confirmar" sem saber o que
 * é bloqueado é consentimento vazio.
 *
 * A proposta mostra ONDE cada sessão cai, com os vizinhos do dia, e não
 * só uma lista de caixas: parede com janelas acesas quando há largura,
 * lista de dias quando não há. Aprovar apaga a luz no mesmo lugar
 * (`confirmado`), que é a resposta visual ao clique.
 */

"use client";

import { useQuery } from "@tanstack/react-query";
import { useMemo, useState, type ComponentProps, type ReactNode } from "react";

import { Parede, type Sessao } from "@/components/parede/parede";
import {
  Alerta,
  Badge,
  Button,
  Checkbox,
  Estado,
  IconAlert,
  IconLink,
  IconTasks,
  Input,
  Textarea,
  cx,
} from "@/components/ui";
import { api } from "@/lib/api-client";
import { duration, range, timeOf } from "@/lib/format";
import { diaDe, diaMais } from "@/lib/parede";
import type { AgeEvent, Flexibility, Plan, PlanItem, PlanOp } from "@/lib/types";

import "./plan-review.css";

/**
 * O rótulo de cada operação, em português.
 *
 * As chaves são MAIÚSCULAS porque é assim que a API manda. A versão
 * anterior usava minúsculas e o mapa nunca acertava — a tela mostrava
 * `CREATE` e `MOVE` crus, e pior, as comparações de `op` espalhadas
 * por este arquivo também falhavam.
 */
const OP_LABEL: Record<PlanOp, string> = {
  CREATE: "Criar",
  MOVE: "Mover",
  RESIZE: "Ajustar",
  DELETE: "Remover",
  COMPLETE: "Concluir",
  REORDER: "Reordenar",
  UPDATE: "Atualizar",
  LINK: "Ligar ao horário",
};

interface Payload {
  _kind?: string;
  title?: string;
  start?: string;
  end?: string;
  due_at?: string | null;
  due_date?: string | null;
  estimated_min?: number | null;
  flexibility?: string;
}

/** O que mudou de estado ao aprovar, e o que dizer embaixo. */
export interface Confirmado {
  /** Os itens que entraram na agenda. */
  ids: string[];
  /** "N itens entraram na sua agenda", com o desfazer. */
  aviso: ReactNode;
}

function payload(value: Record<string, unknown> | null): Payload | null {
  return (value as Payload | null) ?? null;
}

/**
 * O rótulo do botão de aplicar.
 *
 * §8.1 escreve "Aplicar 5 selecionados", e a palavra "selecionados"
 * carrega sentido: ela diz que o que vai entrar é o que está marcado, e
 * não o plano inteiro. Quando está tudo marcado a palavra vira ruído —
 * não há seleção a destacar — então o texto muda para falar do plano.
 */
function applyLabel(count: number, total: number): string {
  if (count === total) {
    return total === 1 ? "Aplicar o item" : `Aplicar os ${total} itens`;
  }
  return count === 1 ? "Aplicar 1 selecionado" : `Aplicar ${count} selecionados`;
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

/**
 * `<PlanReview>` com a agenda dos dias da proposta em volta.
 *
 * Separado do outro porque aquele é só tela, sem rede. Se a leitura
 * falhar, a proposta continua inteira, só que sem a parede: mostrar
 * janela onde não sabemos se há compromisso seria mentir.
 */
export function PlanReviewNaAgenda(
  props: Omit<ComponentProps<typeof PlanReview>, "agenda" | "lendoAgenda">,
) {
  const dias = useMemo(
    () => diasDoPlano(props.plan.items, props.timezone),
    [props.plan.items, props.timezone],
  );
  // Um dia de folga de cada lado cobre qualquer fuso; a parede recorta.
  const start = dias.length ? `${diaMais(dias[0], -1)}T00:00:00Z` : null;
  const end = dias.length ? `${diaMais(dias[dias.length - 1], 2)}T00:00:00Z` : null;
  const agenda = useQuery({
    queryKey: ["events", start, end],
    queryFn: () => api.get<{ events: AgeEvent[] }>("/calendar/events", { start, end }),
    enabled: start !== null,
    staleTime: 30_000,
  });
  return (
    <PlanReview
      {...props}
      agenda={agenda.isError ? undefined : (agenda.data?.events ?? [])}
      lendoAgenda={agenda.isLoading}
    />
  );
}

export function PlanReview({
  plan,
  timezone,
  agenda,
  lendoAgenda,
  confirmado,
  applying,
  onApply,
  onReject,
  onReschedule,
  onAskChange,
}: {
  plan: Plan;
  timezone: string;
  /** Os compromissos dos dias da proposta. Ausente = sem parede. */
  agenda?: AgeEvent[];
  lendoAgenda?: boolean;
  /** Acabou de ser aprovada: os itens aparecem no estado confirmado. */
  confirmado?: Confirmado | null;
  applying?: boolean;
  onApply: (itemIds: string[], confirmBlocking: boolean) => void;
  onReject: () => void;
  /** Remarca um item antes de aprovar. Ausente = o ajuste some. */
  onReschedule?: (itemId: string, start: string, end: string) => Promise<void>;
  /** Manda o pedido de mudança de volta ao Age, em palavras. */
  onAskChange?: (texto: string) => void;
}) {
  // Tudo marcado por padrão: o plano é uma proposta coerente, e obrigar
  // a marcar seis caixas para aceitar o que foi pedido é atrito contra
  // o caso comum. Desmarcar é a exceção, e exceção é que deve custar o
  // clique.
  const [selected, setSelected] = useState<Set<string>>(
    () => new Set(plan.items.filter((i) => i.status === "pending").map((i) => i.id)),
  );
  const [confirmBlocking, setConfirmBlocking] = useState(false);
  /*
   * O campo de "pede do seu jeito".
   *
   * Ajustar horário resolve o que é mecânico; isto resolve o resto:
   * "tira os de sábado", "prefiro de manhã", "corta pela metade". Sem
   * ele, a única saída para um pedido assim é rejeitar tudo e
   * redigitar a conversa inteira desde o começo.
   */
  const [pedindoAjuste, setPedindoAjuste] = useState(false);
  const [textoAjuste, setTextoAjuste] = useState("");

  // Depois de aprovar, a lista continua a mesma: o que muda é o estado.
  const pending = plan.items.filter(
    (item) => item.status === "pending" || confirmado?.ids.includes(item.id),
  );

  /**
   * O par ligado se aprova junto (§5.7.1).
   *
   * "Reservar tempo para uma tarefa cria DOIS itens ligados; aprovado,
   * aplicado e revertido como unidade." Deixar marcar só o evento
   * produziria um bloco de tempo sem tarefa nenhuma — o oposto do que a
   * pessoa pediu.
   */
  function toggle(item: PlanItem) {
    setSelected((previous) => {
      const next = new Set(previous);
      const group = [item.id, ...item.links];
      const turningOn = !next.has(item.id);
      for (const id of group) {
        if (turningOn) next.add(id);
        else next.delete(id);
      }
      return next;
    });
  }

  const blockingSelected = useMemo(
    () => pending.filter((item) => item.is_blocking && selected.has(item.id)),
    [pending, selected],
  );

  const needsConfirm = blockingSelected.length > 0;
  /*
   * `!applying` faz parte da condição, e faltava.
   *
   * O botão de aprovar continuava clicável durante a aplicação, então
   * dois cliques mandavam dois `apply` do mesmo plano e podiam criar o
   * evento duas vezes na agenda. O de rejeitar, ao lado, já conferia
   * `applying` — a assimetria passou despercebida porque a tela
   * "parece" ocupada.
   *
   * Um clique a mais aqui escreve no calendário da pessoa, que é o que
   * o produto promete não fazer sem aprovação (§5.2).
   */
  const canApply =
    selected.size > 0 &&
    (!needsConfirm || confirmBlocking) &&
    !plan.is_expired &&
    !applying;
  const allSelected = selected.size === pending.length;

  const dias = useMemo(() => diasDoPlano(pending, timezone), [pending, timezone]);
  const { sessoes, vizinhos } = useMemo(() => {
    const out: Sessao[] = [];
    const mexidos = new Set<string>();
    for (const item of pending) {
      if (item.target !== "event") continue;
      const antes = payload(item.before);
      const depois = payload(item.after);
      const op = item.op.toUpperCase() as PlanOp;
      const entrou = confirmado?.ids.includes(item.id);
      // O horário de onde o compromisso sai: some da parede como vizinho
      // e reaparece riscado, senão ele estaria nos dois lugares.
      if (
        antes?.start &&
        antes.end &&
        (op === "MOVE" || op === "DELETE" || op === "RESIZE")
      ) {
        mexidos.add(chaveDe(antes.title, antes.start));
        if (!confirmado) {
          out.push({
            id: `${item.id}:antes`,
            title: antes.title ?? "(sem título)",
            start: antes.start,
            end: antes.end,
            estado: "saindo",
          });
        }
      }
      if (op !== "DELETE" && depois?.start && depois.end) {
        mexidos.add(chaveDe(depois.title, depois.start));
        out.push({
          id: item.id,
          title: depois.title ?? "(sem título)",
          start: depois.start,
          end: depois.end,
          estado: confirmado
            ? entrou
              ? "confirmado"
              : "sumiu"
            : selected.has(item.id)
              ? "proposto"
              : "fora",
          flexibility: depois.flexibility as Flexibility | undefined,
        });
      }
    }
    return {
      sessoes: out,
      // Aprovado, o evento novo chega também pela agenda. A sessão já o
      // desenha, com a passagem de cor; os dois juntos dividiriam a coluna.
      vizinhos: (agenda ?? []).filter(
        (ev) => !mexidos.has(chaveDe(ev.title, ev.start)),
      ),
    };
  }, [pending, agenda, selected, confirmado]);

  const comParede = agenda !== undefined && dias.length > 0;
  const semDia = pending.filter((item) => diaDoItem(item, timezone) === null);
  const itemProps = (item: PlanItem) => ({
    item,
    timezone,
    checked: confirmado ? confirmado.ids.includes(item.id) : selected.has(item.id),
    confirmado: confirmado != null,
    linked: item.links.length > 0,
    onToggle: () => toggle(item),
    onReschedule: confirmado ? undefined : onReschedule,
  });

  if (plan.is_expired) {
    return (
      <Alerta tom="info">
        Esta proposta expirou. A agenda pode ter mudado desde que ela foi feita, então
        aplicá-la agora poderia criar conflito — peça de novo e eu recalculo.
      </Alerta>
    );
  }

  return (
    <section className="plano" aria-label={plan.summary}>
      <header className="mb-4">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <h3 className="text-xl">{plan.summary}</h3>
          {confirmado ? null : <Badge tone="proposed">proposta</Badge>}
        </div>
        {plan.origin_note ? (
          <p className="mt-1 text-sm leading-relaxed text-muted">{plan.origin_note}</p>
        ) : null}
        {confirmado ? null : (
          <p className="mt-1 flex flex-wrap items-center gap-x-4 text-sm text-muted">
            <span>
              {pending.length === 1 ? "1 item" : `${pending.length} itens`},{" "}
              {selected.size} {selected.size === 1 ? "marcado" : "marcados"}
            </span>
            <button
              type="button"
              onClick={() =>
                setSelected(
                  allSelected ? new Set() : new Set(pending.map((item) => item.id)),
                )
              }
              className="elo -my-2 py-2"
            >
              {allSelected ? "Desmarcar tudo" : "Marcar tudo"}
            </button>
            <button
              type="button"
              onClick={onReject}
              disabled={applying}
              className="elo -my-2 py-2 disabled:opacity-50"
            >
              Rejeitar tudo
            </button>
          </p>
        )}
      </header>

      <div className="plano-corpo" data-sem-parede={comParede ? undefined : true}>
        {comParede ? (
          <div className="plano-parede">
            <div style={{ minWidth: `${3 + dias.length * 5.5}rem` }}>
              <Parede
                dias={dias}
                eventos={vizinhos}
                sessoes={sessoes}
                timezone={timezone}
                carregando={lendoAgenda}
                onAlternar={(id) => {
                  const item = pending.find((i) => i.id === id);
                  if (item) toggle(item);
                }}
              />
            </div>
          </div>
        ) : null}

        <div>
          {dias.map((dia) => {
            const linhas = linhasDoDia(
              dia,
              pending,
              comParede ? vizinhos : [],
              timezone,
            );
            if (!linhas.some((l) => l.item)) return null;
            return (
              <div key={dia} className="plano-dia">
                <h4
                  className={cx(
                    "mb-1.5 font-voz text-lg",
                    comParede && "plano-dia-nome",
                  )}
                >
                  {nomeDoDia(dia)}
                </h4>
                <ul>
                  {linhas.map((linha) =>
                    linha.item ? (
                      <ItemDoPlano
                        key={linha.item.id}
                        {...itemProps(linha.item)}
                        comDia={comParede}
                      />
                    ) : (
                      <li
                        key={linha.ev!.id}
                        className="plano-vizinho flex items-center gap-3 py-1.5 text-sm text-muted"
                      >
                        <Estado tipo={linha.ev!.flexibility} className="w-[1.125rem]" />
                        <span className="tnum w-11 shrink-0">
                          {timeOf(linha.ev!.start, timezone)}
                        </span>
                        <span className="min-w-0 truncate">{linha.ev!.title}</span>
                      </li>
                    ),
                  )}
                </ul>
              </div>
            );
          })}
          {semDia.length > 0 ? (
            <ul className="plano-dia">
              {semDia.map((item) => (
                <ItemDoPlano key={item.id} {...itemProps(item)} />
              ))}
            </ul>
          ) : null}
        </div>
      </div>

      {confirmado ? (
        <div className="sticky bottom-0 z-10 mt-4 shadow-[0_1.5rem_0_rgb(var(--canvas))] bg-canvas py-3">
          {confirmado.aviso}
        </div>
      ) : (
        <>
          {needsConfirm ? (
            <label className="mt-4 flex cursor-pointer items-start gap-3 rounded-xl bg-warn/15 px-3.5 py-3 text-sm leading-relaxed">
              <Checkbox
                className="mt-0.5"
                checked={confirmBlocking}
                onChange={(e) => setConfirmBlocking(e.target.checked)}
              />
              <span>
                <strong className="font-semibold text-warn">
                  {blockingSelected.length === 1
                    ? "Um item escolhido tem conflito sério."
                    : `${blockingSelected.length} itens escolhidos têm conflito sério.`}
                </strong>{" "}
                {blockingSelected
                  .map((item) => item.conflicts[0]?.message)
                  .filter(Boolean)
                  .join(" ")}{" "}
                Entendi e quero aplicar assim mesmo.
              </span>
            </label>
          ) : null}

          {pedindoAjuste && onAskChange ? (
            <div className="mt-4 max-w-[34rem]">
              <label
                htmlFor={`ajuste-${plan.id}`}
                className="mb-1.5 block text-sm font-semibold"
              >
                O que você quer diferente? Eu refaço a proposta.
              </label>
              <Textarea
                id={`ajuste-${plan.id}`}
                value={textoAjuste}
                onChange={(e) => setTextoAjuste(e.target.value)}
                onKeyDown={(e) => {
                  // Enter envia, Shift+Enter quebra linha: é a convenção do
                  // formato, e quem escreve uma frase curta não quer
                  // procurar o botão.
                  if (e.key === "Enter" && !e.shiftKey && textoAjuste.trim()) {
                    e.preventDefault();
                    onAskChange(textoAjuste.trim());
                    setTextoAjuste("");
                    setPedindoAjuste(false);
                  }
                }}
                rows={2}
                autoFocus
                placeholder="ex.: tira os de sábado e deixa 1h em vez de 2h"
              />
              <div className="mt-2 flex gap-2">
                <Button
                  size="sm"
                  variant="primary"
                  disabled={!textoAjuste.trim()}
                  onClick={() => {
                    onAskChange(textoAjuste.trim());
                    setTextoAjuste("");
                    setPedindoAjuste(false);
                  }}
                >
                  Pedir
                </Button>
                <Button
                  size="sm"
                  variant="quiet"
                  onClick={() => setPedindoAjuste(false)}
                >
                  Cancelar
                </Button>
              </div>
            </div>
          ) : null}

          {/* Grudado no fim da área que rola: numa proposta longa, no
              celular, aprovar não pode exigir descer até o fim. */}
          <div className="sticky bottom-0 z-10 mt-4 shadow-[0_1.5rem_0_rgb(var(--canvas))] flex flex-wrap items-center gap-x-1 gap-y-1 bg-canvas py-3">
            <Button
              variant="aprovar"
              className="mr-1 min-w-[11rem] max-sm:h-12 max-sm:flex-1"
              loading={applying}
              disabled={!canApply}
              onClick={() => onApply([...selected], confirmBlocking)}
            >
              {applyLabel(selected.size, pending.length)}
            </Button>
            {onAskChange ? (
              <Button
                variant="quiet"
                className="px-3"
                onClick={() => setPedindoAjuste((v) => !v)}
                disabled={applying}
              >
                Pedir mudança
              </Button>
            ) : null}
            {selected.size < pending.length && selected.size > 0 ? (
              <span className="text-sm text-muted">
                {pending.length - selected.size} fora, dá para pedir um recálculo
                depois.
              </span>
            ) : null}
          </div>
        </>
      )}
    </section>
  );
}

function chaveDe(titulo: string | undefined, inicio: string): string {
  return `${titulo ?? ""}@${new Date(inicio).getTime()}`;
}

function diaDoItem(item: PlanItem, timezone: string): string | null {
  if (item.target !== "event") return null;
  const inicio = payload(item.after)?.start ?? payload(item.before)?.start;
  return inicio ? diaDe(inicio, timezone) : null;
}

const NOMES = ["domingo", "segunda", "terça", "quarta", "quinta", "sexta", "sábado"];

/** `segunda, 21/12` */
function nomeDoDia(dia: string): string {
  const [, mes, d] = dia.split("-");
  return `${NOMES[new Date(`${dia}T12:00:00`).getDay()]}, ${d}/${mes}`;
}

/** As sessões do dia e os compromissos em volta, na ordem do relógio. */
function linhasDoDia(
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

function ItemDoPlano({
  item,
  timezone,
  checked,
  confirmado,
  comDia,
  linked,
  onToggle,
  onReschedule,
}: {
  item: PlanItem;
  timezone: string;
  checked: boolean;
  confirmado: boolean;
  /** Há parede ao lado: em tela larga o dia vai escrito em cada item. */
  comDia?: boolean;
  linked: boolean;
  onToggle: () => void;
  onReschedule?: (itemId: string, start: string, end: string) => Promise<void>;
}) {
  const before = payload(item.before);
  const after = payload(item.after);
  const isTask = item.target === "task";
  const subject = after ?? before;
  const blocking = item.conflicts.some((c) => c.severity === "blocking");
  // Normaliza uma vez. Comparar `item.op` direto em sete lugares foi
  // como a divergência de caixa passou despercebida por tanto tempo.
  const op = item.op.toUpperCase() as PlanOp;
  const horas = (p: Payload) =>
    `${timeOf(p.start!, timezone)}–${timeOf(p.end ?? p.start!, timezone)}`;

  return (
    <li className="py-1.5">
      <label
        className={cx(
          "flex items-start gap-3",
          confirmado ? "cursor-default" : "cursor-pointer",
        )}
      >
        <Checkbox
          luz={!confirmado}
          checked={checked}
          disabled={confirmado}
          onChange={onToggle}
          className="mt-0.5"
          aria-describedby={`reason-${item.id}`}
        />

        <span className={cx("min-w-0 flex-1 text-sm", !checked && "text-muted")}>
          <span className="flex flex-wrap items-baseline gap-x-2">
            {/* "Criar" é o caso comum, e repetido em cada linha vira
                ruído. O leitor de tela continua recebendo. */}
            <span
              className={cx(
                op === "CREATE" ? "sr-only" : "font-semibold",
                op === "DELETE" ? "text-danger" : "text-warn",
              )}
            >
              {OP_LABEL[op] ?? item.op}
            </span>
            <span className="text-base font-semibold leading-snug [overflow-wrap:anywhere]">
              {subject?.title ?? "(sem título)"}
            </span>
            {/* Agenda ou lista: §5.7 insiste que são coisas diferentes. */}
            {isTask ? (
              <span className="inline-flex items-center gap-1 text-muted">
                <IconTasks className="h-3.5 w-3.5 self-center" />
                lista
              </span>
            ) : null}
            {item.target === "record" ? (
              <span className="text-muted">registro</span>
            ) : null}
            {linked ? (
              // §5.7.1: o par se aprova junto, e dizer isso evita a
              // surpresa de marcar um e ver o outro mudar.
              <span className="inline-flex items-center gap-1 text-muted">
                <IconLink className="h-3.5 w-3.5 self-center" />
                par ligado
              </span>
            ) : null}
          </span>

          {/* O quando. Tarefa mostra prazo; evento mostra o intervalo:
              prazo não ocupa a agenda (§5.7). */}
          <span className={cx("tnum mt-0.5 block", checked && "text-ink")}>
            {op === "MOVE" && before?.start && after?.start ? (
              <>
                <span className="text-muted line-through">
                  {range(before.start, before.end ?? before.start, timezone)}
                </span>
                {" → "}
                {range(after.start, after.end ?? after.start, timezone)}
              </>
            ) : subject?.start && subject.end ? (
              comDia ? (
                <>
                  <span className="plano-larga">
                    {range(subject.start, subject.end, timezone)}
                  </span>
                  <span className="plano-estreita">{horas(subject)}</span>
                </>
              ) : (
                range(subject.start, subject.end, timezone)
              )
            ) : subject?.due_at ? (
              <>prazo {range(subject.due_at, subject.due_at, timezone)}</>
            ) : subject?.due_date ? (
              <>prazo {subject.due_date.split("-").reverse().join("/")}</>
            ) : isTask ? (
              "sem prazo"
            ) : null}
            {subject?.estimated_min ? (
              <span className="text-muted">, {duration(subject.estimated_min)}</span>
            ) : null}
          </span>

          {/* O motivo. §5.7 exige que todo item carregue um. */}
          <span
            id={`reason-${item.id}`}
            className="mt-0.5 block leading-snug text-muted"
          >
            {item.reason}
          </span>

          {item.conflicts.map((conflict, index) => (
            <span
              key={index}
              className={cx(
                "mt-1 flex items-start gap-1.5 leading-snug",
                conflict.severity === "blocking" ? "text-danger" : "text-warn",
              )}
            >
              <IconAlert className="mt-0.5 h-3.5 w-3.5" />
              <span>{conflict.message}</span>
            </span>
          ))}

          {/* §8.1: mover algo que a pessoa marcou como quase-fixo merece
              ser dito. */}
          {op === "MOVE" && before?.flexibility === "semi_flexible" && !blocking ? (
            <span className="mt-1 flex items-center gap-1.5 text-warn">
              <IconAlert className="h-3.5 w-3.5" />
              evento semi-flexível
            </span>
          ) : null}
        </span>
      </label>

      {/*
       * Ajustar sem sair da tela: "esse bloco serve, mas não às 8h15".
       *
       * Fora do `<label>` de propósito: dentro dele, qualquer clique
       * alterna a caixa de marcação, e abrir o ajuste desmarcaria o
       * item que a pessoa está querendo manter.
       */}
      {onReschedule && !isTask && subject?.start && subject.end ? (
        <AjusteDeHorario
          item={item}
          inicio={subject.start}
          fim={subject.end}
          onSalvar={onReschedule}
        />
      ) : null}
    </li>
  );
}

function AjusteDeHorario({
  item,
  inicio,
  fim,
  onSalvar,
}: {
  item: PlanItem;
  inicio: string;
  fim: string;
  onSalvar: (itemId: string, start: string, end: string) => Promise<void>;
}) {
  const [aberto, setAberto] = useState(false);
  const [salvando, setSalvando] = useState(false);
  const [erro, setErro] = useState<string | null>(null);
  // `datetime-local` não aceita offset de fuso, então o valor é a hora
  // local já formatada, sem o `-03:00` do fim da string.
  const [quando, setQuando] = useState(() => inicio.slice(0, 16));
  const [minutos, setMinutos] = useState(() =>
    Math.max(
      5,
      Math.round((new Date(fim).getTime() - new Date(inicio).getTime()) / 60000),
    ),
  );

  async function salvar() {
    setSalvando(true);
    setErro(null);
    try {
      const comeco = new Date(quando);
      if (Number.isNaN(comeco.getTime())) {
        setErro("Data inválida.");
        return;
      }
      await onSalvar(
        item.id,
        comeco.toISOString(),
        new Date(comeco.getTime() + minutos * 60000).toISOString(),
      );
      setAberto(false);
    } catch {
      setErro("Não consegui salvar. Tente de novo.");
    } finally {
      setSalvando(false);
    }
  }

  if (!aberto) {
    return (
      <button
        type="button"
        onClick={() => setAberto(true)}
        className="elo ml-[1.875rem] inline-flex min-h-[2rem] items-center text-sm"
      >
        Ajustar horário
      </button>
    );
  }

  return (
    <div className="ml-[1.875rem] mt-2">
      <div className="flex flex-wrap items-end gap-2">
        <span className="flex flex-col gap-1">
          <label htmlFor={`quando-${item.id}`} className="text-sm text-muted">
            Começa
          </label>
          <Input
            id={`quando-${item.id}`}
            type="datetime-local"
            value={quando}
            onChange={(e) => setQuando(e.target.value)}
            className="w-[13.5rem] px-2.5"
          />
        </span>
        <span className="flex flex-col gap-1">
          <label htmlFor={`dura-${item.id}`} className="text-sm text-muted">
            Minutos
          </label>
          <Input
            id={`dura-${item.id}`}
            type="number"
            min={5}
            step={5}
            value={minutos}
            onChange={(e) => setMinutos(Number(e.target.value))}
            className="w-24 px-2.5"
          />
        </span>
        <span className="flex gap-1">
          <Button variant="secondary" onClick={() => void salvar()} disabled={salvando}>
            {salvando ? "Salvando…" : "Salvar"}
          </Button>
          <Button variant="quiet" onClick={() => setAberto(false)} disabled={salvando}>
            Cancelar
          </Button>
        </span>
      </div>
      {erro ? (
        <p role="alert" className="mt-2 text-sm text-danger">
          {erro}
        </p>
      ) : null}
    </div>
  );
}
