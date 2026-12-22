/**
 * HEAD em `/api` nunca chega ao core-api.
 *
 * Sem um `HEAD` exportado, o Next atende o verbo chamando o `GET` da
 * rota, e a de stream abriria uma conexão SSE para uma resposta sem
 * corpo. Sabotagem que este teste pega: apagar o export.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import * as rota from "@/app/api/[...path]/route";

let fetchSimulado: ReturnType<typeof vi.fn>;

beforeEach(() => {
  fetchSimulado = vi.fn(async () => Response.json({}));
  vi.stubGlobal("fetch", fetchSimulado);
});
afterEach(() => vi.unstubAllGlobals());

describe("HEAD no BFF", () => {
  it("é respondido aqui, com os verbos aceitos e sem corpo", async () => {
    expect(rota).toHaveProperty("HEAD");
    const r = rota.HEAD();
    expect(r.status).toBe(405);
    expect(r.headers.get("allow")).toContain("GET");
    expect(r.body).toBeNull();
    expect(fetchSimulado).not.toHaveBeenCalled();
  });
});
