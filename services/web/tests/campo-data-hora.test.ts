import { describe, expect, it } from "vitest";

import { campoDataHora } from "@/lib/format";

describe("o campo de data e hora guarda o mesmo instante", () => {
  // Fusos diferentes: um deles não é o do aparelho que roda o teste.
  for (const iso of [
    "2026-12-22T18:00:00.000Z",
    "2026-12-22T15:00:00-03:00",
    "2026-12-22T23:30:00+05:30",
  ]) {
    it(`${iso} vai e volta sem andar`, () => {
      const volta = new Date(campoDataHora(iso)).getTime();
      expect(volta).toBe(new Date(iso).getTime());
    });
  }
});
