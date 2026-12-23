/**
 * A porta do Pomodoro no BFF, e o resto do BFF que continua sem aceitar
 * Bearer. Chama os handlers de verdade, com o core-api simulado: a
 * pergunta é o que CHEGA a ele.
 */

import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import { NextRequest } from "next/server";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import * as geral from "@/app/api/[...path]/route";
import * as pomodoro from "@/app/api/integracoes/pomodoro/v1/[...path]/route";

const TOKEN = "Bearer agepomo_11111111-1111-4111-8111-111111111111.segredo-de-teste";
const COOKIE = "age_access=jwt-da-pessoa; age_refresh=refresh-da-pessoa";
const CONTRATO = JSON.parse(
  readFileSync(resolve(__dirname, "../../../docs/pomodoro-contrato-v1.json"), "utf8"),
) as { erros: Record<string, { status: number; corpo: unknown }> };
const FOCO = ["focos", "22222222-2222-4222-8222-222222222222"];

let core: ReturnType<typeof vi.fn>;
let resposta: () => Response;

beforeEach(() => {
  resposta = () => Response.json({ ok: true });
  core = vi.fn(async () => resposta());
  vi.stubGlobal("fetch", core);
});
afterEach(() => vi.unstubAllGlobals());

type Handler = (
  req: NextRequest,
  ctx: { params: Promise<{ path: string[] }> },
) => Promise<Response>;

function pede(
  rota: object,
  method: string,
  path: string[],
  headers: Record<string, string>,
  { query = "", body = "{}" } = {},
): Promise<Response> {
  const req = new NextRequest(`https://age.localhost/api/${path.join("/")}${query}`, {
    method,
    headers: { host: "age.localhost", ...headers },
    body: method === "GET" ? undefined : body,
  });
  const handler = (rota as Record<string, Handler>)[method]!;
  return handler(req, { params: Promise.resolve({ path }) });
}

const chegou = () => {
  const [url, init] = core.mock.calls[0] as [URL, RequestInit];
  return { url: new URL(url), headers: new Headers(init.headers) };
};

it("repassa o Bearer e a busca, e ignora o cookie", async () => {
  const query = "?inicio=2027-01-15T00%3A00%3A00-03%3A00";
  const r = await pede(
    pomodoro,
    "GET",
    ["itens"],
    { authorization: TOKEN, cookie: COOKIE },
    { query },
  );
  expect(r.status).toBe(200);
  const { url, headers } = chegou();
  expect(url.pathname).toBe("/api/integracoes/pomodoro/v1/itens");
  expect(url.search).toBe(query);
  expect(headers.get("authorization")).toBe(TOKEN);
  expect(headers.get("cookie")).toBeNull();
});

it.each([
  ["PUT", FOCO],
  ["DELETE", FOCO],
  ["POST", ["itens", "tarefa", "x", "concluir"]],
])("%s passa sem Origin: o aplicativo não é uma página", async (metodo, path) => {
  const r = await pede(pomodoro, metodo, path, { authorization: TOKEN });
  expect(r.status).toBe(200);
  expect(core).toHaveBeenCalledOnce();
});

it.each([
  ["só com o cookie de quem está logado", { cookie: COOKIE }],
  ["com outro esquema", { authorization: "Basic abc" }],
  ["com quebra no token", { authorization: "Bearer a b" }],
])("%s não entra, nem renova sessão", async (_nome, headers) => {
  const r = await pede(pomodoro, "GET", ["itens"], headers as Record<string, string>);
  expect(r.status).toBe(401);
  expect(r.headers.get("set-cookie")).toBeNull();
  expect(core).not.toHaveBeenCalled();
});

it.each([
  ["GET", ["conversations"]],
  ["GET", FOCO],
  ["POST", ["itens"]],
  ["PUT", ["itens", "tarefa", "x", "concluir"]],
  ["GET", ["itens", "..", "..", "v1", "auth", "me"]],
  ["PUT", ["focos", "../../../../v1/preferences"]],
  ["DELETE", ["itens", "tarefa", "x"]],
  ["DELETE", ["focos"]],
  ["DELETE", ["focos", "../../../../v1/tasks/x"]],
])("%s %j está fora do contrato", async (metodo, path) => {
  const r = await pede(pomodoro, metodo, path, { authorization: TOKEN });
  expect(r.status).toBe(404);
  expect(core).not.toHaveBeenCalled();
});

it("devolve o status e o Retry-After, e nenhum cookie", async () => {
  resposta = () =>
    Response.json(
      {},
      { status: 429, headers: { "Retry-After": "7", "Set-Cookie": "age_refresh=x" } },
    );
  const r = await pede(pomodoro, "GET", ["itens"], { authorization: TOKEN });
  expect(r.status).toBe(429);
  expect(r.headers.get("retry-after")).toBe("7");
  expect(r.headers.get("set-cookie")).toBeNull();
});

it("corpo grande e servidor fora do ar têm resposta própria", async () => {
  const grande = await pede(
    pomodoro,
    "PUT",
    FOCO,
    { authorization: TOKEN },
    { body: "x".repeat(20_000) },
  );
  expect(grande.status).toBe(413);
  expect(core).not.toHaveBeenCalled();

  resposta = () => {
    throw new TypeError("fora do ar");
  };
  const fora = await pede(pomodoro, "GET", ["itens"], { authorization: TOKEN });
  expect(fora.status).toBe(503);
});

it("apagar devolve 204 sem corpo, e não entra só com o cookie", async () => {
  resposta = () => new Response(null, { status: 204 });
  const r = await pede(pomodoro, "DELETE", FOCO, { authorization: TOKEN });
  expect([r.status, await r.text()]).toEqual([204, ""]);
  expect((core.mock.calls[0]![1] as RequestInit).method).toBe("DELETE");

  core.mockClear();
  const semToken = await pede(pomodoro, "DELETE", FOCO, { cookie: COOKIE });
  expect(semToken.status).toBe(401);
  expect(core).not.toHaveBeenCalled();
});

it("os erros que nascem aqui são os do contrato", async () => {
  const quem = { authorization: TOKEN };
  const provocados = {
    rota_desconhecida: await pede(pomodoro, "GET", ["conversations"], quem),
    corpo_grande: await pede(pomodoro, "PUT", FOCO, quem, { body: "x".repeat(20_000) }),
    fora_do_ar: await (() => {
      resposta = () => {
        throw new TypeError("fora do ar");
      };
      return pede(pomodoro, "GET", ["itens"], quem);
    })(),
  };
  for (const [nome, r] of Object.entries(provocados)) {
    const exemplo = CONTRATO.erros[nome]!;
    expect([r.status, await r.json()], nome).toEqual([exemplo.status, exemplo.corpo]);
  }
});

it("HEAD não abre pedido nenhum", () => {
  expect(pomodoro.HEAD().status).toBe(405);
  expect(core).not.toHaveBeenCalled();
});

it("no resto do BFF o Bearer do cliente não atravessa", async () => {
  await pede(geral, "GET", ["conversations"], { authorization: TOKEN });
  expect(chegou().headers.get("authorization")).toBeNull();
});

it("no resto do BFF o Bearer não dispensa o Origin", async () => {
  const r = await pede(geral, "POST", ["conversations"], {
    authorization: TOKEN,
    cookie: COOKIE,
  });
  expect(r.status).toBe(403);
  expect(core).not.toHaveBeenCalled();
});
