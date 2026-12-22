/** "dentista qui 15h" vira dia e hora, sem LLM (`lib/frase.ts`). */

import { describe, expect, it } from "vitest";

import { lerFrase } from "@/lib/frase";

const SP = "America/Sao_Paulo";
/** Terça, 22 de dezembro de 2026, 10:00 em São Paulo. */
const AGORA = new Date("2026-12-22T13:00:00Z");
const ler = (s: string) => {
  const f = lerFrase(s, SP, AGORA);
  return (
    f && [f.titulo, f.data, f.inicio, f.fim].filter((x) => x !== undefined).join("|")
  );
};

describe("dia e hora", () => {
  it.each([
    ["dentista qui 15h", "Dentista|2026-12-24|15:00|16:00"],
    ["Dentista quinta às 15h30", "Dentista|2026-12-24|15:30|16:30"],
    ["dentista na quinta-feira às 15:30", "Dentista|2026-12-24|15:30|16:30"],
    ["quinta dentista 15h", "Dentista|2026-12-24|15:00|16:00"],
    ["amanhã 9h academia", "Academia|2026-12-23|09:00|10:00"],
    ["reunião depois de amanhã às 14", "Reunião|2026-12-24|14:00|15:00"],
    ["prova de cálculo 20/10 às 8h", "Prova de cálculo|2027-10-20|08:00|09:00"],
    ["prova dia 20 10h", "Prova|2027-01-20|10:00|11:00"],
    ["consulta 3 de janeiro 11h", "Consulta|2027-01-03|11:00|12:00"],
    ["viagem 05/02/2028 7h", "Viagem|2028-02-05|07:00|08:00"],
    ["almoço sáb ao meio-dia", "Almoço|2026-12-26|12:00|13:00"],
    ["sexta que vem 10h banca", "Banca|2026-12-25|10:00|11:00"],
  ])("%s", (frase, esperado) => expect(ler(frase)).toBe(esperado));
});

describe("faixa e duração", () => {
  it.each([
    ["estágio amanhã das 13 às 18h", "Estágio|2026-12-23|13:00|18:00"],
    ["aula qua 8h-10h", "Aula|2026-12-23|08:00|10:00"],
    ["plantão amanhã das 11 às 2 da tarde", "Plantão|2026-12-23|11:00|14:00"],
    ["estudar amanhã 14h por 2h", "Estudar|2026-12-23|14:00|16:00"],
    ["corrida amanhã 7h por 45 min", "Corrida|2026-12-23|07:00|07:45"],
    ["estudar sex 19h por 1h30", "Estudar|2026-12-25|19:00|20:30"],
    // Um dia só no formulário: para na meia-noite.
    ["festa sáb 23h30", "Festa|2026-12-26|23:30|23:59"],
  ])("%s", (frase, esperado) => expect(ler(frase)).toBe(esperado));
});

describe("manhã, tarde e o que já passou", () => {
  it.each([
    ["dentista amanhã às 3", "Dentista|2026-12-23|15:00|16:00"],
    ["dentista amanhã às 3 da tarde", "Dentista|2026-12-23|15:00|16:00"],
    ["voo amanhã às 3 da madrugada", "Voo|2026-12-23|03:00|04:00"],
    ["jantar hoje 8 da noite", "Jantar|2026-12-22|20:00|21:00"],
    // São 10h de terça: 15h ainda é hoje, 9h já é amanhã.
    ["ligar para o banco 15h", "Ligar para o banco|2026-12-22|15:00|16:00"],
    ["ligar para o banco 9h", "Ligar para o banco|2026-12-23|09:00|10:00"],
    ["terça 9h dentista", "Dentista|2026-12-29|09:00|10:00"],
    ["terça 15h dentista", "Dentista|2026-12-22|15:00|16:00"],
  ])("%s", (frase, esperado) => expect(ler(frase)).toBe(esperado));
});

describe("só o dia", () => {
  it("não inventa a hora", () => {
    expect(ler("entregar trabalho sexta")).toBe("Entregar trabalho|2026-12-25");
    expect(ler("pagar IPVA até dia 30")).toBe("Pagar IPVA|2026-12-30");
  });
});

describe("na dúvida, fica no título", () => {
  it.each([
    "dentista",
    "ler capítulos 3 a 5",
    "estudar para a segunda prova",
    "ter aula de reforço",
    "estudar 2h",
    "comprar 15 cadernos",
    "exercício 31/02",
    "matemática",
    "",
  ])("%s", (frase) => expect(lerFrase(frase, SP, AGORA)).toBeNull());

  it("ordinal no meio, dia no fim", () => {
    expect(ler("segunda prova de cálculo sexta 10h")).toBe(
      "Segunda prova de cálculo|2026-12-25|10:00|11:00",
    );
  });
});

describe("fuso da conta", () => {
  it("hoje é o dia da conta, não o do navegador", () => {
    // 01:30 UTC de quarta ainda é terça à noite em São Paulo.
    const f = lerFrase("ligar amanhã 9h", SP, new Date("2026-12-23T01:30:00Z"));
    expect(f?.data).toBe("2026-12-23");
  });
});
