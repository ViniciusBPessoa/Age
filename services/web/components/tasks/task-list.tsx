/**
 * Lista de tarefas (§8.1).
 *
 * "Cada tarefa mostra se **tem tempo reservado** (§5.7.1) — é a
 * informação que diferencia o Age de um to-do comum":
 *
 *   ☐  Relatório do TCC              vence 20/10
 *      🕐 3h reservadas · qui 14:00–17:00
 *   ☐  Revisar capítulo 2            vence 10/10  ⚠
 *      sem tempo reservado            [reservar tempo]
 *
 * O aviso em tarefa com prazo próximo e sem tempo reservado "é o sinal
 * que o produto existe para dar". Sem ele a lista é uma lista, e o
 * cruzamento das duas portas (§3.2 e §3.3) não aparece em lugar nenhum
 * da tela.
 *
 * Esse sinal era um `⚠` solto no meio do título. Agora o cartão inteiro
 * ganha borda âmbar e o botão **reservar tempo** fica visível na linha
 * de baixo: o aviso que o produto existe para dar não pode depender de
 * notar um glifo de 13px.
 */

"use client";

import { useRef } from "react";

import { Badge, Checkbox, Estado, IconEdit, IconTrash, cx } from "@/components/ui";
import { daysUntil, dueLabel, duration, range } from "@/lib/format";
import type { Priority, Task } from "@/lib/types";

const PRIORITY_TONE: Record<Priority, "neutral" | "brand" | "warn" | "danger"> = {
  low: "neutral",
  normal: "neutral",
  high: "warn",
  urgent: "danger",
};

const PRIORITY_LABEL: Record<Priority, string> = {
  low: "baixa",
  normal: "normal",
  high: "alta",
  urgent: "urgente",
};

export function TaskRow({
  task,
  timezone,
  busy,
  omitir,
  proposto,
  onToggle,
  onSchedule,
  onDelete,
  onEdit,
}: {
  task: Task;
  timezone: string;
  busy?: boolean;
  /**
   * O que o CABEÇALHO do grupo já diz, e o item não precisa repetir.
   *
   * Agrupado por horário, cada item repetia "1h reservada · terça
   * 20/10 · 04:05–05:05" embaixo de um cabeçalho que dizia a mesma
   * coisa; agrupado por tema, cada item repetia a etiqueta do tema.
   * Isso só apareceu vendo a tela — nenhum teste olha redundância.
   */
  omitir?: { tema?: string; bloco?: string };
  /** Horário que o Age propôs para ela e que ainda espera aprovação. */
  proposto?: { start: string; end: string };
  onToggle: (task: Task) => void;
  onSchedule: (task: Task) => void;
  onDelete: (task: Task) => void;
  /** Abre o diálogo de edição. Opcional: nem toda lista oferece. */
  onEdit?: (task: Task) => void;
}) {
  const done = task.status === "done";
  /* Agrupado por horário, o bloco do cabeçalho sai do item; os OUTROS
     ficam, porque "esta tarefa também tem hora na quarta" é informação
     que o cabeçalho daquele grupo não dá. */
  const blocos = task.reserved.filter((b) => b.event_ref_id !== omitir?.bloco);
  const hasReserved = blocos.length > 0;

  /**
   * O aviso de §8.1: prazo próximo (ou passado) e nenhum tempo
   * reservado.
   *
   * `is_overdue` vem do backend porque depende do fuso e do "prazo só
   * com data vale até o fim do dia" — regra de domínio, não de
   * apresentação (§9.5).
   */
  const needsTime =
    !done && !hasReserved && (task.is_overdue || isSoon(task, timezone));

  /*
   * A luz apagando: a tarefa tinha uma proposta e agora tem horário. Vale
   * só para quem viu a mudança acontecer, por isso a memória é da tela.
   */
  const esperava = useRef(false);
  if (proposto) esperava.current = true;
  const acabouDeEntrar = esperava.current && !proposto && hasReserved;

  return (
    <li
      className={cx(
        "group flex items-start gap-3 border-b py-3",
        done && "opacity-70",
        needsTime ? "border-warn/35" : "border-line",
      )}
    >
      {/* `label` em volta: a área de toque é maior que a caixa. */}
      <label className="-m-2 flex cursor-pointer p-2">
        <Checkbox
          checked={done}
          disabled={busy}
          onChange={() => onToggle(task)}
          aria-label={done ? `Reabrir ${task.title}` : `Concluir ${task.title}`}
          className="mt-0.5 h-5 w-5"
        />
      </label>

      <div className="min-w-0 flex-1 sm:flex sm:flex-wrap sm:items-start sm:gap-x-6">
        <div className="min-w-0 flex-1 basis-[16rem]">
          <p className="flex flex-wrap items-baseline gap-x-2.5">
            <span
              className={cx(
                "text-md font-semibold leading-snug [overflow-wrap:anywhere]",
                done && "text-muted line-through",
              )}
            >
              {task.title}
            </span>
            {/* `normal` não aparece: um selo em todo item é ruído. */}
            {task.priority && task.priority !== "normal" ? (
              <Badge tone={PRIORITY_TONE[task.priority]}>
                {PRIORITY_LABEL[task.priority]}
              </Badge>
            ) : null}
          </p>
          <p className="mt-0.5 flex flex-wrap items-baseline gap-x-3 text-sm text-muted">
            {(task.due_at ?? task.due_date) ? (
              <span
                className={cx(
                  "tnum inline-flex items-center gap-1.5",
                  task.is_overdue && !done && "font-semibold text-danger",
                )}
              >
                {needsTime && task.is_overdue ? (
                  <span aria-hidden className="h-2 w-2 rounded-[2px] bg-danger" />
                ) : null}
                {/* `due_date` é dia, não instante: o fim do dia é o que
                    "vence dia 20" quer dizer. */}
                {dueLabel(task.due_at ?? `${task.due_date}T23:59:59Z`, timezone)}
              </span>
            ) : (
              <span>sem prazo</span>
            )}
            {task.estimated_min ? <span>{duration(task.estimated_min)}</span> : null}
            {task.focused_minutes > 0 ? (
              <span className="tnum">{duration(task.focused_minutes)} de foco</span>
            ) : null}
            {task.labels
              .filter((label) => label !== omitir?.tema)
              .map((label) => (
                <span key={label}>{label}</span>
              ))}
          </p>
        </div>

        {/* O tempo da tarefa, com a mesma linguagem da grade: aceso é
            proposta, painel com contorno é o que já está marcado. */}
        <div className="mt-1.5 text-sm sm:mt-0 sm:w-[15.5rem]">
          {hasReserved ? (
            blocos.map((block) => (
              <p key={block.event_ref_id} className="flex items-start gap-2.5 py-0.5">
                <Estado
                  tipo="flexible"
                  className={cx(
                    "mt-0.5",
                    acabouDeEntrar && "animate-[age-confirma_0.9s_ease_0.15s_both]",
                  )}
                />
                <span className="tnum">
                  <span className="block font-medium">
                    {range(block.start, block.end, timezone)}
                  </span>
                  <span className="text-muted">
                    {duration(block.minutes)} reservad
                    {block.minutes === 60 ? "a" : "as"}
                  </span>
                </span>
              </p>
            ))
          ) : proposto && !done ? (
            <p className="flex items-start gap-2.5 py-0.5">
              <Estado tipo="proposed" className="mt-0.5" />
              <span className="tnum">
                <span className="block font-medium">
                  {range(proposto.start, proposto.end, timezone)}
                </span>
                <span className="text-muted">proposta esperando você</span>
              </span>
            </p>
          ) : done || task.reserved.length > 0 ? null : (
            <div className="flex flex-wrap items-center gap-x-3 sm:flex-col sm:items-start">
              <span className={needsTime ? "font-medium text-warn" : "text-muted"}>
                sem tempo reservado
              </span>
              <button
                type="button"
                onClick={() => onSchedule(task)}
                className="elo -my-1 min-h-[2.25rem] py-1"
              >
                reservar tempo
              </button>
            </div>
          )}
        </div>

        {task.dropped_fields.length > 0 ? (
          <p className="mt-1 w-full text-sm leading-snug text-warn">
            O {task.provider_name ?? "provedor"} não guarda{" "}
            {task.dropped_fields.join(", ")} — isso fica só aqui no Age.
          </p>
        ) : null}
      </div>

      {/* No toque não existe hover: ali as ações ficam sempre à vista. */}
      <div className="-mr-2 -mt-1.5 flex transition-opacity focus-within:opacity-100 [@media(hover:hover)]:opacity-0 [@media(hover:hover)]:focus-within:opacity-100 [@media(hover:hover)]:group-hover:opacity-100">
        {onEdit ? (
          <button
            type="button"
            onClick={() => onEdit(task)}
            aria-label={`Editar ${task.title}`}
            className="grid h-9 w-9 place-items-center rounded-md text-muted transition-colors hover:bg-surface-2 hover:text-ink"
          >
            <IconEdit />
          </button>
        ) : null}
        <button
          type="button"
          onClick={() => onDelete(task)}
          aria-label={`Apagar ${task.title}`}
          className="grid h-9 w-9 place-items-center rounded-md text-muted transition-colors hover:bg-danger/15 hover:text-danger"
        >
          <IconTrash />
        </button>
      </div>
    </li>
  );
}

/**
 * Prazo dentro de 7 dias — o mesmo horizonte que `/tasks/overview` usa.
 *
 * Calcula sobre data, e não sobre o texto de `dueLabel`. A primeira
 * versão fazia regex no rótulo ("vence em \d+ dias"), o que acopla uma
 * decisão a uma string de interface: mudar "vence em 3 dias" para "em 3
 * dias" apagaria o aviso de toda a lista sem erro nenhum, e o sinal que
 * §8.1 chama de "o sinal que o produto existe para dar" desapareceria
 * em silêncio.
 */
function isSoon(task: Task, timezone: string): boolean {
  const iso = task.due_at ?? (task.due_date ? `${task.due_date}T23:59:59Z` : null);
  if (!iso) return false;
  return daysUntil(iso, timezone) <= 7;
}
