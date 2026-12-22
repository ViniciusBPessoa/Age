/**
 * O mês em miniatura, para pular de dia.
 *
 * Serve para pular para qualquer dia sem clicar "próximo" cinco vezes, e
 * mostra sob cada dia uma barra com quanto do limite de horas já foi: dá
 * para ver a semana carregada antes de abrir a semana. O dia que passou
 * do limite tem a barra dupla, para não depender da cor.
 */

"use client";

import {
  addDays,
  addMonths,
  endOfMonth,
  endOfWeek,
  format,
  isSameDay,
  isSameMonth,
  startOfMonth,
  startOfWeek,
} from "date-fns";
import { ptBR } from "date-fns/locale";
import { useState } from "react";

import { useCarga } from "@/components/calendar/use-carga";
import { Button, IconChevronLeft, IconChevronRight, cx } from "@/components/ui";

const SEMANA = ["D", "S", "T", "Q", "Q", "S", "S"];

export function MiniMes({
  selecionado,
  onEscolher,
}: {
  selecionado: Date;
  onEscolher: (dia: Date) => void;
}) {
  const [mes, setMes] = useState(() => startOfMonth(selecionado));
  // Quando a grade navega para outro mês, a miniatura acompanha.
  const [ultimoSelecionado, setUltimo] = useState(selecionado);
  if (!isSameDay(ultimoSelecionado, selecionado)) {
    setUltimo(selecionado);
    if (!isSameMonth(mes, selecionado)) setMes(startOfMonth(selecionado));
  }

  const inicio = startOfWeek(startOfMonth(mes), { locale: ptBR });
  const fim = endOfWeek(endOfMonth(mes), { locale: ptBR });

  const { carga, falhou, tentarDeNovo } = useCarga(inicio, fim);

  const dias: Date[] = [];
  for (let d = inicio; d <= fim; d = addDays(d, 1)) dias.push(d);
  const hoje = new Date();

  return (
    <div className="select-none">
      <div className="mb-1.5 flex items-center justify-between">
        <span className="font-voz text-lg first-letter:uppercase">
          {format(mes, "MMMM yyyy", { locale: ptBR })}
        </span>
        <div className="flex">
          <Button
            size="icon"
            variant="ghost"
            aria-label="Mês anterior"
            onClick={() => setMes((m) => addMonths(m, -1))}
          >
            <IconChevronLeft className="h-4 w-4" />
          </Button>
          <Button
            size="icon"
            variant="ghost"
            aria-label="Próximo mês"
            onClick={() => setMes((m) => addMonths(m, 1))}
          >
            <IconChevronRight className="h-4 w-4" />
          </Button>
        </div>
      </div>
      <div className="grid grid-cols-7 text-center text-2xs text-muted" aria-hidden>
        {SEMANA.map((d, i) => (
          <span key={i} className="py-1">
            {d}
          </span>
        ))}
      </div>
      <div
        className="grid grid-cols-7 gap-y-0.5 text-center"
        role="group"
        aria-label="Escolher dia"
      >
        {dias.map((d) => {
          const chave = format(d, "yyyy-MM-dd");
          const ehHoje = isSameDay(d, hoje);
          const ehSelecionado = isSameDay(d, selecionado);
          const foraDoMes = !isSameMonth(d, mes);
          const doDia = carga.get(chave);
          return (
            <button
              key={chave}
              type="button"
              onClick={() => onEscolher(d)}
              aria-label={`${format(d, "EEEE, d 'de' MMMM", { locale: ptBR })}${
                doDia?.texto ? `, ${doDia.descricao}` : ""
              }`}
              title={doDia?.texto ? doDia.descricao : undefined}
              aria-current={ehHoje ? "date" : undefined}
              aria-pressed={ehSelecionado}
              className={cx(
                "tnum relative grid h-9 w-full place-items-center rounded-md pb-1.5 text-sm transition-colors xl:h-8",
                ehSelecionado
                  ? "bg-surface font-semibold text-ink"
                  : foraDoMes
                    ? "text-faint hover:bg-surface-2"
                    : "text-ink-2 hover:bg-surface-2",
                ehHoje &&
                  "font-semibold text-ink underline decoration-2 underline-offset-2",
              )}
            >
              {format(d, "d")}
              {doDia?.texto ? (
                <span
                  aria-hidden
                  className="absolute inset-x-1.5 bottom-[3px] flex flex-col gap-px"
                >
                  {doDia.acima ? <span className="h-0.5 bg-warn" /> : null}
                  <span
                    className={cx("h-0.5", doDia.acima ? "bg-warn" : "bg-muted")}
                    style={{ width: `${Math.max(15, doDia.parte * 100)}%` }}
                  />
                </span>
              ) : null}
            </button>
          );
        })}
      </div>
      {falhou ? (
        <p role="alert" className="mt-1.5 text-sm text-muted">
          Não consegui ler a carga dos dias.{" "}
          <button
            type="button"
            onClick={() => void tentarDeNovo()}
            className="elo min-h-[2rem]"
          >
            Tentar de novo
          </button>
        </p>
      ) : null}
    </div>
  );
}
