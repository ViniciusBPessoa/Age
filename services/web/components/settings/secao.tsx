/** A seção das Configurações: título à esquerda, conteúdo à direita. */

import { type ReactNode } from "react";
import { cx } from "@/components/ui";

export function Section({
  id,
  title,
  description,
  children,
}: {
  /** Para a busca chegar direto aqui. */
  id?: string;
  title: string;
  description?: string;
  children: ReactNode;
}) {
  return (
    <section
      id={id}
      className="scroll-mt-20 grid gap-x-10 gap-y-3 border-b border-line py-8 last:border-0 lg:grid-cols-[14rem_minmax(0,1fr)]"
    >
      <div>
        <h2 className="text-lg">{title}</h2>
        {description ? (
          <p className="mt-1 text-sm leading-relaxed text-muted">{description}</p>
        ) : null}
      </div>
      <div className="min-w-0">{children}</div>
    </section>
  );
}

/** Um item da seção: linha com divisória, sem caixa. */
export function Bloco({
  children,
  className,
}: {
  children: ReactNode;
  className?: string;
}) {
  return (
    <div className={cx("border-b border-line first:pt-0 last:border-0", className)}>
      {children}
    </div>
  );
}
