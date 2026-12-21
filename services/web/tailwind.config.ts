import type { Config } from "tailwindcss";

/*
 * Os tokens entram no tema para que `text-muted` seja classe de verdade
 * e um `text-[var(--muted)]`, que gera cor inválida, pareça o que é.
 * O papel de cada cor está em /DESIGN.md.
 *
 * Opacidade em `/N` só gera CSS para os degraus do Tailwind 3 (0, 5, 10,
 * 15, 20…). `/8` e `/12` somem calados: `tests/tokens-de-cor.test.ts`
 * reprova.
 */
export default {
  content: ["./app/**/*.{ts,tsx}", "./components/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        canvas: "rgb(var(--canvas) / <alpha-value>)",
        surface: "rgb(var(--surface) / <alpha-value>)",
        "surface-2": "rgb(var(--surface-2) / <alpha-value>)",
        "surface-3": "rgb(var(--surface-3) / <alpha-value>)",
        wall: "rgb(var(--wall) / <alpha-value>)",
        line: "rgb(var(--line) / <alpha-value>)",
        "line-strong": "rgb(var(--line-strong) / <alpha-value>)",
        ink: "rgb(var(--ink) / <alpha-value>)",
        "ink-2": "rgb(var(--ink-2) / <alpha-value>)",
        muted: "rgb(var(--muted) / <alpha-value>)",
        faint: "rgb(var(--faint) / <alpha-value>)",
        brand: "rgb(var(--brand) / <alpha-value>)",
        "brand-soft": "rgb(var(--brand-soft) / <alpha-value>)",
        "brand-ink": "rgb(var(--brand-ink) / <alpha-value>)",
        ok: "rgb(var(--ok) / <alpha-value>)",
        warn: "rgb(var(--warn) / <alpha-value>)",
        danger: "rgb(var(--danger) / <alpha-value>)",
        fixed: "rgb(var(--fixed) / <alpha-value>)",
        semi: "rgb(var(--semi) / <alpha-value>)",
        flexible: "rgb(var(--flexible) / <alpha-value>)",
        "flexible-line": "rgb(var(--flexible-line) / <alpha-value>)",
        proposed: "rgb(var(--proposed) / <alpha-value>)",
        "proposed-ink": "rgb(var(--proposed-ink) / <alpha-value>)",
        "proposed-line": "rgb(var(--proposed-line) / <alpha-value>)",
      },
      fontFamily: {
        sans: ["var(--font-sans)"],
        /* A voz do Age e os títulos. */
        voz: ["var(--font-voz)"],
        mono: ["var(--font-mono)"],
      },
      /* Nada abaixo de 12px. */
      fontSize: {
        "2xs": ["0.75rem", { lineHeight: "1rem" }],
        xs: ["0.8125rem", { lineHeight: "1.2rem" }],
        sm: ["0.875rem", { lineHeight: "1.3rem" }],
        base: ["0.9375rem", { lineHeight: "1.5rem" }],
        md: ["1rem", { lineHeight: "1.6rem" }],
        lg: ["1.125rem", { lineHeight: "1.65rem" }],
        xl: ["1.25rem", { lineHeight: "1.6rem" }],
        "2xl": ["1.5rem", { lineHeight: "1.9rem" }],
        "3xl": ["1.75rem", { lineHeight: "2.1rem" }],
        "4xl": ["2.125rem", { lineHeight: "2.4rem" }],
      },
      /* Janela (md), controle (lg), painel (xl), parede e diálogo (2xl). */
      borderRadius: {
        md: "0.5rem",
        lg: "0.625rem",
        xl: "0.75rem",
        "2xl": "1rem",
      },
      /* Só o que flutua de verdade tem sombra, e cada tema tem a sua. */
      boxShadow: {
        raised: "var(--shadow-raised)",
        float: "var(--shadow-float)",
      },
      keyframes: {
        "fade-in": { from: { opacity: "0" }, to: { opacity: "1" } },
        "scale-in": {
          from: { opacity: "0", transform: "scale(0.98)" },
          to: { opacity: "1", transform: "scale(1)" },
        },
        sobe: {
          from: { transform: "translateY(1.5rem)", opacity: "0" },
          to: { transform: "translateY(0)", opacity: "1" },
        },
      },
      animation: {
        "fade-in": "fade-in 0.2s ease-out both",
        "scale-in": "scale-in 0.16s cubic-bezier(0.22, 1, 0.36, 1) both",
        sobe: "sobe 0.22s cubic-bezier(0.22, 1, 0.36, 1) both",
      },
      transitionTimingFunction: {
        out: "cubic-bezier(0.22, 1, 0.36, 1)",
      },
    },
  },
  plugins: [],
} satisfies Config;
