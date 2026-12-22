/**
 * A geometria da parede: onde cada bloco cai no dia, e quais são os
 * vãos entre eles.
 *
 * É só desenho. "Vão" aqui é espaço vazio na tela, e não oferta de
 * horário: quem procura horário livre é o backend (§5.3, §9.5), que
 * conhece pausa, limite por dia e preferência. Por isso nada daqui vira
 * texto como "7h livres".
 *
 * As horas são decimais (`10.5` é 10:30), sempre no fuso da conta.
 */

import { TZDate } from "@date-fns/tz";
import { addDays, format } from "date-fns";

export interface Trecho {
  a: number;
  b: number;
}

/** `2026-12-21`, no fuso da conta. */
export function diaDe(iso: string, timezone: string): string {
  return format(new TZDate(new Date(iso), timezone), "yyyy-MM-dd");
}

/** O dia `n` depois de `dia`, os dois como `yyyy-MM-dd`. */
export function diaMais(dia: string, n: number): string {
  return format(addDays(new Date(`${dia}T12:00:00`), n), "yyyy-MM-dd");
}

/**
 * A parte de um intervalo que cai dentro de um dia, ou `null`.
 *
 * Um bloco das 23h à 1h aparece nos dois dias, cortado na meia-noite.
 */
export function trechoNoDia(
  inicio: string,
  fim: string,
  dia: string,
  timezone: string,
): Trecho | null {
  const di = diaDe(inicio, timezone);
  const df = diaDe(fim, timezone);
  if (di > dia || df < dia) return null;
  const hora = (iso: string) => {
    const z = new TZDate(new Date(iso), timezone);
    return z.getHours() + z.getMinutes() / 60;
  };
  const a = di < dia ? 0 : hora(inicio);
  const b = df > dia ? 24 : hora(fim);
  return b > a ? { a, b } : null;
}

/** Os espaços entre os trechos ocupados, dentro de `[a, b]`. */
export function vaos(ocupados: Trecho[], a: number, b: number): Trecho[] {
  const out: Trecho[] = [];
  let livreDesde = a;
  for (const t of [...ocupados].sort((x, y) => x.a - y.a)) {
    if (t.b <= a || t.a >= b) continue;
    if (t.a > livreDesde) out.push({ a: livreDesde, b: t.a });
    livreDesde = Math.max(livreDesde, t.b);
  }
  if (b > livreDesde) out.push({ a: livreDesde, b });
  return out;
}

/**
 * O compromisso que um clique em `hora` criaria, ou nada se ali não é livre.
 *
 * O começo é a meia hora de baixo, a mesma conta que a grade faz no
 * clique. O fim para no próximo compromisso.
 */
export function convite(livres: Trecho[], hora: number): Trecho | null {
  const vao = livres.find((v) => hora >= v.a && hora < v.b);
  if (!vao) return null;
  const a = Math.floor(hora * 2) / 2;
  return { a, b: Math.min(a + 1, Math.max(vao.b, a + 0.5)) };
}

/**
 * Divide a largura entre blocos que se sobrepõem.
 *
 * Proposta com conflito cai, por definição, em cima de um compromisso:
 * sem dividir, um esconderia o outro justo quando a pessoa precisa ver
 * os dois.
 */
export function comFaixas<T extends Trecho>(
  trechos: T[],
): (T & { faixa: number; de: number })[] {
  const ordenados = [...trechos].sort((x, y) => x.a - y.a || y.b - x.b);
  const out: (T & { faixa: number; de: number })[] = [];
  let grupo: (T & { faixa: number; de: number })[] = [];
  let fimDoGrupo = -1;
  const fechar = () => {
    const de = Math.max(1, ...grupo.map((g) => g.faixa + 1));
    for (const g of grupo) g.de = de;
    out.push(...grupo);
    grupo = [];
  };
  for (const t of ordenados) {
    if (t.a >= fimDoGrupo) fechar();
    let faixa = 0;
    while (grupo.some((g) => g.faixa === faixa && g.b > t.a)) faixa += 1;
    grupo.push({ ...t, faixa, de: 1 });
    fimDoGrupo = Math.max(fimDoGrupo, t.b);
  }
  fechar();
  return out;
}

/**
 * Que horas a parede mostra: das 8h às 19h, esticando para caber tudo o
 * que tem nela.
 */
export function horasVisiveis(trechos: Trecho[]): Trecho {
  return {
    a: Math.floor(Math.min(8, ...trechos.map((t) => t.a))),
    b: Math.ceil(Math.max(19, ...trechos.map((t) => t.b))),
  };
}
