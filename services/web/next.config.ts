import type { NextConfig } from "next";

import { CSP_SEM_SCRIPT } from "./lib/csp";

/*
 * Cabeçalhos de segurança, em toda resposta.
 *
 * Não havia nenhum: a auditoria encontrou só `X-Powered-By: Next.js`,
 * que anuncia a stack e não protege nada. O que cada um faz:
 *
 * - CSP: a das PÁGINAS sai do `middleware.ts`, porque leva um nonce novo
 *   por pedido. Aqui fica a de `/api` e dos estáticos, que não executam
 *   script nenhum (`lib/csp.ts`).
 * - `frame-ancestors 'none'` + `X-Frame-Options`: ninguém embute o Age
 *   num iframe para induzir clique (clickjacking).
 * - `nosniff`: o navegador não "adivinha" que um anexo é HTML.
 * - `Referrer-Policy`: o id de conversa na URL não vaza para links
 *   externos (fontes da busca na web).
 * - `Permissions-Policy`: câmera, microfone e localização desligados;
 *   o produto não usa nenhum.
 */
const IS_DEV = process.env.NODE_ENV !== "production";

const SECURITY_HEADERS = [
  { key: "X-Frame-Options", value: "DENY" },
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
  {
    key: "Permissions-Policy",
    value: "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
  },
  // HSTS só faz efeito sob HTTPS, e o navegador ignora em http://localhost.
  ...(IS_DEV
    ? []
    : [
        {
          key: "Strict-Transport-Security",
          value: "max-age=31536000; includeSubDomains",
        },
      ]),
];

const nextConfig: NextConfig = {
  // Não anuncia a stack: `X-Powered-By: Next.js` só ajuda quem procura
  // a versão para casar com uma falha conhecida.
  poweredByHeader: false,

  async headers() {
    return [
      { source: "/:path*", headers: SECURITY_HEADERS },
      // Os caminhos que o `matcher` do middleware pula.
      {
        source:
          "/(api|_next|status|icones|icon.svg|favicon.ico|manifest.webmanifest|sw.js|offline.html)/:path*",
        headers: [{ key: "Content-Security-Policy", value: CSP_SEM_SCRIPT }],
      },
      // O link de reset traz o token na URL. A página o tira da barra no
      // primeiro instante, mas até lá nenhum pedido sai com ele no
      // `Referer`. A regra vem depois, então prevalece sobre a geral.
      {
        source: "/redefinir-senha",
        headers: [
          { key: "Referrer-Policy", value: "no-referrer" },
          { key: "X-Robots-Tag", value: "noindex, nofollow" },
        ],
      },
    ];
  },

  // Imagem de produção pequena: sem isto, o container leva node_modules
  // inteiro (ARQUITETURA.md §11.3).
  output: "standalone",

  // O BFF usa esta variável no servidor. Não tem prefixo NEXT_PUBLIC_
  // de propósito: o browser nunca precisa alcançar o core-api.
  env: {},

  eslint: { ignoreDuringBuilds: true },
  typescript: { ignoreBuildErrors: false },
};

export default nextConfig;
