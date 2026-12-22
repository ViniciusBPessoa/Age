/**
 * O Age instalado no celular.
 *
 * A regra que importa é a do service worker: nada de `/api` nem de página
 * da pessoa vai para o cache. O teste roda o `sw.js` de verdade, com um
 * cache falso, e olha o que ficou lá dentro.
 */

import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { runInNewContext } from "node:vm";

import { describe, expect, it, vi } from "vitest";

import { config } from "@/middleware";

const PUBLIC = join(__dirname, "..", "public");
const manifesto = JSON.parse(
  readFileSync(join(PUBLIC, "manifest.webmanifest"), "utf8"),
);

function ligarSw(rede: () => Promise<Response>) {
  const guardado = new Map<string, Response>();
  const ouvintes: Record<string, (e: unknown) => void> = {};
  const cache = {
    add: (r: Request) => {
      guardado.set(new URL(r.url).pathname, new Response("sem internet"));
      return Promise.resolve();
    },
    put: (r: Request, resposta: Response) => {
      guardado.set(new URL(r.url).pathname, resposta);
      return Promise.resolve();
    },
  };
  const velhos = new Set(["age-antigo"]);
  runInNewContext(readFileSync(join(PUBLIC, "sw.js"), "utf8"), {
    self: {
      addEventListener: (nome: string, fn: (e: unknown) => void) => {
        ouvintes[nome] = fn;
      },
      skipWaiting: vi.fn(),
      clients: { claim: vi.fn() },
    },
    caches: {
      open: () => Promise.resolve(cache),
      keys: () => Promise.resolve([...velhos]),
      delete: (n: string) => Promise.resolve(velhos.delete(n)),
      match: (caminho: string) => Promise.resolve(guardado.get(caminho)),
    },
    fetch: rede,
    Response,
    Request: class extends Request {
      constructor(url: string, init?: RequestInit) {
        super(new URL(url, "http://localhost"), init);
      }
    },
  });
  const esperar = async (nome: string) => {
    let promessa: Promise<unknown> | undefined;
    ouvintes[nome]({ waitUntil: (p: Promise<unknown>) => (promessa = p) });
    await promessa;
  };
  const pedir = async (url: string, mode: string) => {
    let resposta: Promise<Response> | undefined;
    ouvintes.fetch({
      request: { url: `http://localhost${url}`, mode, method: "GET" },
      respondWith: (r: Promise<Response>) => (resposta = r),
    });
    return resposta;
  };
  return { guardado, velhos, esperar, pedir };
}

describe("service worker", () => {
  it("depois de usar o app, só a página de sem internet está guardada", async () => {
    const sw = ligarSw(() => Promise.resolve(new Response("agenda da pessoa")));
    await sw.esperar("install");
    await sw.pedir("/calendar", "navigate");
    await sw.pedir("/api/calendar/events", "cors");
    await sw.pedir("/api/turns/1/stream", "cors");
    await sw.pedir("/chat/123", "navigate");
    expect([...sw.guardado.keys()]).toEqual(["/offline.html"]);
  });

  it("não se mete em /api nem em arquivo: vão direto para a rede", async () => {
    const rede = vi.fn();
    const sw = ligarSw(rede);
    for (const url of ["/api/tasks", "/api/turns/1/stream", "/_next/static/a.js"])
      expect(await sw.pedir(url, "cors")).toBeUndefined();
    expect(rede).not.toHaveBeenCalled();
  });

  it("sem internet mostra a página própria; com internet, a do servidor", async () => {
    let fora = false;
    const sw = ligarSw(() =>
      fora
        ? Promise.reject(new TypeError("rede"))
        : Promise.resolve(new Response("ok")),
    );
    await sw.esperar("install");
    expect(await (await sw.pedir("/chat", "navigate"))?.text()).toBe("ok");
    fora = true;
    expect(await (await sw.pedir("/chat", "navigate"))?.text()).toBe("sem internet");
  });

  it("a versão nova apaga o cache da anterior", async () => {
    const sw = ligarSw(() => Promise.resolve(new Response()));
    await sw.esperar("activate");
    expect(sw.velhos.size).toBe(0);
  });
});

describe("manifesto", () => {
  it("tem o que o navegador exige para instalar", () => {
    expect(manifesto).toMatchObject({
      name: "Age",
      display: "standalone",
      start_url: "/",
    });
    const tamanhos = manifesto.icons.map((i: { sizes: string }) => i.sizes);
    expect(tamanhos).toEqual(expect.arrayContaining(["192x192", "512x512"]));
    for (const { src, sizes } of manifesto.icons as { src: string; sizes: string }[]) {
      expect(existsSync(join(PUBLIC, src))).toBe(true);
      // Largura no cabeçalho do PNG.
      const largura = readFileSync(join(PUBLIC, src)).readUInt32BE(16);
      expect(`${largura}x${largura}`).toBe(sizes);
    }
  });
});

describe("o middleware", () => {
  const passa = (caminho: string) => new RegExp(`^${config.matcher[0]}$`).test(caminho);

  it("pula os arquivos do app instalado", () => {
    for (const c of [
      "/sw.js",
      "/manifest.webmanifest",
      "/offline.html",
      "/icones/a.png",
    ])
      expect(passa(c)).toBe(false);
  });

  it("não deixa página sem CSP por ter nome parecido", () => {
    for (const c of ["/sw.js.html", "/offline.htmlx", "/chat", "/"])
      expect(passa(c)).toBe(true);
  });
});
