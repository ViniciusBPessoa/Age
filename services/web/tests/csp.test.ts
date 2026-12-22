/**
 * Script injetado na página não roda.
 *
 * Antes, a CSP aceitava `'unsafe-inline'` em script: qualquer
 * `<script>` que entrasse no HTML executaria. Agora só roda o que leva
 * o nonce do pedido.
 */

import { readFileSync } from "node:fs";
import { join } from "node:path";

import { NextRequest } from "next/server";
import { afterEach, describe, expect, it, vi } from "vitest";

import { CSP_SEM_SCRIPT, cspDaPagina } from "@/lib/csp";
import { middleware } from "@/middleware";

const pedido = (headers: Record<string, string> = {}) =>
  new NextRequest("http://localhost:3000/login", { headers });

const scriptSrc = (csp: string) =>
  csp
    .split("; ")
    .find((d) => d.startsWith("script-src "))
    ?.split(" ") ?? [];

afterEach(() => vi.unstubAllGlobals());

describe("CSP com nonce", () => {
  it("script nunca aceita inline sem nonce, nem eval em produção", () => {
    const regras = scriptSrc(cspDaPagina("abc", false));
    expect(regras).toContain("'nonce-abc'");
    expect(regras).not.toContain("'unsafe-inline'");
    expect(regras).not.toContain("'unsafe-eval'");
    expect(scriptSrc(CSP_SEM_SCRIPT)).toEqual(["script-src", "'none'"]);
  });

  it("cada pedido tem um nonce novo, o mesmo no pedido e na resposta", async () => {
    const [a, b] = [await middleware(pedido()), await middleware(pedido())];
    const csp = a.headers.get("content-security-policy") ?? "";
    expect(csp).toMatch(/'nonce-[A-Za-z0-9+/]{22}=='/);
    expect(a.headers.get("x-middleware-request-content-security-policy")).toBe(csp);
    expect(csp).toContain(`'nonce-${a.headers.get("x-middleware-request-x-nonce")}'`);
    expect(b.headers.get("content-security-policy")).not.toBe(csp);
  });

  it("o navegador não escolhe o nonce", async () => {
    const r = await middleware(
      pedido({ "x-nonce": "atacante", "content-security-policy": "script-src *" }),
    );
    expect(r.headers.get("x-middleware-request-x-nonce")).not.toBe("atacante");
    expect(r.headers.get("x-middleware-request-content-security-policy")).not.toContain(
      "script-src *",
    );
  });

  it.each([
    ["sessão renovada", () => Response.json({ access_token: "t", expires_in: 900 })],
    ["renovação recusada", () => new Response(null, { status: 401 })],
  ])("%s também sai com a CSP", async (_nome, resposta) => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => resposta()),
    );
    const r = await middleware(pedido({ cookie: "age_refresh=r" }));
    expect(r.headers.get("content-security-policy")).toContain("'nonce-");
  });

  it("nenhuma página é gerada no build: sairia sem nonce", () => {
    const layout = readFileSync(join(process.cwd(), "app/layout.tsx"), "utf8");
    expect(layout).toContain("await headers()");
  });
});
