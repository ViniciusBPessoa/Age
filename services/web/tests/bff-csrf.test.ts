/**
 * CSRF: o BFF só aceita pedido que muda estado vindo de página do Age.
 *
 * Antes desta checagem, a única barreira era o `SameSite=Lax` do
 * cookie. Os testes chamam os handlers de verdade, com o `fetch` para o
 * core-api simulado: a pergunta é se o pedido CHEGA ao core-api, não se
 * uma função existe no arquivo.
 */

import { NextRequest } from "next/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { POST as catchAllPost, GET as catchAllGet } from "@/app/api/[...path]/route";
import { POST as loginPost } from "@/app/api/auth/login/route";
import { POST as logoutPost } from "@/app/api/auth/logout/route";
import { origemConfiavel } from "@/lib/bff-seguranca";

const HOST = "age.localhost";

function pedido(
  caminho: string,
  {
    method = "POST",
    headers = {},
  }: { method?: string; headers?: Record<string, string> },
): NextRequest {
  return new NextRequest(`https://${HOST}${caminho}`, {
    method,
    headers: { host: HOST, "content-type": "application/json", ...headers },
    body:
      method === "GET"
        ? undefined
        : JSON.stringify({ email: "a@b.dev", password: "x" }),
  });
}

const ctx = (path: string[]) => ({ params: Promise.resolve({ path }) });

let fetchSimulado: ReturnType<typeof vi.fn>;

beforeEach(() => {
  fetchSimulado = vi.fn(async () =>
    Response.json({ access_token: "tok", expires_in: 900 }, { status: 200 }),
  );
  vi.stubGlobal("fetch", fetchSimulado);
});

afterEach(() => {
  vi.unstubAllGlobals();
  delete process.env.AGE_PUBLIC_ORIGIN;
});

describe("origemConfiavel", () => {
  const req = (method: string, headers: Record<string, string>) =>
    new Request(`https://${HOST}/api/x`, {
      method,
      headers: { host: HOST, ...headers },
    });

  it("mesma origem passa", () => {
    expect(origemConfiavel(req("POST", { origin: `https://${HOST}` }))).toBe(true);
  });

  it.each([
    ["outro site", "https://evil.example"],
    ["subdomínio irmão", "https://x.age.localhost"],
    ["mesmo nome com porta diferente", `https://${HOST}:8443`],
    ["Origin null", "null"],
  ])("%s é recusado", (_nome, origem) => {
    expect(origemConfiavel(req("POST", { origin: origem }))).toBe(false);
  });

  it("sem Origin só passa com Sec-Fetch-Site same-origin", () => {
    expect(origemConfiavel(req("POST", {}))).toBe(false);
    expect(origemConfiavel(req("POST", { "sec-fetch-site": "cross-site" }))).toBe(
      false,
    );
    expect(origemConfiavel(req("POST", { "sec-fetch-site": "same-origin" }))).toBe(
      true,
    );
  });

  it("GET nunca é barrado", () => {
    expect(origemConfiavel(req("GET", { origin: "https://evil.example" }))).toBe(true);
  });

  it("AGE_PUBLIC_ORIGIN soma uma origem aceita", () => {
    process.env.AGE_PUBLIC_ORIGIN = "https://age.exemplo.com";
    expect(origemConfiavel(req("POST", { origin: "https://age.exemplo.com" }))).toBe(
      true,
    );
  });
});

describe("os handlers aplicam a checagem", () => {
  const MAL = { origin: "https://evil.example" };
  const BOM = { origin: `https://${HOST}` };

  it("catch-all: origem alheia recebe 403 e nada chega ao core-api", async () => {
    const res = await catchAllPost(
      pedido("/api/conversations", { headers: MAL }),
      ctx(["conversations"]),
    );
    expect(res.status).toBe(403);
    expect(fetchSimulado).not.toHaveBeenCalled();
  });

  it("catch-all: mesma origem é repassada", async () => {
    const res = await catchAllPost(
      pedido("/api/conversations", { headers: BOM }),
      ctx(["conversations"]),
    );
    expect(res.status).toBe(200);
    expect(fetchSimulado).toHaveBeenCalledOnce();
  });

  it("catch-all: GET de outra origem continua passando", async () => {
    const res = await catchAllGet(
      pedido("/api/conversations", { method: "GET", headers: MAL }),
      ctx(["conversations"]),
    );
    expect(res.status).toBe(200);
  });

  it("login: origem alheia recebe 403 (CSRF de login)", async () => {
    const res = await loginPost(pedido("/api/auth/login", { headers: MAL }));
    expect(res.status).toBe(403);
    expect(fetchSimulado).not.toHaveBeenCalled();
  });

  it("login: mesma origem entra e o token não vai no corpo", async () => {
    const res = await loginPost(pedido("/api/auth/login", { headers: BOM }));
    expect(res.status).toBe(200);
    expect(await res.json()).toEqual({ ok: true });
  });

  it("logout: origem alheia recebe 403 e os cookies ficam", async () => {
    const res = await logoutPost(pedido("/api/auth/logout", { headers: MAL }));
    expect(res.status).toBe(403);
    expect(res.headers.get("set-cookie")).toBeNull();
  });
});
