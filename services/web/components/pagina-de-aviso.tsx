/** O corpo das páginas de 404 e de erro: a marca, o que houve e a saída. */

import type { ReactNode } from "react";

import { NomeDoAge } from "@/components/ui";

export function PaginaDeAviso({
  titulo,
  children,
}: {
  titulo: string;
  children: ReactNode;
}) {
  return (
    <main className="mx-auto flex min-h-dvh w-full max-w-[36rem] flex-col justify-center px-5 py-16">
      <NomeDoAge />
      <h1 className="mt-8 text-4xl">{titulo}</h1>
      <div className="mt-3 text-md leading-relaxed text-muted">{children}</div>
    </main>
  );
}
