/** Comparação de texto da paleta de busca. */

import { describe, expect, it } from "vitest";

import { ACOES } from "@/components/busca/acoes";
import { casa } from "@/lib/busca";

describe("casa", () => {
  it("ignora acento, caixa e a ordem das palavras", () => {
    expect(casa("Prova de Cálculo II", "calculo")).toBe(true);
    expect(casa("Prova de Cálculo II", "II PROVA")).toBe(true);
    expect(casa("revisao", "revisão")).toBe(true);
  });

  it("exige todas as palavras", () => {
    expect(casa("Prova de Cálculo II", "prova física")).toBe(false);
  });
});

describe("ações", () => {
  const achar = (termo: string) =>
    ACOES.filter((a) => casa(`${a.rotulo} ${a.termos ?? ""}`, termo)).map((a) => a.id);

  it("acha pela palavra que a pessoa usaria", () => {
    expect(achar("marcar")).toEqual(["novo-compromisso"]);
    expect(achar("ajustes")).toEqual(["configuracoes"]);
    expect(achar("tema")).toHaveLength(3);
  });
});
