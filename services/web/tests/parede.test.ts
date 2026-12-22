import { describe, expect, it } from "vitest";

import {
  comFaixas,
  convite,
  diaDe,
  diaMais,
  horasVisiveis,
  trechoNoDia,
  vaos,
} from "@/lib/parede";

const TZ = "America/Sao_Paulo";

describe("trechoNoDia", () => {
  it("usa o fuso da conta, nao o do navegador", () => {
    // 01:00 UTC do dia 22 ainda e 22h do dia 21 em Sao Paulo.
    expect(diaDe("2026-12-22T01:00:00Z", TZ)).toBe("2026-12-21");
    expect(
      trechoNoDia("2026-12-22T01:00:00Z", "2026-12-22T02:30:00Z", "2026-12-21", TZ),
    ).toEqual({ a: 22, b: 23.5 });
  });

  it("corta na meia-noite e aparece nos dois dias", () => {
    const [ini, fim] = ["2026-12-21T23:00:00-03:00", "2026-12-22T01:00:00-03:00"];
    expect(trechoNoDia(ini, fim, "2026-12-21", TZ)).toEqual({ a: 23, b: 24 });
    expect(trechoNoDia(ini, fim, "2026-12-22", TZ)).toEqual({ a: 0, b: 1 });
    expect(trechoNoDia(ini, fim, "2026-12-23", TZ)).toBeNull();
  });

  it("terminar a meia-noite em ponto nao invade o dia seguinte", () => {
    const [ini, fim] = ["2026-12-21T22:00:00-03:00", "2026-12-22T00:00:00-03:00"];
    expect(trechoNoDia(ini, fim, "2026-12-21", TZ)).toEqual({ a: 22, b: 24 });
    expect(trechoNoDia(ini, fim, "2026-12-22", TZ)).toBeNull();
  });
});

describe("vaos", () => {
  it("dia vazio e uma janela so", () => {
    expect(vaos([], 8, 19)).toEqual([{ a: 8, b: 19 }]);
  });

  it("sobrepostos e fora de ordem nao criam janela falsa", () => {
    const ocupados = [
      { a: 13, b: 17 },
      { a: 8, b: 12 },
      { a: 9, b: 10 },
    ];
    expect(vaos(ocupados, 8, 19)).toEqual([
      { a: 12, b: 13 },
      { a: 17, b: 19 },
    ]);
  });

  it("ignora o que esta fora das horas mostradas", () => {
    expect(vaos([{ a: 6, b: 7 }], 8, 19)).toEqual([{ a: 8, b: 19 }]);
    expect(vaos([{ a: 0, b: 24 }], 8, 19)).toEqual([]);
  });
});

describe("comFaixas", () => {
  it("quem nao se sobrepoe ocupa a largura toda", () => {
    const r = comFaixas([
      { a: 8, b: 9 },
      { a: 9, b: 10 },
    ]);
    expect(r.map((x) => [x.faixa, x.de])).toEqual([
      [0, 1],
      [0, 1],
    ]);
  });

  it("conflito divide a largura, e so entre os que colidem", () => {
    const r = comFaixas([
      { a: 8, b: 10 },
      { a: 9, b: 11 },
      { a: 14, b: 15 },
    ]);
    expect(r.map((x) => [x.faixa, x.de])).toEqual([
      [0, 2],
      [1, 2],
      [0, 1],
    ]);
  });
});

it("horasVisiveis estica para caber o que foge do dia util", () => {
  expect(horasVisiveis([])).toEqual({ a: 8, b: 19 });
  expect(
    horasVisiveis([
      { a: 6.5, b: 7 },
      { a: 20, b: 21.5 },
    ]),
  ).toEqual({ a: 6, b: 22 });
});

it("convite mostra o que o clique criaria, so onde esta livre", () => {
  const livres = [
    { a: 6, b: 8 },
    { a: 10, b: 10.5 },
    { a: 12.25, b: 24 },
  ];
  expect(convite(livres, 6.9)).toEqual({ a: 6.5, b: 7.5 });
  // Nao passa por cima do proximo compromisso.
  expect(convite(livres, 7.6)).toEqual({ a: 7.5, b: 8 });
  expect(convite(livres, 10.2)).toEqual({ a: 10, b: 10.5 });
  expect(convite(livres, 12.3)).toEqual({ a: 12, b: 13 });
  // Em cima de compromisso nao convida.
  expect(convite(livres, 9)).toBeNull();
  expect(convite(livres, 8)).toBeNull();
});

it("diaMais atravessa o fim do mes", () => {
  expect(diaMais("2026-12-31", 1)).toBe("2027-01-01");
});
