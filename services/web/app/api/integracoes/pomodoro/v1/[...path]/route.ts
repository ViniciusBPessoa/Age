/**
 * A porta do aplicativo Pomodoro (ARQUITETURA.md §7.4).
 *
 * É separada do repasse geral porque a regra de quem entra é a oposta:
 *
 * - aqui só vale `Authorization: Bearer`, e o cookie é ignorado. Sem
 *   cookie não há CSRF, então não há o que a checagem de `Origin`
 *   protegeria, e o aplicativo não manda `Origin`;
 * - no resto do BFF só vale o cookie, e o `Authorization` do cliente nunca
 *   atravessa (`CABECALHOS_PERMITIDOS`).
 *
 * Quem confere o token é o core-api. Só passam os três caminhos do
 * contrato, e nada volta além do corpo, do status e do `Retry-After`.
 */

import { type NextRequest } from "next/server";

import {
  cabecalhosParaRepasse,
  destinoSeguro,
  ipDoCliente,
  lerCorpoLimitado,
  proxiesConfiaveis,
  traceSeguro,
} from "@/lib/bff-seguranca";
import { CORE_API_URL } from "@/lib/session";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const RAIZ = "/api/integracoes/pomodoro/v1/";
const CORPO_MAXIMO = 16 * 1024;
const BEARER = /^Bearer [\w.-]{1,200}$/i;
const DEVOLVIDOS = ["content-type", "retry-after", "www-authenticate"];

const ROTAS: Record<string, RegExp> = {
  GET: /^itens$/,
  PUT: /^focos\/[^/]+$/,
  DELETE: /^focos\/[^/]+$/,
  POST: /^itens\/[^/]+\/[^/]+\/concluir$/,
};

type Ctx = { params: Promise<{ path: string[] }> };

async function repassar(req: NextRequest, ctx: Ctx): Promise<Response> {
  const { path } = await ctx.params;
  const trace = traceSeguro(req.headers.get("x-trace-id"));
  // O mesmo formato de erro do core-api: o aplicativo lê um só.
  const erro = (status: number, code: string, message: string) =>
    Response.json(
      { detail: { error: { code, message } } },
      { status, headers: { "x-trace-id": trace } },
    );

  const destino = destinoSeguro(path, CORE_API_URL, RAIZ);
  if (destino === null || !ROTAS[req.method]?.test(path.join("/"))) {
    return erro(404, "not_found", "Rota não encontrada.");
  }
  const token = req.headers.get("authorization") ?? "";
  if (!BEARER.test(token)) {
    return erro(401, "invalid_token", "Token inválido ou revogado.");
  }
  destino.search = req.nextUrl.search;

  const body =
    req.method === "GET" ? undefined : await lerCorpoLimitado(req, CORPO_MAXIMO);
  if (body === null) return erro(413, "payload_too_large", "Conteúdo grande demais.");

  const headers = cabecalhosParaRepasse(req.headers);
  headers.set("Authorization", token);
  headers.set("x-trace-id", trace);
  const ip = ipDoCliente(req.headers.get("x-forwarded-for"), proxiesConfiaveis());
  if (ip) headers.set("X-Forwarded-For", ip);

  let resposta: Response;
  try {
    resposta = await fetch(destino, {
      method: req.method,
      headers,
      body,
      cache: "no-store",
      redirect: "manual",
    });
  } catch {
    return erro(503, "upstream_unavailable", "O Age está indisponível. Tente de novo.");
  }

  const saida = new Headers({ "x-trace-id": trace, "Cache-Control": "no-store" });
  for (const nome of DEVOLVIDOS) {
    const valor = resposta.headers.get(nome);
    if (valor) saida.set(nome, valor);
  }
  return new Response(resposta.body, { status: resposta.status, headers: saida });
}

export const GET = repassar;
export const PUT = repassar;
export const DELETE = repassar;
export const POST = repassar;

/** Sem isto, o Next atenderia HEAD com o `GET`. */
export function HEAD(): Response {
  return new Response(null, {
    status: 405,
    headers: { Allow: "GET, PUT, POST, DELETE" },
  });
}
