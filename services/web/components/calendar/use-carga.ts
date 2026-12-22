/**
 * Quanto cada dia já tem ocupado, e se passou do limite da pessoa.
 *
 * A conta é do servidor: junta blocos sobrepostos, corta na meia-noite e
 * conhece o limite de horas por dia escolhido em Configurações.
 */

"use client";

import { useQuery } from "@tanstack/react-query";
import { useMemo } from "react";

import { api } from "@/lib/api-client";
import { duration } from "@/lib/format";
import type { Workload } from "@/lib/types";

export interface CargaDoDia {
  /** "6h30", ou vazio num dia sem nada marcado. */
  texto: string;
  /** Para o leitor de tela: "6h30 ocupadas, acima do seu limite de 6h". */
  descricao: string;
  /** De 0 a 1: quanto do limite do dia já foi. */
  parte: number;
  acima: boolean;
}

export type Carga = Map<string, CargaDoDia>;

export function useCarga(inicio: Date, fim: Date, ativa = true) {
  const start = inicio.toISOString();
  const end = fim.toISOString();
  const consulta = useQuery({
    // Sob "events": mudar um compromisso muda a carga.
    queryKey: ["events", "carga", start, end],
    queryFn: () => api.get<Workload>("/calendar/workload", { start, end }),
    enabled: ativa,
  });

  const carga = useMemo<Carga>(() => {
    const limite = consulta.data?.max_hours_per_day ?? 0;
    return new Map(
      (consulta.data?.days ?? []).map((d) => {
        const texto = d.busy_hours > 0 ? duration(Math.round(d.busy_hours * 60)) : "";
        return [
          d.day,
          {
            texto,
            descricao: !texto
              ? "nada marcado"
              : d.over_limit
                ? `${texto} ocupadas, acima do seu limite de ${duration(Math.round(limite * 60))}`
                : `${texto} ocupadas`,
            parte: limite > 0 ? Math.min(1, d.busy_hours / limite) : 0,
            acima: d.over_limit,
          },
        ];
      }),
    );
  }, [consulta.data]);

  return { carga, falhou: consulta.isError, tentarDeNovo: consulta.refetch };
}
