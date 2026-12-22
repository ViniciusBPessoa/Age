"use client";

import { forwardRef, type ButtonHTMLAttributes } from "react";
import { cx } from "./cx";

// ---------------------------------------------------------------
// Botão
// ---------------------------------------------------------------
/**
 * `aprovar` é a cor da proposta, e só aparece em quem aprova. Se outro
 * botão ficar amarelo, o amarelo deixa de querer dizer alguma coisa.
 */
type Variant = "primary" | "aprovar" | "secondary" | "ghost" | "danger" | "quiet";

const VARIANTS: Record<Variant, string> = {
  primary: "bg-brand text-brand-ink hover:bg-brand/90",
  aprovar: "bg-proposed text-proposed-ink hover:bg-proposed/85",
  secondary:
    "bg-surface text-ink ring-1 ring-inset ring-line-strong hover:bg-surface-2",
  ghost: "text-ink-2 hover:bg-surface-2 hover:text-ink",
  danger: "bg-danger text-surface hover:bg-danger/90",
  quiet: "text-muted hover:bg-surface-2 hover:text-ink",
};

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: Variant;
  size?: "sm" | "md" | "lg" | "icon";
  loading?: boolean;
  full?: boolean;
}

const SIZES: Record<NonNullable<ButtonProps["size"]>, string> = {
  sm: "h-9 gap-1.5 rounded-lg px-3.5 text-sm",
  md: "h-10 gap-2 rounded-lg px-4 text-sm",
  lg: "h-12 gap-2 rounded-lg px-5 text-base",
  icon: "h-10 w-10 rounded-lg",
};

export const Button = forwardRef<HTMLButtonElement, ButtonProps>(function Button(
  { variant = "secondary", size = "md", loading, full, children, className, ...rest },
  ref,
) {
  return (
    <button
      ref={ref}
      // `disabled` enquanto carrega evita o duplo-envio, que no chat
      // custaria dois turnos de LLM (§5.1 trata idempotência no
      // backend; aqui é só não provocar).
      disabled={rest.disabled || loading}
      aria-busy={loading || undefined}
      className={cx(
        "inline-flex select-none items-center justify-center whitespace-nowrap font-semibold",
        "transition-[background-color,color,transform] duration-150 ease-out active:scale-[0.98]",
        "disabled:pointer-events-none disabled:opacity-50",
        SIZES[size],
        VARIANTS[variant],
        full && "w-full",
        className,
      )}
      {...rest}
    >
      {loading ? <Spinner /> : null}
      {children}
    </button>
  );
});

export function Spinner({ className }: { className?: string }) {
  return (
    <span
      aria-hidden
      className={cx(
        "inline-block h-3.5 w-3.5 shrink-0 animate-spin rounded-full",
        "border-2 border-current border-t-transparent opacity-70",
        className,
      )}
    />
  );
}
