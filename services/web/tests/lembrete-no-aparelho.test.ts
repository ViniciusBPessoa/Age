/**
 * O lembrete chegando no aparelho: roda o `sw.js` de verdade (§5.12).
 *
 * O conteúdo vem de fora do navegador. O que se confere é que ele sempre
 * aparece, e que tocar nunca leva a pessoa para outro site.
 */

import { readFileSync } from "node:fs";
import { join } from "node:path";
import { runInNewContext } from "node:vm";

import { describe, expect, it, vi } from "vitest";

import { nomeDoAparelho } from "@/lib/push";

const ORIGEM = "https://age.localhost";

function aparelho(abertas: { focus: () => void; navigate: () => unknown }[] = []) {
  const ouvintes: Record<string, (e: unknown) => void> = {};
  const mostrar = vi.fn((..._args: unknown[]) => Promise.resolve());
  const abrir = vi.fn((_url: string) => Promise.resolve());
  runInNewContext(readFileSync(join(__dirname, "..", "public", "sw.js"), "utf8"), {
    URL,
    self: {
      addEventListener: (nome: string, fn: (e: unknown) => void) => {
        ouvintes[nome] = fn;
      },
      location: { origin: ORIGEM },
      registration: { showNotification: mostrar },
      clients: { matchAll: () => Promise.resolve(abertas), openWindow: abrir },
    },
    caches: {},
  });
  const manda = async (nome: string, evento: object) => {
    let promessa: Promise<unknown> | undefined;
    ouvintes[nome]({
      ...evento,
      waitUntil: (p: Promise<unknown>) => (promessa = p),
    });
    await promessa;
  };
  const toca = (url?: string) =>
    manda("notificationclick", { notification: { close: vi.fn(), data: { url } } });
  return { mostrar, abrir, manda, toca };
}

describe("lembrete no aparelho", () => {
  it("mostra o que chegou, com a tela para abrir", async () => {
    const a = aparelho();
    const aviso = { title: "Dentista", body: "14:00, em 10 min", tag: "e1", url: "/x" };
    await a.manda("push", { data: { json: () => aviso } });
    expect(a.mostrar).toHaveBeenCalledWith(
      "Dentista",
      expect.objectContaining({ body: "14:00, em 10 min", tag: "e1" }),
    );
  });

  it("mostra alguma coisa mesmo sem conteúdo legível", async () => {
    const a = aparelho();
    const ilegivel = () => {
      throw new SyntaxError("não é JSON");
    };
    await a.manda("push", { data: { json: ilegivel } });
    await a.manda("push", { data: null });
    expect(a.mostrar.mock.calls.map(([titulo]) => titulo)).toEqual(["Age", "Age"]);
  });

  it("tocar abre o compromisso", async () => {
    const a = aparelho();
    await a.toca("/calendar?evento=e1");
    expect(a.abrir).toHaveBeenCalledWith(`${ORIGEM}/calendar?evento=e1`);
  });

  it("com o Age aberto, usa a aba que já existe", async () => {
    const aba = { focus: vi.fn(), navigate: vi.fn(() => Promise.resolve()) };
    const a = aparelho([aba]);
    await a.toca("/calendar?evento=e1");
    expect(aba.navigate).toHaveBeenCalledWith(`${ORIGEM}/calendar?evento=e1`);
    expect(a.abrir).not.toHaveBeenCalled();
  });

  it.each(["https://golpe.com/x", "//golpe.com", "javascript:alert(1)"])(
    "não sai do Age: %s",
    async (url) => {
      const a = aparelho();
      await a.toca(url);
      expect(a.abrir).toHaveBeenCalledWith(ORIGEM);
    },
  );
});

it.each([
  [
    "Mozilla/5.0 (Linux; Android 14) Chrome/130.0 Mobile Safari/537",
    "Chrome no Android",
  ],
  [
    "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0) Version/18.0 Safari/604",
    "Safari no iPhone",
  ],
  [
    "Mozilla/5.0 (Windows NT 10.0) Chrome/130.0 Safari/537 Edg/130.0",
    "Edge no Windows",
  ],
  ["curl/8", "Navegador"],
])("dá nome ao aparelho", (ua, nome) => expect(nomeDoAparelho(ua)).toBe(nome));
