/**
 * Instalar o Age no celular ou no computador.
 *
 * O navegador oferece a instalação uma vez, cedo, e a pessoa só chega em
 * Configurações depois: o convite fica guardado aqui até ela pedir. O
 * aviso do próprio navegador é silenciado; o Age não interrompe ninguém.
 */

"use client";

import { useEffect, useSyncExternalStore } from "react";

interface ConviteDeInstalacao extends Event {
  prompt: () => Promise<{ outcome: "accepted" | "dismissed" }>;
}

let convite: ConviteDeInstalacao | null = null;
const ouvintes = new Set<() => void>();

function guardar(novo: ConviteDeInstalacao | null): void {
  convite = novo;
  ouvintes.forEach((avisar) => avisar());
}

/** Liga o service worker e escuta o convite. Uma vez, na raiz do app. */
export function useAppInstalavel(): void {
  useEffect(() => {
    const aoConvidar = (e: Event) => {
      e.preventDefault();
      guardar(e as ConviteDeInstalacao);
    };
    const aoInstalar = () => guardar(null);
    globalThis.addEventListener("beforeinstallprompt", aoConvidar);
    globalThis.addEventListener("appinstalled", aoInstalar);
    // Em desenvolvimento ele só atrapalharia o recarregamento.
    if (process.env.NODE_ENV === "production" && "serviceWorker" in navigator) {
      // Sem HTTPS confiável o navegador recusa, e o Age funciona igual.
      navigator.serviceWorker.register("/sw.js").catch(() => undefined);
    }
    return () => {
      globalThis.removeEventListener("beforeinstallprompt", aoConvidar);
      globalThis.removeEventListener("appinstalled", aoInstalar);
    };
  }, []);
}

/** O convite do navegador, ou `null` se ele não ofereceu (ou já instalou). */
export function useConvite(): (() => Promise<void>) | null {
  const atual = useSyncExternalStore(
    (avisar) => {
      ouvintes.add(avisar);
      return () => ouvintes.delete(avisar);
    },
    () => convite,
    () => null,
  );
  if (!atual) return null;
  return async () => {
    await atual.prompt();
    // O navegador só aceita usar cada convite uma vez.
    guardar(null);
  };
}
