/**
 * Termina a conexão com o Google.
 *
 * Quem fala com o servidor é esta tela, num POST com o cookie da sessão, e
 * não o endereço que o Google abriu: um GET vindo de fora não muda nada.
 */

"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import { PaginaDeAviso } from "@/components/pagina-de-aviso";
import { Spinner } from "@/components/ui";
import { RequestFailed, api } from "@/lib/api-client";

const DESTINO = "/settings#google";

export function VoltaDoGoogle() {
  const [erro, setErro] = useState<string | null>(null);
  // O pedido vale uma vez, e o React monta duas vezes em desenvolvimento.
  const enviado = useRef(false);

  useEffect(() => {
    if (enviado.current) return;
    enviado.current = true;
    const q = new URLSearchParams(globalThis.location.search);
    // O código sai do endereço e do histórico antes de qualquer outra coisa.
    globalThis.history.replaceState(null, "", globalThis.location.pathname);
    const state = q.get("state");
    const code = q.get("code");
    if (!state || !code) {
      setErro(
        q.get("error") === "access_denied"
          ? "Você não deu a permissão, então nada foi ligado."
          : "O Google não mandou o que o Age precisava. Tente conectar de novo.",
      );
      return;
    }
    api
      .post("/calendar/connect/google/complete", { state, code })
      // Página inteira, e não navegação: a tela lê tudo de novo.
      .then(() => globalThis.location.replace(DESTINO))
      .catch((e: unknown) =>
        setErro(
          e instanceof RequestFailed
            ? e.message
            : "Não consegui falar com o Age. Tente conectar de novo.",
        ),
      );
  }, []);

  if (erro === null) {
    return (
      <PaginaDeAviso titulo="Ligando o Google Agenda">
        <p role="status" className="flex items-center gap-2">
          <Spinner /> só um instante…
        </p>
      </PaginaDeAviso>
    );
  }
  return (
    <PaginaDeAviso titulo="O Google Agenda não foi ligado.">
      <p role="alert">{erro}</p>
      <p className="mt-5">
        <Link href={DESTINO} className="elo">
          Voltar para Configurações
        </Link>
      </p>
    </PaginaDeAviso>
  );
}
