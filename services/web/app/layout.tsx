import type { Metadata, Viewport } from "next";
import { Hanken_Grotesk, Literata } from "next/font/google";

import { Providers } from "@/components/providers";
import { SCRIPT_DO_TEMA } from "@/lib/tema";

import "./globals.css";

/*
 * Fontes pelo `next/font`, não por `<link>` ao Google: o arquivo é
 * baixado no build e servido do nosso domínio. Sem requisição a
 * terceiro em runtime (§6.2.5) e sem salto de layout.
 *
 * Literata é a voz do Age e os títulos; Hanken Grotesk é todo o resto.
 * As duas têm os acentos do português; os números tabulares são da
 * Hanken, que é quem escreve horas.
 */
const literata = Literata({
  subsets: ["latin"],
  axes: ["opsz"],
  display: "swap",
  variable: "--font-literata",
});
const hanken = Hanken_Grotesk({
  subsets: ["latin"],
  display: "swap",
  variable: "--font-hanken",
});

export const metadata: Metadata = {
  title: "Age",
  description: "Assistente de agenda conversacional",
  icons: { icon: "/icon.svg" },
};

export const viewport: Viewport = {
  themeColor: [
    { media: "(prefers-color-scheme: dark)", color: "#17201e" },
    { media: "(prefers-color-scheme: light)", color: "#edf1ee" },
  ],
  // `maximum-scale` deliberadamente ausente: travar o zoom é uma falha
  // de acessibilidade comum em app mobile, e quem precisa ampliar texto
  // perde a única saída que tem.
  width: "device-width",
  initialScale: 1,
};

export default function RootLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  return (
    // `suppressHydrationWarning`: o script abaixo escreve `data-theme`
    // no `<html>` antes do React hidratar, de propósito.
    <html
      lang="pt-BR"
      className={`${literata.variable} ${hanken.variable}`}
      suppressHydrationWarning
    >
      <head>
        {/* Aplica o tema escolhido ANTES da primeira pintura. No efeito
            do React, a tela piscava no tema do sistema a cada carga. */}
        <script dangerouslySetInnerHTML={{ __html: SCRIPT_DO_TEMA }} />
      </head>
      <body className="min-h-dvh">
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
