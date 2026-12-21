/**
 * Hoje e os três dias seguintes, com o que já está marcado.
 *
 * Recebe quem abre uma conversa nova: antes de pedir qualquer coisa, a
 * pessoa vê onde há janela. Se a agenda não carregar, não aparece nada,
 * porque o convite para escrever continua valendo sem ela.
 */

"use client";

import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import { Parede } from "@/components/parede/parede";
import { api } from "@/lib/api-client";
import { diaDe, diaMais } from "@/lib/parede";
import type { AgeEvent } from "@/lib/types";

export function ProximosDias({ timezone }: { timezone: string }) {
  // "Hoje" só no cliente: o relógio do servidor é outro.
  const [hoje, setHoje] = useState<string | null>(null);
  useEffect(() => setHoje(diaDe(new Date().toISOString(), timezone)), [timezone]);

  const start = hoje ? `${diaMais(hoje, -1)}T00:00:00Z` : null;
  const end = hoje ? `${diaMais(hoje, 5)}T00:00:00Z` : null;
  const agenda = useQuery({
    queryKey: ["events", start, end],
    queryFn: () => api.get<{ events: AgeEvent[] }>("/calendar/events", { start, end }),
    enabled: hoje !== null,
    staleTime: 30_000,
  });

  if (agenda.isError) return null;
  return (
    <div className="min-h-[18.5rem]">
      {hoje ? (
        <Parede
          dias={[0, 1, 2, 3].map((n) => diaMais(hoje, n))}
          eventos={agenda.data?.events ?? []}
          timezone={timezone}
          carregando={agenda.isLoading}
          rem={1.5}
        />
      ) : null}
    </div>
  );
}
