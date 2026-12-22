/**
 * Painel de rotinas (§8.1).
 *
 * "Séries ativas com aderência das últimas 4 semanas (`3/3`, `2/3`),
 * botão de pausar sem apagar, e marca de flexível/fixa.
 * Deliberadamente **sem streak nem medalha** — a decisão de §5.9.4: o
 * produto mostra o fato, não gamifica."
 *
 * A ausência é a feature. Streak transforma uma falta em perda de
 * progresso, e aí um dia ruim faz a pessoa abandonar a série inteira —
 * o oposto do que o produto deveria causar. Pelo mesmo raciocínio,
 * **movida não conta como falta**: quem mudou a academia de terça para
 * quinta e foi, cumpriu. Por isso `moved` aparece separado de
 * `skipped`, e não somado nele.
 *
 * O "pausar sem apagar" resolve um problema concreto: viagem de duas
 * semanas. Sem pausa, as duas opções são apagar a série (e perder o
 * histórico) ou deixá-la acumular faltas que não são faltas.
 */

"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { addDays } from "date-fns";
import { useState } from "react";

import {
  Badge,
  Button,
  IconChevronDown,
  IconPause,
  IconPlay,
  Empty,
  LoadError,
  Numero,
  PageHeader,
  SkeletonList,
  Spinner,
  cx,
} from "@/components/ui";
import { api } from "@/lib/api-client";
import { duration, moment, percent, range } from "@/lib/format";
import type { Adherence, Flexibility, Occurrence, Routine } from "@/lib/types";

const FLEX_LABEL: Record<Flexibility, string> = {
  fixed: "fixa",
  semi_flexible: "semi-flexível",
  flexible: "flexível",
};

export function RoutinesScreen({ timezone }: { timezone: string }) {
  const queryClient = useQueryClient();
  const [open, setOpen] = useState<string | null>(null);

  const routines = useQuery({
    queryKey: ["routines"],
    // `include_ended`, não `include_paused`: pausada continua ativa
    // para a rota (§5.9.4 — pausar não encerra), e só a encerrada fica
    // fora por padrão. Pedir um parâmetro que não existe seria
    // ignorado em silêncio pelo FastAPI.
    queryFn: () => api.get<Routine[]>("/routines", { include_ended: false }),
  });

  function refresh() {
    void queryClient.invalidateQueries({ queryKey: ["routines"] });
  }

  return (
    <div className="min-h-dvh pb-20 md:pb-10">
      <PageHeader
        title="Rotinas"
        subtitle="Sem ofensiva e sem medalha, de propósito: o painel mostra o fato."
      />

      <div className="pagina pt-3">
        {routines.isError ? (
          <LoadError
            message="Não consegui carregar suas rotinas."
            onRetry={() => void routines.refetch()}
          />
        ) : routines.isLoading ? (
          <SkeletonList rows={2} />
        ) : (routines.data?.length ?? 0) === 0 ? (
          <Empty title="Nenhuma rotina ainda.">
            Peça no chat: &ldquo;quero academia 3x por semana&rdquo;. O Age simula a
            série, mostra onde ela bate com prova e deixa você escolher o horário antes
            de criar nada.
          </Empty>
        ) : (
          <ul>
            {routines.data?.map((routine) => (
              <RoutineCard
                key={routine.id}
                routine={routine}
                timezone={timezone}
                expanded={open === routine.id}
                onToggle={() =>
                  setOpen((current) => (current === routine.id ? null : routine.id))
                }
                onChanged={refresh}
              />
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------
function RoutineCard({
  routine,
  timezone,
  expanded,
  onToggle,
  onChanged,
}: {
  routine: Routine;
  timezone: string;
  expanded: boolean;
  onToggle: () => void;
  onChanged: () => void;
}) {
  const paused = routine.paused_at !== null;

  // 28 dias: as "últimas 4 semanas" de §8.1.
  const adherence = useQuery({
    queryKey: ["routines", routine.id, "adherence"],
    queryFn: () =>
      api.get<Adherence>(`/routines/${routine.id}/adherence`, { days: 28 }),
  });

  const occurrences = useQuery({
    queryKey: ["routines", routine.id, "occurrences"],
    queryFn: () =>
      // A rota recebe janela (`from`/`to`), não `limit`. Quatro
      // semanas para trás e duas para frente: o passado é o que se
      // marca, o futuro é o que se confere.
      api.get<Occurrence[]>(`/routines/${routine.id}/occurrences`, {
        from: addDays(new Date(), -28).toISOString(),
        to: addDays(new Date(), 14).toISOString(),
      }),
    enabled: expanded,
  });

  // `paused` é query param, não corpo: a rota é
  // `PATCH /routines/{id}?paused=true`. Mandar no corpo faria o
  // FastAPI usar o default `None`, e `set_routine_state` não mudaria
  // nada — o botão pareceria funcionar e a série seguiria como estava.
  const togglePause = useMutation({
    mutationFn: () => api.patch(`/routines/${routine.id}?paused=${!paused}`),
    onSuccess: onChanged,
  });

  const regra = lerRegra(routine.rrule);
  return (
    <li className="border-b border-line py-6">
      <div className={cx("grid gap-x-10 gap-y-4 sm:grid-cols-[minmax(0,1fr)_15rem]")}>
        <div className="min-w-0">
          <p className="flex flex-wrap items-baseline gap-x-3">
            <span className="font-voz text-xl">{routine.title}</span>
            <span className="text-sm text-muted">
              {FLEX_LABEL[routine.flexibility]}
            </span>
            {paused ? <Badge>pausada</Badge> : null}
          </p>
          <p className="mt-0.5 flex flex-wrap gap-x-3 text-sm text-muted">
            <span>{regra.texto}</span>
            <span>{duration(routine.duration_min)}</span>
            {routine.next_occurrence && !paused ? (
              <span className="tnum">
                próxima {moment(routine.next_occurrence, timezone)}
              </span>
            ) : null}
          </p>

          {adherence.data ? (
            <p className="mt-3 flex flex-wrap gap-x-7 gap-y-1.5">
              <Numero
                valor={`${adherence.data.done}/${adherence.data.planned}`}
                rotulo={
                  // Pausada há mais de 4 semanas lê "0/N", que parece
                  // "nunca fez". O motivo vai junto do número.
                  paused && adherence.data.done === 0
                    ? "nas últimas 4 semanas, pausada"
                    : "nas últimas 4 semanas"
                }
              />
              {adherence.data.moved > 0 ? (
                <Numero
                  valor={adherence.data.moved}
                  rotulo={adherence.data.moved === 1 ? "movida" : "movidas"}
                />
              ) : null}
              {adherence.data.skipped > 0 ? (
                <Numero
                  valor={adherence.data.skipped}
                  rotulo={adherence.data.skipped === 1 ? "pulada" : "puladas"}
                />
              ) : null}
              {adherence.data.target_per_week ? (
                <Numero
                  valor={`${adherence.data.per_week.toFixed(1)}x`}
                  rotulo={`meta ${adherence.data.target_per_week}x/semana`}
                />
              ) : null}
            </p>
          ) : null}

          <div className="-ml-3 mt-2 flex flex-wrap items-center gap-x-1">
            <Button
              size="sm"
              variant="quiet"
              onClick={onToggle}
              aria-expanded={expanded}
            >
              {expanded ? "esconder" : "ver ocorrências"}
              <IconChevronDown
                className={cx(
                  "transition-transform duration-200",
                  expanded && "rotate-180",
                )}
              />
            </Button>
            <Button
              size="sm"
              variant="quiet"
              loading={togglePause.isPending}
              onClick={() => togglePause.mutate()}
            >
              {togglePause.isPending ? null : paused ? <IconPlay /> : <IconPause />}
              {paused ? "retomar" : "pausar"}
            </Button>
            {!paused ? (
              <span className="px-3 text-sm text-faint">
                pausar não apaga o histórico
              </span>
            ) : null}
          </div>
        </div>

        {regra.dias ? (
          <SemanaDaRotina
            dias={regra.dias}
            flexibility={routine.flexibility}
            pausada={paused}
          />
        ) : null}
      </div>

      {expanded ? (
        <div className="animate-fade-in pt-3">
          {occurrences.isLoading ? (
            <p className="flex items-center gap-2 text-sm text-muted">
              <Spinner /> carregando…
            </p>
          ) : (occurrences.data?.length ?? 0) === 0 ? (
            <p className="text-sm text-muted">Nenhuma ocorrência ainda.</p>
          ) : (
            <ul className="divide-y divide-line">
              {occurrences.data?.map((occurrence) => (
                <OccurrenceRow
                  key={`${occurrence.routine_id}-${occurrence.start}`}
                  occurrence={occurrence}
                  routineId={routine.id}
                  timezone={timezone}
                  onChanged={() => {
                    void occurrences.refetch();
                    void adherence.refetch();
                  }}
                />
              ))}
            </ul>
          )}
        </div>
      ) : null}
    </li>
  );
}

// ---------------------------------------------------------------
const STATUS_STYLE: Record<
  Occurrence["status"],
  { label: string; tone: "neutral" | "ok" | "brand" }
> = {
  planned: { label: "planejada", tone: "neutral" },
  done: { label: "feita", tone: "ok" },
  // Pulada em tom neutro, não em vermelho: §5.9.4 mostra o fato, e
  // pintar a falta de vermelho é a repreensão que o produto evita.
  skipped: { label: "pulada", tone: "neutral" },
  moved: { label: "movida", tone: "brand" },
};

function OccurrenceRow({
  occurrence,
  routineId,
  timezone,
  onChanged,
}: {
  occurrence: Occurrence;
  routineId: string;
  timezone: string;
  onChanged: () => void;
}) {
  const past = new Date(occurrence.end) < new Date();
  const style = STATUS_STYLE[occurrence.status];

  const mark = useMutation({
    mutationFn: (status: "done" | "skipped") =>
      api.post(`/routines/${routineId}/mark`, {
        scheduled_start: occurrence.start,
        status,
      }),
    onSuccess: onChanged,
  });

  return (
    <li className="flex min-h-[2.75rem] flex-wrap items-center gap-x-4 py-1.5 text-sm">
      <span className="tnum min-w-0 flex-1 truncate">
        {range(occurrence.start, occurrence.end, timezone)}
      </span>

      <Badge tone={style.tone}>{style.label}</Badge>

      {occurrence.actual_min ? (
        <span className="tnum text-muted">{duration(occurrence.actual_min)}</span>
      ) : null}

      {occurrence.moved_to ? (
        <span className="tnum text-muted">
          para {moment(occurrence.moved_to, timezone)}
        </span>
      ) : null}

      {/* Marcação rápida (§8.1): só para o que já passou. Oferecer
          "feito" numa ocorrência de amanhã convidaria a registrar o que
          não aconteceu, e aí o relatório mede ficção. */}
      {past && occurrence.status === "planned" ? (
        <span className="flex gap-1">
          <button
            onClick={() => mark.mutate("done")}
            disabled={mark.isPending}
            aria-label="Marcar como feita"
            className="elo flex min-h-[2.25rem] items-center px-2 disabled:opacity-40"
          >
            feito
          </button>
          <button
            onClick={() => mark.mutate("skipped")}
            disabled={mark.isPending}
            aria-label="Marcar como pulada"
            className="elo flex min-h-[2.25rem] items-center px-2 disabled:opacity-40"
          >
            pulei
          </button>
        </span>
      ) : null}
    </li>
  );
}

/**
 * RRULE em português, para os casos comuns.
 *
 * Não é um parser de RFC 5545 — a expansão de verdade acontece no
 * backend, com `python-dateutil` (§5.9.4), e reimplementá-la aqui seria
 * duplicar a parte difícil no lugar errado. Isto só lê `FREQ` e `BYDAY`
 * para a linha de resumo, e cai no texto cru quando não reconhece.
 */
const WEEKDAY: Record<string, string> = {
  MO: "seg",
  TU: "ter",
  WE: "qua",
  TH: "qui",
  FR: "sex",
  SA: "sáb",
  SU: "dom",
};

function lerRegra(rrule: string): { texto: string; dias: string[] | null } {
  const parts = new Map(
    rrule
      .replace(/^RRULE:/i, "")
      .split(";")
      .map((piece) => piece.split("=") as [string, string]),
  );

  const freq = parts.get("FREQ");
  const byDay = parts.get("BYDAY");

  if (freq === "WEEKLY" && byDay) {
    const dias = byDay.split(",").map((day) => day.replace(/^[+-]?\d/, ""));
    const nomes = dias.map((day) => WEEKDAY[day] ?? day).join(", ");
    return { texto: `toda semana, ${nomes}`, dias };
  }
  if (freq === "DAILY") return { texto: "todo dia", dias: Object.keys(WEEKDAY) };
  if (freq === "WEEKLY") return { texto: "toda semana", dias: null };
  if (freq === "MONTHLY") return { texto: "todo mês", dias: null };
  return { texto: rrule, dias: null };
}

const ORDEM = ["SU", "MO", "TU", "WE", "TH", "FR", "SA"];

/**
 * Os dias em que a rotina ocupa a semana, com a forma que o bloco dela
 * tem na agenda. É figura: os dias já estão escritos ao lado.
 */
function SemanaDaRotina({
  dias,
  flexibility,
  pausada,
}: {
  dias: string[];
  flexibility: Flexibility;
  pausada: boolean;
}) {
  const classe = {
    fixed: "age-fixo inset-x-0",
    semi_flexible: "bg-wall inset-x-0",
    flexible: "age-flex inset-x-1 rounded-md",
  }[flexibility];
  return (
    <div aria-hidden className={cx("self-start", pausada && "opacity-50")}>
      <div className="grid grid-cols-7 text-center text-2xs text-muted">
        {ORDEM.map((d) => (
          <span key={d} className="pb-1">
            {WEEKDAY[d]}
          </span>
        ))}
      </div>
      <div className="grid h-16 grid-cols-7 overflow-hidden rounded-lg bg-wall">
        {ORDEM.map((d) => (
          <span key={d} className="relative">
            <span className="absolute inset-x-0.5 inset-y-0 rounded-[5px] bg-surface" />
            {dias.includes(d) ? (
              <span className={cx("absolute top-5 h-6", classe)} />
            ) : null}
          </span>
        ))}
      </div>
    </div>
  );
}
