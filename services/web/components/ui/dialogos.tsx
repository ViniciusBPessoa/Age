"use client";

import { useEffect, useId, useRef, type ReactNode } from "react";
import { IconX } from "./icons";
import { cx } from "./cx";
import { Button } from "./botao";

// ---------------------------------------------------------------
// Diálogo
// ---------------------------------------------------------------
/**
 * Modal sobre `<dialog>` nativo.
 *
 * O elemento nativo dá de graça o que costuma ser reimplementado
 * errado: Escape fecha, o foco fica preso dentro, e o resto da página
 * fica inerte para leitor de tela. Um `<div>` com `position: fixed` não
 * tem nada disso.
 *
 * O campo com `data-foco` recebe o foco ao abrir. `autoFocus` não serve
 * aqui: roda antes do `showModal`, que em seguida foca o "Fechar", e a
 * primeira barra de espaço digitada fechava o formulário.
 */
export function Dialog({
  open,
  onClose,
  title,
  description,
  children,
  footer,
  size = "md",
}: {
  /** `lg` para conteudo que empilha cartoes, como as propostas. */
  size?: "md" | "lg";
  open: boolean;
  onClose: () => void;
  title: string;
  description?: ReactNode;
  children: ReactNode;
  footer?: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    if (open && !el.open) {
      el.showModal();
      el.querySelector<HTMLElement>("[data-foco]")?.focus();
    }
    if (!open && el.open) el.close();
  }, [open]);

  return (
    <dialog
      ref={ref}
      aria-labelledby={titleId}
      onCancel={(e) => {
        e.preventDefault();
        onClose();
      }}
      // Clique no backdrop fecha. O `<dialog>` entrega o clique do
      // backdrop como clique no próprio elemento, daí a comparação.
      onClick={(e) => {
        if (e.target === ref.current) onClose();
      }}
      className={cx(
        size === "lg"
          ? "w-[min(56rem,calc(100vw-1.5rem))]"
          : "w-[min(32rem,calc(100vw-1.5rem))]",
        "m-auto rounded-2xl bg-canvas p-0 text-ink shadow-float open:animate-scale-in",
      )}
    >
      <div className="flex items-start justify-between gap-4 px-5 pb-4 pt-5 sm:px-6">
        <div className="min-w-0">
          <h2 id={titleId} className="text-xl [overflow-wrap:anywhere]">
            {title}
          </h2>
          {description ? (
            <p className="mt-1 text-sm leading-relaxed text-muted">{description}</p>
          ) : null}
        </div>
        <Button
          variant="quiet"
          size="icon"
          onClick={onClose}
          aria-label="Fechar"
          className="-mr-2 -mt-1"
        >
          <IconX />
        </Button>
      </div>
      {/* O corpo rola sozinho: sem isto, dois cartoes de proposta
          empilhados passam da altura da tela e o rodape com os botoes
          sai de vista, deixando a acao principal inalcancavel. */}
      <div className="max-h-[70dvh] overflow-y-auto px-5 pb-6 pt-0.5 text-sm sm:px-6">
        {children}
      </div>
      {footer ? (
        <div className="flex flex-wrap justify-end gap-2 border-t border-line px-5 py-4 sm:px-6">
          {footer}
        </div>
      ) : null}
    </dialog>
  );
}

/**
 * Gaveta: o `<dialog>` nativo encostado numa borda da tela.
 *
 * Mesmas garantias do `<Dialog>` (Escape, foco preso, resto inerte). O
 * conteúdo só monta aberto, para não duplicar ids com a versão que fica
 * na página em telas largas.
 */
export function Gaveta({
  aberta,
  onFechar,
  rotulo,
  lado = "esquerda",
  children,
}: {
  aberta: boolean;
  onFechar: () => void;
  rotulo: string;
  lado?: "esquerda" | "baixo";
  children: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    if (aberta && !el.open) el.showModal();
    if (!aberta && el.open) el.close();
  }, [aberta]);
  return (
    <dialog
      ref={ref}
      aria-label={rotulo}
      onCancel={(e) => {
        if (e.target !== ref.current) return;
        e.preventDefault();
        onFechar();
      }}
      onClick={(e) => {
        if (e.target === ref.current) onFechar();
      }}
      className={cx(
        "bg-canvas p-0 text-ink shadow-float",
        lado === "esquerda"
          ? "m-0 h-dvh max-h-none w-[min(21rem,88vw)] open:animate-fade-in"
          : "mx-0 mb-0 mt-auto max-h-[85dvh] w-full max-w-none rounded-t-2xl open:animate-sobe",
      )}
    >
      {aberta ? children : null}
    </dialog>
  );
}
