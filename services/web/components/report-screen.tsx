/**
 * Relatório do período (§5.9.9).
 *
 * "Números reais, sem elogio vazio." A regra do documento é literal:
 * "parabéns" com 2 de 6 sessões feitas destrói a confiança em todo o
 * resto — se o produto elogia um resultado ruim, a pessoa para de
 * acreditar nos números bons também.
 *
 * Por isso a frase do topo é `summary_text`, vinda do backend, e não
 * montada aqui. O tom é decisão de domínio e está testado lá; remontar
 * a frase no componente reabriria a decisão num lugar onde ninguém a
 * verifica. A tela só organiza os números em volta dela.
 *
 * Os padrões (`patterns`) também vêm prontos: §5.9.9 quer que o
 * relatório **ache** o padrão ("as sessões de sexta 19h você pulou 3 de
 * 4 vezes"), e isso é busca estatística com limiar — 3 amostras
 * mínimas, 60% — não formatação.
 */

"use client";

import { useQuery } from "@tanstack/react-query";
import { subDays } from "date-fns";
import { useMemo, useState } from "react";

import { LoadError, PageHeader, Select, SkeletonList } from "@/components/ui";
import { UsagePanel } from "@/components/report/usage-panel";
import { api } from "@/lib/api-client";
import { dateOf, duration, percent } from "@/lib/format";
import type { PeriodReport } from "@/lib/types";

const RANGES = [
  { days: 7, label: "últimos 7 dias" },
  { days: 14, label: "últimas 2 semanas" },
  { days: 30, label: "últimos 30 dias" },
] as const;

export function ReportScreen({ timezone }: { timezone: string }) {
  const [days, setDays] = useState<number>(7);

  const window = useMemo(() => {
    const end = new Date();
    return { start: subDays(end, days).toISOString(), end: end.toISOString() };
  }, [days]);

  const report = useQuery({
    queryKey: ["report", days],
    queryFn: () =>
      api.get<PeriodReport>("/reports/period", {
        start: window.start,
        end: window.end,
      }),
  });

  return (
    <div className="min-h-dvh pb-20 md:pb-10">
      <PageHeader
        title="Relatório"
        subtitle={
          report.data
            ? `${dateOf(report.data.period_start, timezone)} a ${dateOf(
                report.data.period_end,
                timezone,
              )}`
            : undefined
        }
        action={
          <>
            <label htmlFor="range" className="sr-only">
              Período
            </label>
            <Select
              id="range"
              value={days}
              onChange={(e) => setDays(Number(e.target.value))}
              className="h-10 w-auto text-sm"
            >
              {RANGES.map((option) => (
                <option key={option.days} value={option.days}>
                  {option.label}
                </option>
              ))}
            </Select>
          </>
        }
      />

      <div className="pagina space-y-10 pt-4">
        {report.isError ? (
          <LoadError
            message="Não consegui montar o relatório."
            onRetry={() => void report.refetch()}
          />
        ) : report.isLoading ? (
          <SkeletonList rows={3} />
        ) : report.data ? (
          <>
            {/* A frase do domínio, no tamanho que ela merece: é a
                leitura do período, e vinha em 13px cinza acima de três
                caixas. Sem elogio, por desenho (§5.9.9). */}
            {/* O texto é o relatório; os números embaixo são a conferência. */}
            <p className="max-w-[36rem] whitespace-pre-wrap font-voz text-xl leading-[1.55]">
              {report.data.summary_text}
            </p>

            <dl className="max-w-[40rem] border-t border-line">
              <Linha
                rotulo="Sessões de estudo"
                valor={`${report.data.study_done}/${report.data.study_planned}`}
                nota={
                  report.data.study_planned > 0
                    ? percent(report.data.study_completion)
                    : "nada planejado"
                }
              />
              <Linha
                rotulo="Tempo estudado"
                valor={duration(report.data.study_done_minutes)}
                nota={`de ${duration(report.data.study_planned_minutes)} planejados`}
              />
              {/* Zero aqui seria ruído para quem não usa o Pomodoro. */}
              {report.data.focus_minutes > 0 ? (
                <Linha
                  rotulo="Tempo focado"
                  valor={duration(report.data.focus_minutes)}
                  nota="no Pomodoro"
                />
              ) : null}
              <Linha
                rotulo="Eventos na agenda"
                valor={String(report.data.events_total)}
                nota="no período"
              />
              {report.data.routines.map((adherence) => (
                <Linha
                  key={adherence.routine_id ?? adherence.routine_title}
                  rotulo={adherence.routine_title}
                  valor={`${adherence.done}/${adherence.planned}`}
                  nota={[
                    adherence.meets_target === true
                      ? "na meta"
                      : adherence.meets_target === false
                        ? `${adherence.per_week.toFixed(1)}x de ${adherence.target_per_week}x`
                        : null,
                    adherence.moved > 0
                      ? `${adherence.moved} movida${adherence.moved === 1 ? "" : "s"}`
                      : null,
                  ]
                    .filter(Boolean)
                    .join(", ")}
                />
              ))}
            </dl>

            {report.data.patterns.length > 0 ? (
              <section className="max-w-[36rem]">
                <h2 className="text-xl">O que chamou atenção</h2>
                <ul className="mt-2 space-y-2 text-md leading-relaxed text-ink-2">
                  {report.data.patterns.map((pattern) => (
                    <li key={pattern}>{pattern}</li>
                  ))}
                </ul>
              </section>
            ) : null}

            <UsagePanel />
          </>
        ) : null}
      </div>
    </div>
  );
}

/**
 * Um número do período.
 *
 * O valor é 28px: era 18px, e num relatório o número É o conteúdo. A
 * barra só aparece quando a razão faz sentido (sessões feitas sobre
 * planejadas); para "eventos na agenda" não há denominador, e desenhar
 * uma barra cheia ali sugeriria uma meta que não existe.
 */
/** Uma linha de conferência: o que é, quanto foi, em relação a quê. */
function Linha({
  rotulo,
  valor,
  nota,
}: {
  rotulo: string;
  valor: string;
  nota: string;
}) {
  return (
    <div className="grid grid-cols-[minmax(0,1fr)_5.5rem_minmax(0,9rem)] items-baseline gap-x-4 border-b border-line py-2.5">
      <dt className="text-sm text-ink-2">{rotulo}</dt>
      <dd className="tnum text-right text-lg font-semibold leading-none">{valor}</dd>
      <dd className="tnum text-sm text-muted">{nota}</dd>
    </div>
  );
}
