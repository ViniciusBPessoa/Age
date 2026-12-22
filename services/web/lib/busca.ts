/**
 * O que a paleta de busca precisa saber e não depende da tela: como
 * abri-la de qualquer lugar e como comparar texto.
 */

export const EVENTO_ABRIR_BUSCA = "age:abrir-busca";

/** Abre a paleta. Quem escuta é `<Busca>`, no shell do app. */
export function abrirBusca(): void {
  globalThis.dispatchEvent(new Event(EVENTO_ABRIR_BUSCA));
}

/** Minúsculas e sem acento: "calculo" acha "Cálculo". */
export function normalizar(texto: string): string {
  return texto.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase().trim();
}

/** Verdadeiro se o texto tem todas as palavras do termo, em qualquer ordem. */
export function casa(texto: string, termo: string): boolean {
  const alvo = normalizar(texto);
  return normalizar(termo)
    .split(/\s+/)
    .every((palavra) => alvo.includes(palavra));
}
