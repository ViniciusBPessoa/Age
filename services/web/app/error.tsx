/**
 * Erro que nenhuma tela tratou.
 *
 * O detalhe técnico não vai para a tela; o `digest` vai, porque é o que
 * liga o relato da pessoa à linha do log.
 */

"use client";

import Link from "next/link";
import { useEffect } from "react";

import { PaginaDeAviso } from "@/components/pagina-de-aviso";
import { Button } from "@/components/ui";

export default function ErrorPage({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  useEffect(() => console.error(error), [error]);
  return (
    <PaginaDeAviso titulo="Não consegui abrir esta tela.">
      <p>Nada do que você marcou se perdeu. Tente de novo em alguns segundos.</p>
      {error.digest ? (
        <p className="mt-2 text-sm">Código do erro: {error.digest}</p>
      ) : null}
      <p className="mt-5 flex flex-wrap items-center gap-5">
        <Button variant="primary" onClick={reset}>
          Tentar de novo
        </Button>
        <Link href="/" className="elo">
          Voltar para o Age
        </Link>
      </p>
    </PaginaDeAviso>
  );
}
