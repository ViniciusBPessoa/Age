/**
 * Lê o dia e a hora de uma frase curta: "dentista qui 15h".
 *
 * Sem LLM e sem rede: são poucas formas, e errar aqui tem de ser
 * previsível. Na dúvida a palavra fica no título, e quem chama sempre
 * mostra o que foi entendido antes de salvar.
 */

import { TZDate } from "@date-fns/tz";

export interface Frase {
  /** O texto sem o dia e a hora. Vazio se só havia isso. */
  titulo: string;
  /** `YYYY-MM-DD`, no fuso da conta. */
  data: string;
  /** `HH:MM`. Ausente quando a frase só diz o dia. */
  inicio?: string;
  fim?: string;
}

type Trecho = [de: number, ate: number];

const MESES = "jan fev mar abr mai jun jul ago set out nov dez".split(" ");
const MES =
  "jan(?:eiro)?|fev(?:ereiro)?|mar(?:co)?|abr(?:il)?|mai(?:o)?|jun(?:ho)?|jul(?:ho)?|ago(?:sto)?|set(?:embro)?|out(?:ubro)?|nov(?:embro)?|dez(?:embro)?";
const SEMANA = ["dom", "seg", "ter", "qua", "qui", "sex", "sab"];
const DIA_DA_SEMANA =
  "domingo|dom|segunda|seg|terca|ter|quarta|qua|quinta|qui|sexta|sex|sabado|sab";
/** "na", "nesta", "na próxima", "até": saem do título junto com o dia. */
const ANTES_DO_DIA =
  "(?:(?:n[ao]|em|nest[ae]|ness[ae]|est[ae]|ate|para|pra)\\s+)?(?:(?:a|o)\\s+)?(?:proxim[ao]\\s+)?";

const HORA = "(\\d{1,2})(?:(?:h|:)([0-5]\\d)|\\s?h(?:oras?|rs?|s)?)?";
const PERIODO = "(?:\\s+(?:da|de)\\s+(madrugada|manha|tarde|noite))?";
const FIM = "(?![\\w/:])";

/** Minúsculas e sem acento, com o MESMO comprimento do original. */
function simples(texto: string): string {
  return Array.from(texto, (c) => {
    const base = c.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
    return base.length === c.length ? base : c;
  }).join("");
}

export function lerFrase(
  original: string,
  timezone: string,
  agora: Date = new Date(),
): Frase | null {
  const texto = original.normalize("NFC");
  const s = simples(texto);
  const z = new TZDate(agora, timezone);
  const hoje = Date.UTC(z.getFullYear(), z.getMonth(), z.getDate());
  const minutosAgora = z.getHours() * 60 + z.getMinutes();

  const horario = lerHorario(s);
  // A hora sai antes: em "20/10 15h" sobra só a data para procurar.
  const semHora = horario ? apagar(s, horario.trechos) : s;
  const passou = horario !== null && horario.inicio <= minutosAgora;
  const dia = lerDia(semHora, hoje, passou);
  if (!horario && !dia) return null;

  const trechos = [...(horario?.trechos ?? []), ...(dia ? [dia.trecho] : [])];
  return {
    titulo: limpar(texto, trechos),
    data: isoDe(dia?.data ?? somarDias(hoje, passou ? 1 : 0)),
    ...(horario
      ? { inicio: relogio(horario.inicio), fim: relogio(horario.fim) }
      : undefined),
  };
}

// ---------------------------------------------------------------
// Hora
// ---------------------------------------------------------------
function lerHorario(
  s: string,
): { inicio: number; fim: number; trechos: Trecho[] } | null {
  const faixa = lerFaixa(s);
  if (faixa) return faixa;

  const hora = lerHora(s);
  if (!hora) return null;
  const duracao = lerDuracao(apagar(s, [hora.trecho]));
  return {
    inicio: hora.minutos,
    fim: ateMeiaNoite(hora.minutos + (duracao?.minutos ?? 60)),
    trechos: duracao ? [hora.trecho, duracao.trecho] : [hora.trecho],
  };
}

/** "das 14 às 16h", "14h-16h", "de 9h30 até 11h". */
function lerFaixa(s: string) {
  const m = new RegExp(
    `(?<![\\w/:])(das?|de|entre)?\\s*${HORA}\\s*(as|ate|a|e|-|–)\\s*${HORA}${PERIODO}${FIM}`,
  ).exec(s);
  if (!m) return null;
  const [tudo, prefixo, h1, m1, , h2, m2, periodo] = m;
  // "capítulos 3 a 5" não é horário: ou há "das", ou um "h"/":" à vista.
  if (!/\d\s?h|\d:\d/.test(tudo) && prefixo !== "das") return null;
  const fim = emMinutos(h2, m2, periodo);
  let inicio = emMinutos(h1, m1, periodo);
  if (inicio === null || fim === null) return null;
  // "das 11 às 2 da tarde": o período é só do fim.
  if (inicio >= fim) inicio = emMinutos(h1, m1, "manha");
  if (inicio === null || inicio >= fim) return null;
  return { inicio, fim, trechos: [trechoDe(m)] };
}

function lerHora(s: string): { minutos: number; trecho: Trecho } | null {
  const meioDia = /(?<!\w)(?:ao?\s+)?meio[- ]dia(\s+e\s+meia)?(?!\w)/.exec(s);
  if (meioDia) return { minutos: meioDia[1] ? 750 : 720, trecho: trechoDe(meioDia) };

  const padrao = new RegExp(
    `(?<![\\w/:])(as\\s+|a\\s+)?${HORA}(\\s+e\\s+meia)?${PERIODO}${FIM}`,
    "g",
  );
  for (const m of s.matchAll(padrao)) {
    const [tudo, prefixo, h, min, meia, periodo] = m;
    const marcada = /\d\s?h|\d:\d/.test(tudo) || periodo !== undefined;
    if (!marcada && prefixo?.trim() !== "as") continue;
    // "estudar 2h" é duração, não duas da manhã.
    const solta = !prefixo && !periodo && !min && Number(h) < 6;
    if (solta) continue;
    // "por 2h" é lido em `lerDuracao`.
    if (/(?:por|durante)\s+$/.test(s.slice(0, m.index))) continue;
    const minutos = emMinutos(h, min ?? (meia ? "30" : undefined), periodo);
    if (minutos !== null) return { minutos, trecho: trechoDe(m) };
  }
  return null;
}

function lerDuracao(s: string): { minutos: number; trecho: Trecho } | null {
  const m =
    /(?<!\w)(?:por|durante)\s+(?:(\d{1,2})\s?h(?:oras?)?(?:\s?e?\s?(\d{1,2})(?:\s?min(?:utos?)?)?)?|(\d{1,3})\s?min(?:utos?)?)(?!\w)/.exec(
      s,
    );
  if (!m) return null;
  const minutos = m[3] ? Number(m[3]) : Number(m[1]) * 60 + Number(m[2] ?? 0);
  return minutos > 0 ? { minutos, trecho: trechoDe(m) } : null;
}

/** De 1 a 5 sem mais nada é de tarde: ninguém marca dentista às 3h. */
function emMinutos(h: string, min?: string, periodo?: string): number | null {
  let hora = Number(h);
  const deTarde =
    periodo === "tarde" ||
    periodo === "noite" ||
    (periodo === undefined && h.length === 1 && hora >= 1 && hora <= 5);
  if (deTarde && hora < 12) hora += 12;
  return hora > 23 ? null : hora * 60 + Number(min ?? 0);
}

/** O formulário tem um dia só: o que passaria da meia-noite para nela. */
const ateMeiaNoite = (minutos: number) => Math.min(minutos, 24 * 60 - 1);

const relogio = (minutos: number) =>
  `${String(Math.floor(minutos / 60)).padStart(2, "0")}:${String(minutos % 60).padStart(2, "0")}`;

// ---------------------------------------------------------------
// Dia. Datas em UTC à meia-noite: só o calendário importa aqui.
// ---------------------------------------------------------------
type Dia = { data: number; trecho: Trecho };

function lerDia(s: string, hoje: number, horaPassou: boolean): Dia | null {
  return (
    lerDataEscrita(s, hoje) ??
    lerDiaDoMes(s, hoje) ??
    lerRelativo(s, hoje) ??
    lerDiaDaSemana(s, hoje, horaPassou)
  );
}

/** "20/10", "20/10/2027", "20 de outubro", "3 jan". */
function lerDataEscrita(s: string, hoje: number): Dia | null {
  const m =
    new RegExp(
      `(?<![\\w/])${ANTES_DO_DIA}(?:dia\\s+)?(\\d{1,2})/(\\d{1,2})(?:/(\\d{4}|\\d{2}))?(?![\\w/])`,
    ).exec(s) ??
    new RegExp(
      `(?<![\\w/])${ANTES_DO_DIA}(?:dia\\s+)?(\\d{1,2})\\s+(?:de\\s+)?(${MES})(?:\\s+(?:de\\s+)?(\\d{4}))?(?!\\w)`,
    ).exec(s);
  if (!m) return null;
  const mes = /\d/.test(m[2]) ? Number(m[2]) - 1 : MESES.indexOf(m[2].slice(0, 3));
  const esteAno = new Date(hoje).getUTCFullYear();
  if (m[3]) {
    const ano = Number(m[3]) + (m[3].length === 2 ? 2000 : 0);
    const data = diaValido(ano, mes, Number(m[1]));
    return data === null ? null : { data, trecho: trechoDe(m) };
  }
  // Sem ano, a próxima vez que esse dia chega. Até 8 por causa de 29/02.
  for (let ano = esteAno; ano <= esteAno + 8; ano++) {
    const data = diaValido(ano, mes, Number(m[1]));
    if (data !== null && data >= hoje) return { data, trecho: trechoDe(m) };
  }
  return null;
}

/** "dia 20": deste mês, ou do próximo mês que tiver esse dia. */
function lerDiaDoMes(s: string, hoje: number): Dia | null {
  const m = /(?<!\w)(?:(?:no|ate|para|pra)\s+)?(?:o\s+)?dia\s+(\d{1,2})(?![\w/:])/.exec(
    s,
  );
  if (!m) return null;
  const d = new Date(hoje);
  for (let i = 0; i < 12; i++) {
    const data = diaValido(d.getUTCFullYear(), d.getUTCMonth() + i, Number(m[1]));
    if (data !== null && data >= hoje) return { data, trecho: trechoDe(m) };
  }
  return null;
}

function lerRelativo(s: string, hoje: number): Dia | null {
  const m = /(?<!\w)(?:(?:para|pra|ate)\s+)?(depois de amanha|amanha|hoje)(?!\w)/.exec(
    s,
  );
  if (!m) return null;
  const dias = { hoje: 0, amanha: 1, "depois de amanha": 2 }[m[1]] ?? 0;
  return { data: somarDias(hoje, dias), trecho: trechoDe(m) };
}

function lerDiaDaSemana(s: string, hoje: number, horaPassou: boolean): Dia | null {
  const padrao = new RegExp(
    `(?<!\\w)(${ANTES_DO_DIA})(${DIA_DA_SEMANA})(-feira|\\s+feira)?(\\s+que\\s+vem)?(?!\\w)`,
    "g",
  );
  // A última vence: em "segunda prova sexta", o dia é sexta.
  const achados = [...s.matchAll(padrao)].filter((m) => ehDia(m, s));
  const m = achados[achados.length - 1];
  if (!m) return null;
  const alvo = SEMANA.indexOf(m[2].slice(0, 3));
  let dias = (alvo - new Date(hoje).getUTCDay() + 7) % 7;
  const proxima = Boolean(m[4]) || /proxim/.test(m[1]);
  if (dias === 0 && (horaPassou || proxima)) dias = 7;
  return { data: somarDias(hoje, dias), trecho: trechoDe(m) };
}

/**
 * "segunda", "quarta", "quinta" e "sexta" também são ordinais, e "ter" é
 * verbo. Soltas no meio da frase, antes de outra palavra, ficam no título.
 */
function ehDia(m: RegExpExecArray, s: string): boolean {
  const [tudo, prefixo, nome, feira, queVem] = m;
  if (feira || queVem) return true;
  const resto = s.slice(m.index + tudo.length);
  const acaba = /^\s*(?:$|[,.;!?)–-]|(?:as|das|de|a|com|no|na|em|e|por)(?!\w))/.test(
    resto,
  );
  if (nome === "ter") return acaba && s.slice(0, m.index).trim() !== "";
  if (!/^(segunda|quarta|quinta|sexta)$/.test(nome)) return true;
  // "para a segunda prova" continua ordinal, com ou sem preposição.
  return acaba || (prefixo.trim() === "" && m.index === 0);
}

function diaValido(ano: number, mes: number, dia: number): number | null {
  const d = new Date(Date.UTC(ano, mes, dia));
  const certo = d.getUTCDate() === dia && d.getUTCMonth() === ((mes % 12) + 12) % 12;
  return certo ? d.getTime() : null;
}

const somarDias = (data: number, dias: number) => data + dias * 86_400_000;
const isoDe = (data: number) => new Date(data).toISOString().slice(0, 10);

// ---------------------------------------------------------------
// Título
// ---------------------------------------------------------------
const trechoDe = (m: RegExpExecArray): Trecho => [m.index, m.index + m[0].length];

/** Troca por espaços, para as posições continuarem valendo. */
function apagar(s: string, trechos: Trecho[]): string {
  return trechos.reduce(
    (t, [de, ate]) => t.slice(0, de) + " ".repeat(ate - de) + t.slice(ate),
    s,
  );
}

function limpar(texto: string, trechos: Trecho[]): string {
  const t = apagar(texto, trechos)
    .replace(/\s+/g, " ")
    .replace(/\s+([,.;])/g, "$1")
    .replace(/^[\s,.;–-]+|[\s,;–-]+$/g, "")
    // O que sobra pendurado depois de tirar "às 15h de" ou "no dia 20".
    .replace(/(?:^|\s)(?:na|no|em|às|as|de|das|dia)$/i, "")
    .trim();
  return t.charAt(0).toLocaleUpperCase("pt-BR") + t.slice(1);
}
