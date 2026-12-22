/**
 * Política de segurança de conteúdo (CSP).
 *
 * Duas, porque são duas perguntas:
 *
 * - **Página**: script só roda com o nonce deste pedido. Um `<script>`
 *   injetado no HTML não o conhece e não executa. `'strict-dynamic'`
 *   deixa o carregador do Next (que tem o nonce) trazer os pedaços dele;
 *   navegador que entende isso ignora o `'self'`, que fica para os
 *   antigos.
 * - **`/api` e estáticos**: não há script nenhum para rodar.
 *
 * Estilo segue com `'unsafe-inline'`: o React escreve `style="..."` em
 * elementos (a posição dos blocos na agenda), e nonce não vale para
 * atributo.
 */

const COMUM = [
  "default-src 'self'",
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data: blob:",
  "font-src 'self' data:",
  "connect-src 'self'",
  // Explícitos: sem eles, valeria o `script-src`, onde o
  // `'strict-dynamic'` anula o `'self'`.
  "worker-src 'self'",
  "manifest-src 'self'",
  "object-src 'none'",
  "base-uri 'self'",
  "form-action 'self'",
  "frame-ancestors 'none'",
];

export function cspDaPagina(nonce: string, dev: boolean): string {
  // Em dev o hot reload do Next avalia código em tempo de execução.
  const avaliar = dev ? " 'unsafe-eval'" : "";
  return [
    ...COMUM,
    `script-src 'self' 'nonce-${nonce}' 'strict-dynamic'${avaliar}`,
  ].join("; ");
}

export const CSP_SEM_SCRIPT = [...COMUM, "script-src 'none'"].join("; ");

/** 128 bits aleatórios, novos a cada pedido. */
export function novoNonce(): string {
  return btoa(String.fromCharCode(...crypto.getRandomValues(new Uint8Array(16))));
}
