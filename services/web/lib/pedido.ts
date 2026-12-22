/**
 * O que outra tela pediu para abrir, vindo no endereço.
 *
 * A paleta de busca leva a `/calendar?evento=…` ou `/tasks?nova=1`. A
 * página lê o pedido no servidor e entrega à tela; a tela atende uma vez
 * e limpa o endereço, para recarregar ou voltar não abrir tudo de novo.
 */

"use client";

import { useEffect, useRef } from "react";

export function usePedido<T extends object>(
  pedido: T | undefined,
  atender: (pedido: T) => void,
): void {
  const ultimo = useRef(atender);
  ultimo.current = atender;
  useEffect(() => {
    if (!pedido) return;
    ultimo.current(pedido);
    globalThis.history.replaceState(null, "", globalThis.location.pathname);
  }, [pedido]);
}
