/**
 * As ferramentas da agenda: pular de dia, o que falta encaixar e a legenda.
 *
 * Em telas largas fica ao lado da grade; abaixo de 1280px, numa gaveta,
 * aberta por "Sem horário". Arrastar uma tarefa para a grade cria uma
 * proposta de reserva (§5.9.5). No toque, onde arrastar não funciona,
 * "reservar tempo" faz o mesmo.
 */

"use client";

import { useQuery } from "@tanstack/react-query";
import { format } from "date-fns";
import { ptBR } from "date-fns/locale";

import { MiniMes } from "@/components/calendar/mini-mes";
import { Estado, cx } from "@/components/ui";
import { api } from "@/lib/api-client";
import type { Task } from "@/lib/types";

export interface TarefaArrastada {
  id: string;
  titulo: string;
  minutos: number;
}

function prazo(t: Task): string | null {
  const iso = t.due_at ?? t.due_date;
  if (!iso) return null;
  const d = new Date(t.due_at ?? `${t.due_date}T12:00:00`);
  return format(d, "d MMM", { locale: ptBR });
}

const LEGENDA = [
  { tipo: "flexible", texto: "flexível: o Age pode remarcar" },
  { tipo: "semi_flexible", texto: "semi-flexível: move avisando" },
  { tipo: "fixed", texto: "fixo" },
  { tipo: "proposed", texto: "proposta esperando você" },
] as const;

export function FerramentasDaAgenda({
  cursor,
  timezone,
  onEscolherDia,
  onArrastarTarefa,
  onReservar,
  onAjuda,
}: {
  cursor: Date;
  timezone: string;
  onEscolherDia: (d: Date) => void;
  onArrastarTarefa: (t: TarefaArrastada | null) => void;
  /** Abre a escolha de horário: o caminho de quem não arrasta. */
  onReservar: (t: Task) => void;
  onAjuda: () => void;
}) {
  const tarefas = useQuery({
    queryKey: ["tasks", "abertas"],
    queryFn: () => api.get<Task[]>("/tasks"),
    staleTime: 30_000,
  });

  // Resposta fora do formato (proxy, versão antiga da API) não derruba
  // a agenda inteira: a barra só fica sem a lista.
  const semHorario = (Array.isArray(tarefas.data) ? tarefas.data : [])
    .filter((t) => t.status === "open" && t.reserved.length === 0)
    .sort((a, b) => {
      const pa = a.due_at ?? a.due_date ?? "9999";
      const pb = b.due_at ?? b.due_date ?? "9999";
      return pa.localeCompare(pb);
    })
    .slice(0, 8);

  return (
    <div className="space-y-7">
      <MiniMes selecionado={cursor} onEscolher={onEscolherDia} />

      <section aria-labelledby="sem-horario">
        <h2 id="sem-horario" className="text-lg">
          Sem horário
        </h2>
        {tarefas.isLoading ? (
          <p className="mt-1 text-sm text-muted">Carregando tarefas…</p>
        ) : semHorario.length === 0 ? (
          <p className="mt-1 text-sm leading-relaxed text-muted">
            Nenhuma tarefa esperando tempo na agenda.
          </p>
        ) : (
          <>
            <p className="mt-1 hidden text-sm leading-snug text-muted xl:block">
              Arraste para a grade para reservar o tempo.
            </p>
            <ul className="mt-1.5">
              {semHorario.map((t) => {
                const quando = prazo(t);
                return (
                  <li
                    key={t.id}
                    draggable
                    onDragStart={(e) => {
                      e.dataTransfer.effectAllowed = "move";
                      e.dataTransfer.setData("text/plain", t.title);
                      onArrastarTarefa({
                        id: t.id,
                        titulo: t.title,
                        minutos: t.estimated_min ?? 60,
                      });
                    }}
                    onDragEnd={() => setTimeout(() => onArrastarTarefa(null), 0)}
                    className="-mx-2 cursor-grab rounded-lg px-2 py-2 transition-colors hover:bg-surface-2 active:cursor-grabbing"
                    title="Arraste para a agenda"
                  >
                    <p className="text-sm font-semibold leading-snug">{t.title}</p>
                    <p className="mt-0.5 flex flex-wrap items-center gap-x-2.5 text-sm text-muted">
                      <span className="tnum">{t.estimated_min ?? 60} min</span>
                      {quando ? (
                        <span
                          className={cx(t.is_overdue && "font-semibold text-danger")}
                        >
                          {t.is_overdue ? "venceu " : "até "}
                          {quando}
                        </span>
                      ) : null}
                      <button
                        type="button"
                        onClick={() => onReservar(t)}
                        aria-label={`Reservar tempo para ${t.title}`}
                        className="elo -my-1 min-h-[2rem] py-1"
                      >
                        reservar tempo
                      </button>
                    </p>
                  </li>
                );
              })}
            </ul>
          </>
        )}
      </section>

      <section aria-labelledby="legenda">
        <h2 id="legenda" className="text-lg">
          Legenda
        </h2>
        <ul className="mt-2 space-y-2 text-sm leading-snug text-muted">
          {LEGENDA.map(({ tipo, texto }) => (
            <li key={tipo} className="flex items-center gap-2.5">
              <Estado tipo={tipo} />
              {texto}
            </li>
          ))}
          <li className="flex items-center gap-2.5">
            <span
              aria-hidden
              className="flex h-4 w-6 shrink-0 flex-col justify-center gap-px"
            >
              <span className="h-0.5 bg-warn" />
              <span className="h-0.5 bg-warn" />
            </span>
            passou do seu limite de horas no dia
          </li>
        </ul>
      </section>

      <button
        type="button"
        onClick={onAjuda}
        className="elo hidden min-h-[2rem] text-sm md:block"
      >
        Atalhos do teclado
      </button>
    </div>
  );
}
