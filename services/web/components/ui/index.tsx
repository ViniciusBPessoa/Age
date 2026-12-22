/**
 * Primitivas de UI.
 *
 * Existem para que a decisão de acessibilidade seja tomada uma vez.
 * §8.2 pede foco visível, ARIA nos cartões e navegação por teclado — se
 * cada tela montar o seu próprio botão, essa regra vira sorte. Aqui
 * `<Button>` já é `<button>` de verdade (foco e Enter de graça),
 * `<Field>` já liga `<label htmlFor>` ao id, e `<Dialog>` já prende o
 * Escape.
 *
 * Deliberadamente sem biblioteca de componentes: o que esta UI precisa
 * é pequeno e específico, e trazer Radix ou shadcn custaria mais em
 * dependência do que estas linhas.
 *
 * Os controles têm 40px ou mais de altura, que é o alvo confortável no
 * toque. O sistema visual está em /DESIGN.md.
 */

"use client";

import Link from "next/link";
import {
  forwardRef,
  useEffect,
  useId,
  useRef,
  type ButtonHTMLAttributes,
  type InputHTMLAttributes,
  type ReactNode,
  type SelectHTMLAttributes,
  type TextareaHTMLAttributes,
} from "react";

import {
  IconAlert,
  IconCheck,
  IconChevronDown,
  IconInfo,
  IconLock,
  IconSettings,
  IconX,
} from "./icons";

export * from "./icons";

export function cx(...parts: (string | false | null | undefined)[]) {
  return parts.filter(Boolean).join(" ");
}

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

/** A marca do Age: uma parede com duas janelas, uma delas acesa. */
export function Marca({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" aria-hidden className={cx("h-6 w-6 shrink-0", className)}>
      <rect x="1" y="1" width="22" height="22" rx="5" className="fill-brand" />
      <rect x="5.5" y="5.5" width="5" height="13" rx="1.25" className="fill-surface" />
      <rect x="13.5" y="5.5" width="5" height="7" rx="1.25" className="fill-proposed" />
    </svg>
  );
}

/** Marca e nome. O nome já é o link para casa em quem o envolve. */
export function NomeDoAge({ className }: { className?: string }) {
  return (
    <span className={cx("inline-flex items-center gap-2.5", className)}>
      <Marca />
      <span className="font-voz text-2xl font-medium leading-none tracking-[-0.01em]">
        Age
      </span>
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
 * celular traz o atalho para os Ajustes, que saiu da barra de baixo.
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
      <AtalhoDeAjustes className="-mr-2" />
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

/** Só no celular: no computador os Ajustes ficam na coluna da esquerda. */
export function AtalhoDeAjustes({ className }: { className?: string }) {
  return (
    <Link
      href="/settings"
      aria-label="Ajustes"
      className={cx(
        "grid h-10 w-10 shrink-0 place-items-center rounded-lg text-muted transition-colors hover:bg-surface-2 hover:text-ink md:hidden",
        className,
      )}
    >
      <IconSettings className="h-5 w-5" />
    </Link>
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
    if (open && !el.open) el.showModal();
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
