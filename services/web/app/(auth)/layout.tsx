/**
 * A entrada: a parede inteira, com uma janela aberta, que é o formulário.
 *
 * Substitui a divisão em duas colunas com uma vitrine de propaganda ao
 * lado. As outras janelas são só a semana em volta (`aria-hidden`); a
 * acesa carrega a promessa do produto, que vale para todo mundo ler.
 */

import Link from "next/link";
import type { ReactNode } from "react";

import { BotaoDeTema } from "@/components/seletor-de-tema";
import { NomeDoAge } from "@/components/ui";

/** Onde cada coluna tem janela, em porcentagem da altura. */
const SEMANA: [topo: number, base: number][][] = [
  [
    [0, 34],
    [52, 100],
  ],
  [
    [12, 58],
    [70, 100],
  ],
  [
    [0, 26],
    [66, 100],
  ],
  [
    [0, 48],
    [60, 100],
  ],
];

function Coluna({ n, children }: { n: number; children?: ReactNode }) {
  return (
    <div className="relative hidden lg:block">
      {SEMANA[n].map(([topo, base]) => (
        <div
          key={topo}
          aria-hidden
          className="absolute inset-x-0 rounded-xl bg-surface/60"
          style={{ top: `${topo}%`, height: `${base - topo}%` }}
        />
      ))}
      {children}
    </div>
  );
}

const PROMESSA = "Nada entra na sua agenda sem você aprovar.";

export default function AuthLayout({ children }: { children: ReactNode }) {
  return (
    <div className="grid min-h-dvh gap-3 bg-wall p-2.5 sm:p-3 lg:grid-cols-[1fr_1fr_minmax(27rem,3fr)_1fr_1fr]">
      <Coluna n={0} />
      <Coluna n={1} />
      <div className="mx-auto flex w-full max-w-[34rem] flex-col rounded-2xl bg-surface px-5 pb-5 pt-5 sm:px-10 lg:max-w-none">
        <header className="flex items-center justify-between">
          <Link href="/" className="-my-1 rounded-lg py-1">
            <NomeDoAge />
          </Link>
          <BotaoDeTema className="-mr-2" />
        </header>
        <main className="mx-auto flex w-full max-w-[23rem] flex-1 flex-col justify-center py-10">
          {children}
        </main>
        <footer className="mx-auto w-full max-w-[23rem] space-y-1 text-sm leading-snug text-muted">
          <p className="lg:hidden">{PROMESSA}</p>
          <p>Sua chave de LLM fica cifrada e só é usada nas suas conversas.</p>
        </footer>
      </div>
      <Coluna n={2}>
        <aside className="age-luz age-hatch absolute inset-x-0 top-[34%] rounded-xl px-3.5 py-3 font-voz text-lg leading-snug">
          {PROMESSA}
        </aside>
      </Coluna>
      <Coluna n={3} />
    </div>
  );
}
