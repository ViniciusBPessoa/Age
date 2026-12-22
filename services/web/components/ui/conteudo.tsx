"use client";

import Link from "next/link";
import { type ReactNode } from "react";
import { abrirBusca } from "@/lib/busca";
import { IconLock, IconSearch, IconSettings } from "./icons";
import { cx } from "./cx";

/**
 * Número com rótulo, lado a lado na linha do texto. Vários em sequência
 * leem como uma frase, não como fileira de painéis.
 */
export function Numero({
  valor,
  rotulo,
  tom,
}: {
  valor: ReactNode;
  rotulo: ReactNode;
  tom?: "danger" | "warn";
}) {
  return (
    <span className="inline-flex items-baseline gap-1.5">
      <span
        className={cx(
          "tnum text-xl font-semibold leading-none",
          tom === "danger" ? "text-danger" : tom === "warn" ? "text-warn" : "text-ink",
        )}
      >
        {valor}
      </span>
      <span className="text-sm text-muted">{rotulo}</span>
    </span>
  );
}

/**
 * Amostra de um dos quatro estados de um bloco de tempo, com a mesma
 * forma e cor que ele tem na grade.
 */
export function Estado({
  tipo,
  className,
}: {
  tipo: "fixed" | "semi_flexible" | "flexible" | "proposed";
  className?: string;
}) {
  const classe = {
    fixed: "age-fixo",
    semi_flexible: "age-semi",
    flexible: "age-flex rounded-[4px]",
    proposed: "age-luz age-hatch rounded-[4px]",
  }[tipo];
  return (
    <span
      aria-hidden
      className={cx("grid h-4 w-6 shrink-0 place-items-center", classe, className)}
    >
      {tipo === "fixed" ? <IconLock className="h-2.5 w-2.5" strokeWidth={2.5} /> : null}
    </span>
  );
}

// ---------------------------------------------------------------
// Superfícies
// ---------------------------------------------------------------
export function Panel({
  children,
  className,
  as: Tag = "section",
}: {
  children: ReactNode;
  className?: string;
  as?: "section" | "div" | "article" | "li";
}) {
  return <Tag className={cx("card", className)}>{children}</Tag>;
}

/**
 * Cabeçalho de tela: o título, uma linha de resumo e a ação.
 *
 * Alinha à esquerda com o corpo (`.pagina`) e rola junto com ele. No
 * celular traz a busca e os Ajustes, que não cabem na barra de baixo.
 */
export function PageHeader({
  title,
  subtitle,
  action,
}: {
  title: ReactNode;
  subtitle?: ReactNode;
  action?: ReactNode;
}) {
  return (
    <header className="pagina flex flex-wrap items-start gap-x-4 gap-y-3 pb-2 pt-5 md:pt-8">
      <div className="min-w-0 flex-1">
        <h1 className="text-3xl">{title}</h1>
        {subtitle ? (
          <p className="mt-1 text-sm leading-relaxed text-muted">{subtitle}</p>
        ) : null}
      </div>
      <AtalhosDoTopo className="-mr-2" />
      {/* No celular a ação desce para a própria linha: ao lado do título
          ela o cobria. */}
      {action ? (
        <div className="flex w-full items-center justify-between gap-2 sm:w-auto">
          {action}
        </div>
      ) : null}
    </header>
  );
}

const ATALHO_DO_TOPO =
  "grid h-10 w-10 shrink-0 place-items-center rounded-lg text-muted transition-colors hover:bg-surface-2 hover:text-ink";

/** Só no celular: no computador os dois ficam na coluna da esquerda. */
export function AtalhosDoTopo({ className }: { className?: string }) {
  return (
    <div className={cx("flex shrink-0 md:hidden", className)}>
      <button
        type="button"
        onClick={abrirBusca}
        aria-label="Buscar"
        className={ATALHO_DO_TOPO}
      >
        <IconSearch className="h-5 w-5" />
      </button>
      <Link href="/settings" aria-label="Ajustes" className={ATALHO_DO_TOPO}>
        <IconSettings className="h-5 w-5" />
      </Link>
    </div>
  );
}

/**
 * Etiqueta curta ao lado de um título.
 *
 * É texto, não pílula: status que precisa de fundo colorido para ser
 * visto compete com o conteúdo. A exceção é `proposed`, que é a única
 * coisa que a tela quer mesmo destacar.
 */
export function Badge({
  children,
  tone = "neutral",
}: {
  children: ReactNode;
  tone?: "neutral" | "ok" | "warn" | "danger" | "brand" | "proposed";
}) {
  const tones = {
    neutral: "text-muted",
    ok: "text-ok",
    warn: "text-warn",
    danger: "text-danger",
    brand: "text-brand",
    proposed: "age-luz rounded-md px-1.5 py-0.5",
  };
  return (
    <span
      className={cx(
        "inline-flex shrink-0 items-center gap-1 whitespace-nowrap text-xs font-semibold",
        tones[tone],
      )}
    >
      {children}
    </span>
  );
}

/** Barra de progresso, com o valor exposto ao leitor de tela. */
export function Progress({
  value,
  max = 100,
  tone = "brand",
  label,
  className,
}: {
  value: number;
  max?: number;
  tone?: "brand" | "ok" | "warn";
  label?: string;
  className?: string;
}) {
  const pct = max > 0 ? Math.min(100, Math.max(0, (value / max) * 100)) : 0;
  const tones = { brand: "bg-brand", ok: "bg-ok", warn: "bg-warn" };
  return (
    <div
      role="progressbar"
      aria-valuenow={Math.round(pct)}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-label={label}
      className={cx("h-2 overflow-hidden rounded-[4px] bg-wall", className)}
    >
      <div
        className={cx("h-full transition-[width] duration-500 ease-out", tones[tone])}
        style={{ width: `${pct}%` }}
      />
    </div>
  );
}
