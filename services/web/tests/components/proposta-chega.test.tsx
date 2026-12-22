/**
 * O aviso de proposta nova para de procurar quando ela chega.
 *
 * Procurava numa chave de cache que não existe mais: nunca achava, e
 * repetia a busca oito vezes, por 14 segundos, a cada proposta.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { useTurno } from "@/components/chat/use-turno";
import type { StreamEvent } from "@/lib/sse";

const { emitir } = vi.hoisted(() => ({
  emitir: { atual: (_: unknown): void => {} },
}));

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
}));
vi.mock("@/lib/sse", () => ({
  subscribeToTurn: (_: string, h: { onEvent: (e: StreamEvent) => void }) => {
    emitir.atual = h.onEvent as (e: unknown) => void;
    return () => {};
  },
  toolLabel: (nome: string) => nome,
}));

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe("proposta nova", () => {
  it("uma busca basta quando a proposta já está lá", async () => {
    // Conversa nova: o id só existe depois do primeiro envio.
    const conversa = "aaaaaaaa-1111-2222-3333-444444444444";
    global.fetch = vi.fn(async (entrada: RequestInfo | URL) =>
      Response.json(
        String(entrada).endsWith("/conversations")
          ? { id: conversa }
          : { turn_id: "bbbbbbbb-1111-2222-3333-444444444444" },
      ),
    ) as typeof fetch;
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    client.setQueryData(
      ["plan", "propostos"],
      [{ id: "p", conversation_id: conversa }],
    );

    const { result } = renderHook(
      () => useTurno({ conversationId: null, aoEnviar: () => {} }),
      {
        wrapper: ({ children }: { children: ReactNode }) => (
          <QueryClientProvider client={client}>{children}</QueryClientProvider>
        ),
      },
    );
    await act(() => result.current.send("organiza minha semana"));

    vi.useFakeTimers();
    const buscas = vi.spyOn(client, "invalidateQueries");
    await act(async () => {
      emitir.atual({ type: "plan" });
      await vi.advanceTimersByTimeAsync(20_000);
    });
    expect(buscas).toHaveBeenCalledTimes(1);
  });
});
