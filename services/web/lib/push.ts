/**
 * Inscrever este aparelho para receber lembretes (§5.12).
 *
 * A permissão só é pedida depois de um toque da pessoa, e a inscrição é
 * sempre refeita: um endereço que sobrou de outra conta neste navegador
 * continuaria recebendo os avisos dela.
 */

"use client";

import type { Reminders } from "@/lib/types";

export type Suporte =
  | "ok"
  /** iPhone e iPad: só depois de adicionar à Tela de Início. */
  | "instale"
  /** Sem HTTPS confiável, ou navegador sem o recurso. */
  | "nao";

export function suporteAPush(): Suporte {
  if ("serviceWorker" in navigator && "PushManager" in globalThis) return "ok";
  const ios =
    /iPhone|iPad|iPod/.test(navigator.userAgent) ||
    // O iPad se apresenta como Mac, mas tem toque.
    (/Macintosh/.test(navigator.userAgent) && navigator.maxTouchPoints > 1);
  return ios ? "instale" : "nao";
}

export class PermissaoNegada extends Error {}

function bytes(base64url: string): Uint8Array<ArrayBuffer> {
  const cheio = base64url.replace(/-/g, "+").replace(/_/g, "/");
  return Uint8Array.from(atob(cheio), (c) => c.charCodeAt(0));
}

function texto(chave: ArrayBuffer | null): string {
  return btoa(String.fromCharCode(...new Uint8Array(chave ?? new ArrayBuffer(0))))
    .replace(/\+/g, "-")
    .replace(/\//g, "_")
    .replace(/=+$/, "");
}

/** "Chrome no Android", para a pessoa se achar na lista. */
export function nomeDoAparelho(ua: string = navigator.userAgent): string {
  const navegador = /Edg\//.test(ua)
    ? "Edge"
    : /OPR\//.test(ua)
      ? "Opera"
      : /Firefox|FxiOS/.test(ua)
        ? "Firefox"
        : /Chrome|CriOS/.test(ua)
          ? "Chrome"
          : /Safari/.test(ua)
            ? "Safari"
            : "Navegador";
  const sistema = /Android/.test(ua)
    ? "Android"
    : /iPhone/.test(ua)
      ? "iPhone"
      : /iPad/.test(ua)
        ? "iPad"
        : /Windows/.test(ua)
          ? "Windows"
          : /Macintosh/.test(ua)
            ? "Mac"
            : /Linux/.test(ua)
              ? "Linux"
              : null;
  return sistema ? `${navegador} no ${sistema}` : navegador;
}

async function registro(): Promise<ServiceWorkerRegistration> {
  // `ready` nunca responde se o registro falhou (certificado não confiável).
  const achado = await navigator.serviceWorker.getRegistration("/");
  if (!achado) throw new Error("service worker ausente");
  return navigator.serviceWorker.ready;
}

export interface Inscricao {
  endpoint: string;
  p256dh: string;
  auth: string;
  label: string;
}

export async function inscrever(chavePublica: string): Promise<Inscricao> {
  if ((await Notification.requestPermission()) !== "granted") {
    throw new PermissaoNegada();
  }
  const sw = await registro();
  await (await sw.pushManager.getSubscription())?.unsubscribe();
  const nova = await sw.pushManager.subscribe({
    userVisibleOnly: true,
    applicationServerKey: bytes(chavePublica),
  });
  return {
    endpoint: nova.endpoint,
    p256dh: texto(nova.getKey("p256dh")),
    auth: texto(nova.getKey("auth")),
    label: nomeDoAparelho(),
  };
}

/** O deste aparelho na lista do servidor, se ele recebe. */
export async function esteAparelho(
  lista: Reminders["devices"],
): Promise<Reminders["devices"][number] | null> {
  if (suporteAPush() !== "ok" || Notification.permission !== "granted") return null;
  const sw = await navigator.serviceWorker.getRegistration("/");
  const atual = await sw?.pushManager.getSubscription();
  if (!atual) return null;
  const resumo = await crypto.subtle.digest(
    "SHA-256",
    new TextEncoder().encode(atual.endpoint),
  );
  const marca = Array.from(new Uint8Array(resumo), (b) =>
    b.toString(16).padStart(2, "0"),
  ).join("");
  return lista.find((d) => d.endpoint_hash === marca) ?? null;
}

export async function desinscrever(): Promise<void> {
  const sw = await navigator.serviceWorker.getRegistration("/");
  await (await sw?.pushManager.getSubscription())?.unsubscribe();
}
