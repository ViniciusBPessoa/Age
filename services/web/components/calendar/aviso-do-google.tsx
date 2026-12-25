/** O que a pessoa precisa saber quando a cópia do Google não está em dia. */

"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";

import { CHAVE_DO_GOOGLE } from "@/components/settings/google";
import { Alerta } from "@/components/ui";
import { api } from "@/lib/api-client";
import type { GoogleConnections } from "@/lib/types";

export function AvisoDoGoogle({ lido }: { lido: boolean }) {
  const google = useQuery({
    queryKey: CHAVE_DO_GOOGLE,
    queryFn: () => api.get<GoogleConnections>("/calendar/connections"),
    staleTime: 60_000,
  });
  const vencida = google.data?.connections.some((c) => c.status === "expired");
  if (!vencida && lido) return null;
  return (
    <div className="px-4 pb-3 md:px-9 lg:px-11">
      <Alerta
        tom="aviso"
        acao={
          vencida ? (
            <Link href="/settings#google" className="elo">
              Reconectar
            </Link>
          ) : undefined
        }
      >
        {vencida
          ? "O Google parou de aceitar o acesso do Age. Os compromissos de lá podem estar desatualizados."
          : "Este período ainda não foi lido do Google Agenda. Pode haver compromisso que não aparece aqui."}
      </Alerta>
    </div>
  );
}
