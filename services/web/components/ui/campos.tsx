"use client";

import {
  forwardRef,
  type InputHTMLAttributes,
  type ReactNode,
  type SelectHTMLAttributes,
  type TextareaHTMLAttributes,
} from "react";
import { IconChevronDown } from "./icons";
import { cx } from "./cx";

// ---------------------------------------------------------------
// Campos
// ---------------------------------------------------------------
/*
 * O foco do campo engrossa o contorno (borda + anel de 1px na cor da
 * tinta). Trocar só a cor de uma borda de 1px passa despercebido.
 */
const FIELD_BASE = cx(
  "w-full rounded-lg border border-line-strong bg-surface px-3.5 text-base text-ink",
  "placeholder:text-faint outline-none transition-[border-color,box-shadow] duration-150",
  "focus:border-ink focus:ring-1 focus:ring-ink",
  "disabled:cursor-not-allowed disabled:opacity-50",
);

export function Field({
  label,
  hint,
  error,
  children,
  htmlFor,
  className,
}: {
  label: string;
  hint?: ReactNode;
  error?: string | null;
  children: ReactNode;
  htmlFor?: string;
  className?: string;
}) {
  return (
    <div className={cx("space-y-2", className)}>
      <label htmlFor={htmlFor} className="block text-sm font-semibold text-ink">
        {label}
      </label>
      {children}
      {/* `role="alert"` para o leitor de tela anunciar o erro quando
          aparecer, em vez de a pessoa descobrir ao tabular de volta. */}
      {error ? (
        <p role="alert" className="flex items-center gap-1.5 text-xs text-danger">
          {error}
        </p>
      ) : hint ? (
        <p className="text-xs leading-relaxed text-muted">{hint}</p>
      ) : null}
    </div>
  );
}

export const Input = forwardRef<
  HTMLInputElement,
  InputHTMLAttributes<HTMLInputElement>
>(function Input({ className, ...rest }, ref) {
  return <input ref={ref} className={cx(FIELD_BASE, "h-11", className)} {...rest} />;
});

export const Textarea = forwardRef<
  HTMLTextAreaElement,
  TextareaHTMLAttributes<HTMLTextAreaElement>
>(function Textarea({ className, ...rest }, ref) {
  return (
    <textarea
      ref={ref}
      className={cx(FIELD_BASE, "resize-none py-2.5 leading-relaxed", className)}
      {...rest}
    />
  );
});

/**
 * `<select>` nativo com seta própria.
 *
 * A seta do sistema operacional não respeita a cor do tema e fica
 * errada em UI escura. `appearance-none` a remove, e o chevron vem do
 * nosso conjunto de ícones — mas o elemento continua sendo um `select`
 * de verdade, então teclado, busca por digitação e o seletor nativo do
 * celular seguem funcionando. Um dropdown feito à mão perderia os três.
 */
export const Select = forwardRef<
  HTMLSelectElement,
  SelectHTMLAttributes<HTMLSelectElement> & { bare?: boolean }
>(function Select({ className, bare, children, ...rest }, ref) {
  return (
    <span
      className={cx(
        "relative inline-flex items-center",
        !bare && "w-full",
        // `min-w-0` em vez de `shrink-0`: com `shrink-0` o seletor de
        // provedor do chat ("Mock (testes) · mock-chat", 247px) não
        // cedia espaço e vazava 10px da janela a 768px, criando barra
        // de rolagem horizontal. A linha já tem `flex-wrap` — o que
        // faltava era deixar o elemento encolher antes de quebrar.
        bare && "min-w-0 max-w-full",
      )}
    >
      <select
        ref={ref}
        className={cx(
          "cursor-pointer appearance-none pr-8 outline-none transition-colors",
          bare
            ? "h-9 min-w-0 max-w-full truncate rounded-lg bg-transparent pl-2.5 text-sm font-medium text-muted hover:bg-surface-2 hover:text-ink focus-visible:ring-2 focus-visible:ring-ink"
            : cx(FIELD_BASE, "h-11"),
          className,
        )}
        {...rest}
      >
        {children}
      </select>
      <IconChevronDown
        className={cx(
          "pointer-events-none absolute right-2.5 opacity-60",
          bare ? "h-3.5 w-3.5" : "h-4 w-4",
        )}
      />
    </span>
  );
});

/**
 * Caixa de marcação, a mesma em toda tela. `luz` é para marcar o que
 * está proposto; o resto usa a cor de ação.
 */
export const Checkbox = forwardRef<
  HTMLInputElement,
  Omit<InputHTMLAttributes<HTMLInputElement>, "type"> & { luz?: boolean }
>(function Checkbox({ className, luz, ...rest }, ref) {
  return (
    <input
      ref={ref}
      type="checkbox"
      data-luz={luz || undefined}
      className={cx("age-check", className)}
      {...rest}
    />
  );
});

/**
 * Escolha entre poucas opções, todas à vista. A escolhida é a janela
 * aberta na parede.
 *
 * `modo` decide o papel para o leitor de tela: `botoes` troca o que a
 * tela mostra (`aria-pressed`); `radio` escolhe um valor.
 */
export function Segmented<T extends string>({
  itens,
  valor,
  onChange,
  rotulo,
  modo = "botoes",
  className,
  id,
}: {
  itens: {
    valor: T;
    rotulo: string;
    dica?: string;
    icone?: ReactNode;
    titulo?: string;
    tecla?: string;
  }[];
  valor: T | null;
  onChange: (valor: T) => void;
  rotulo: string;
  modo?: "botoes" | "radio";
  className?: string;
  id?: string;
}) {
  return (
    <div
      id={id}
      role={modo === "radio" ? "radiogroup" : "group"}
      aria-label={rotulo}
      className={cx("inline-flex gap-0.5 rounded-lg bg-wall p-[3px]", className)}
    >
      {itens.map((item) => {
        const ativo = item.valor === valor;
        return (
          <button
            key={item.valor}
            type="button"
            title={item.titulo}
            aria-keyshortcuts={item.tecla}
            onClick={() => onChange(item.valor)}
            className={cx(
              "flex min-h-[2.125rem] flex-1 flex-col items-center justify-center whitespace-nowrap rounded-[7px] px-3 text-sm transition-colors",
              ativo
                ? "bg-surface font-semibold text-ink"
                : "font-medium text-ink-2 hover:text-ink",
            )}
            {...(modo === "radio"
              ? { role: "radio", "aria-checked": ativo }
              : { "aria-pressed": ativo })}
          >
            <span className="flex items-center gap-1.5">
              {item.icone}
              {item.rotulo}
            </span>
            {item.dica ? (
              <span className="whitespace-normal pb-1 text-2xs font-normal text-muted">
                {item.dica}
              </span>
            ) : null}
          </button>
        );
      })}
    </div>
  );
}
