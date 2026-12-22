/**
 * Toda tela que aprova manda junto a versão do que está mostrando.
 *
 * Sem isso o servidor aplicaria o horário que outra aba acabou de mudar.
 */

import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

import { versoesVistas } from "@/lib/resultado-do-apply";
import type { Plan } from "@/lib/types";

const arquivos = (dir: string): string[] =>
  readdirSync(dir, { withFileTypes: true }).flatMap((e) =>
    e.isDirectory() ? arquivos(join(dir, e.name)) : [join(dir, e.name)],
  );

describe("versões vistas", () => {
  it("leva a versão de cada item do plano", () => {
    const plano = {
      items: [{ id: "a", versao: "1" }, { id: "b", versao: "2" }, { id: "c" }],
    } as unknown as Plan;
    expect(versoesVistas(plano)).toEqual({ a: "1", b: "2" });
  });

  it("quem manda item_ids manda também as versoes", () => {
    const telas = arquivos(join(process.cwd(), "components")).filter((f) =>
      /item_ids: itemIds/.test(readFileSync(f, "utf8")),
    );
    expect(telas.length).toBeGreaterThanOrEqual(3);
    for (const f of telas) {
      expect(readFileSync(f, "utf8"), f).toMatch(/versoes: .*versoesVistas\(/);
    }
  });
});
