"use client";

import { type ReactNode } from "react";
import { IconAlert, IconCheck, IconInfo, IconX } from "./icons";
import { cx } from "./cx";
import { Button } from "./botao";

/**
 * Aviso na tela. Um só para erro, atenção, sucesso e informação.
 *
 * Erro é `role="alert"` (interrompe a leitura); o resto é `status`.
 */
export function Alerta({
  tom = "erro",
  children,
  acao,
  onFechar,
  className,
}: {
  tom?: "erro" | "aviso" | "ok" | "info";
  children: ReactNode;
  acao?: ReactNode;
  onFechar?: () => void;
  className?: string;
}) {
  const cor = {
    erro: "text-danger",
    aviso: "text-warn",
    ok: "text-ok",
    info: "text-muted",
  }[tom];
  const Icone = { erro: IconAlert, aviso: IconAlert, ok: IconCheck, info: IconInfo }[
    tom
  ];
  return (
    <div
      role={tom === "erro" ? "alert" : "status"}
      className={cx(
        "flex items-start gap-2.5 rounded-xl px-3.5 py-3 text-sm leading-relaxed text-ink",
        tom === "erro"
          ? "bg-danger/15"
          : tom === "aviso"
            ? "bg-warn/15"
            : "bg-surface-2",
        className,
      )}
    >
      <Icone className={cx("mt-1 h-4 w-4", cor)} />
      <div className="min-w-0 flex-1">{children}</div>
      {acao}
      {onFechar ? (
        <button
          type="button"
          onClick={onFechar}
          aria-label="Fechar aviso"
          className="-my-1.5 -mr-1.5 grid h-9 w-9 shrink-0 place-items-center rounded-lg text-muted transition-colors hover:text-ink"
        >
          <IconX />
        </button>
      ) : null}
    </div>
  );
}

/**
 * Estado vazio com uma ação, não só um texto triste.
 *
 * Lista vazia sem saída é um beco: a pessoa vê "nada aqui" e não sabe o
 * que fazer a respeito.
 */
export function Empty({
  title,
  children,
  action,
}: {
  title: string;
  children?: ReactNode;
  action?: ReactNode;
}) {
  return (
    <div className="flex max-w-[34rem] flex-col items-start gap-2 py-8">
      <p className="font-voz text-xl">{title}</p>
      {children ? (
        <p className="text-base leading-relaxed text-muted">{children}</p>
      ) : null}
      {action ? <div className="mt-3">{action}</div> : null}
    </div>
  );
}

/**
 * Erro de carregamento com botão de tentar de novo (§5.9.13): dizer o
 * que falhou e oferecer a saída é diferente de uma tela branca.
 */
export function LoadError({
  message,
  onRetry,
}: {
  message: string;
  onRetry?: () => void;
}) {
  return (
    <Alerta
      acao={
        onRetry ? (
          <Button size="sm" variant="secondary" onClick={onRetry} className="-my-1">
            Tentar de novo
          </Button>
        ) : null
      }
    >
      {message}
    </Alerta>
  );
}

/** Linhas de esqueleto, para a tela não piscar de vazia a cheia. */
export function SkeletonList({ rows = 3 }: { rows?: number }) {
  return (
    <div className="space-y-5 py-2" aria-hidden>
      {Array.from({ length: rows }).map((_, i) => (
        <div key={i} className="space-y-2.5">
          <div className="skeleton h-4 w-2/5" />
          <div className="skeleton h-3 w-3/5" />
        </div>
      ))}
    </div>
  );
}
