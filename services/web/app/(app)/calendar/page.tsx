import { redirect } from "next/navigation";

import { CalendarScreen } from "@/components/calendar/calendar-screen";
import { Unauthenticated, apiGet } from "@/lib/api-server";
import type { Me } from "@/lib/types";

export const dynamic = "force-dynamic";

/** `2026-02-31` tem a forma certa e não é dia: viraria 3 de março. */
function ehDia(texto: string): boolean {
  const d = new Date(`${texto}T00:00:00Z`);
  return !Number.isNaN(d.getTime()) && d.toISOString().slice(0, 10) === texto;
}

export default async function CalendarPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const { novo, frase, dia, evento } = await searchParams;
  let me: Me;
  try {
    me = await apiGet<Me>("/auth/me");
  } catch (err) {
    if (err instanceof Unauthenticated) redirect("/login");
    throw err;
  }

  // A busca de eventos fica no cliente, não aqui: a janela depende da
  // semana que a pessoa está olhando, e navegar entre semanas não deve
  // custar um round-trip de página inteira.
  const pedido =
    novo || dia || evento
      ? {
          novo: novo === "1",
          frase: typeof frase === "string" ? frase.slice(0, 300) : undefined,
          dia: typeof dia === "string" && ehDia(dia) ? dia : undefined,
          evento: typeof evento === "string" ? evento : undefined,
        }
      : undefined;
  return <CalendarScreen timezone={me.timezone} pedido={pedido} />;
}
