/**
 * Sair da conversa no meio da resposta e voltar (§7.1).
 *
 * Relato: "fiz uma solicitação e saí da tela, fui para rotina ou
 * calendário; quando voltei para o chat não tinha resposta, raciocínio,
 * nada". O turno terminava bem no servidor. A tela é que fechava o stream
 * ao sair, não o reabria ao voltar e ainda usava a conversa em cache.
 */

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ChatScreen } from "@/components/chat/chat-screen";
import type { StreamEvent, StreamHandlers } from "@/lib/sse";
import { lerUltimaConversa } from "@/lib/ultimo-lugar";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
}));

/** Cada stream aberto, com a mão para empurrar eventos nele. */
const abertos: { turno: string; emitir: (e: StreamEvent) => void; fechado: boolean }[] =
  [];

vi.mock("@/lib/sse", () => ({
  toolLabel: (nome: string) => nome,
  subscribeToTurn: (turno: string, h: StreamHandlers) => {
    const stream = {
      turno,
      fechado: false,
      emitir: (e: StreamEvent) => {
        h.onEvent(e);
        if (e.type === "done" || e.type === "error") h.onClose?.();
      },
    };
    abertos.push(stream);
    return () => {
      stream.fechado = true;
    };
  },
}));

const CONVERSA = "aaaaaaaa-1111-2222-3333-444444444444";
const TURNO = "dddddddd-1111-2222-3333-444444444444";

const mensagem = (role: "user" | "assistant", content: string) => ({
  id: `eeeeeeee-1111-2222-3333-${role === "user" ? "1" : "2"}44444444444`,
  role,
  content,
  provider_key: null,
  model: null,
  prompt_tokens: null,
  completion_tokens: null,
  estimated_cost_usd: null,
  created_at: "2026-12-24T20:00:00Z",
});
const PERGUNTA = mensagem("user", "organiza minha semana");
const RESPOSTA = mensagem("assistant", "Sua semana ficou assim");

/** O que o servidor responde em `/messages`, trocável no meio do teste. */
let pagina: { items: unknown[]; next_cursor: null; pending_turn_id: string | null };
let aoEnviar: (() => Promise<void>) | null;

const json = (corpo: unknown, status = 200) =>
  new Response(JSON.stringify(corpo), {
    status,
    headers: { "content-type": "application/json" },
  });

function abrir(client: QueryClient, conversationId: string | null = CONVERSA) {
  return render(
    <QueryClientProvider client={client}>
      <ChatScreen
        me={{ id: "c", timezone: "America/Sao_Paulo" } as never}
        conversationId={conversationId}
        providers={[]}
        credentials={[]}
        keySource={null}
        calendars={[]}
        accountTarget={"event" as never}
      />
    </QueryClientProvider>,
  );
}

// O cache de 30 s é o do app (`components/providers.tsx`): era ele que
// segurava a conversa sem a resposta.
const novoClient = () =>
  new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: 30_000 } } });

const vivos = () => abertos.filter((s) => !s.fechado);

beforeEach(() => {
  abertos.length = 0;
  aoEnviar = null;
  localStorage.clear();
  pagina = { items: [PERGUNTA], next_cursor: null, pending_turn_id: TURNO };
  global.fetch = vi.fn(async (entrada: RequestInfo | URL, init?: RequestInit) => {
    const url = String(entrada);
    if (url.includes("/external-changes")) {
      return json({ changes: [], conflict_count: 0, summary_text: "" });
    }
    if (url.includes("/messages") && init?.method === "POST") {
      await aoEnviar?.();
      return json({ turn_id: TURNO, message_id: PERGUNTA.id, stream_url: "" }, 202);
    }
    if (url.includes("/messages")) return json(pagina);
    if (url.includes("/plans")) return json([]);
    if (url.endsWith("/conversations") && init?.method === "POST") {
      return json({ id: CONVERSA, title: null }, 201);
    }
    return json({ items: [], next_cursor: null });
  }) as typeof fetch;
});

describe("voltar para a conversa", () => {
  it("religa na resposta em andamento e refaz passos e texto", async () => {
    abrir(novoClient());

    await waitFor(() => expect(abertos).toHaveLength(1));
    expect(abertos[0].turno).toBe(TURNO);
    expect(screen.getByText("Lendo seu pedido")).toBeTruthy();

    act(() => {
      abertos[0].emitir({ type: "tool_start", name: "get_events" });
      abertos[0].emitir({ type: "tool_end", name: "get_events", ok: true });
      abertos[0].emitir({ type: "token", delta: "Olhei sua agenda" });
    });
    expect(screen.getByText("1 consulta")).toBeTruthy();
    expect(screen.getByText("Olhei sua agenda")).toBeTruthy();
  });

  it("sair e voltar duas vezes deixa um stream só", async () => {
    const client = novoClient();
    const primeira = abrir(client);
    await waitFor(() => expect(vivos()).toHaveLength(1));
    primeira.unmount();
    expect(vivos()).toHaveLength(0);

    abrir(client);
    await waitFor(() => expect(vivos()).toHaveLength(1));
  });

  it("mostra a resposta que ficou pronta com a pessoa em outra tela", async () => {
    const client = novoClient();
    pagina = { ...pagina, pending_turn_id: null };
    const primeira = abrir(client);
    await screen.findByText(PERGUNTA.content);
    primeira.unmount();

    pagina = { ...pagina, items: [PERGUNTA, RESPOSTA] };
    abrir(client);
    expect(await screen.findByText(RESPOSTA.content)).toBeTruthy();
  });

  it("mostra o erro de um turno que falhou, uma vez só", async () => {
    abrir(novoClient());
    await waitFor(() => expect(abertos).toHaveLength(1));

    act(() =>
      abertos[0].emitir({
        type: "error",
        code: "internal_error",
        message: "Algo falhou do nosso lado.",
        retryable: true,
      }),
    );
    expect(await screen.findByText("Algo falhou do nosso lado.")).toBeTruthy();
    // O servidor segue apontando o turno: a pergunta continua sem resposta.
    await act(() => new Promise((ok) => setTimeout(ok, 50)));
    expect(abertos).toHaveLength(1);
  });
});

describe("enviar", () => {
  async function escreverEEnviar(texto: string) {
    const campo = screen.getByRole("textbox", { name: /mensagem/i });
    fireEvent.change(campo, { target: { value: texto } });
    fireEvent.keyDown(campo, { key: "Enter" });
  }

  it("abre um stream só, embora a conversa também aponte o turno", async () => {
    pagina = { items: [], next_cursor: null, pending_turn_id: null };
    abrir(novoClient());
    aoEnviar = async () => {
      pagina = { items: [PERGUNTA], next_cursor: null, pending_turn_id: TURNO };
    };
    await escreverEEnviar(PERGUNTA.content);

    await waitFor(() => expect(abertos).toHaveLength(1));
    await act(() => new Promise((ok) => setTimeout(ok, 50)));
    expect(abertos).toHaveLength(1);
  });

  it("na conversa nova, sair logo depois ainda volta para ela", async () => {
    pagina = { items: [], next_cursor: null, pending_turn_id: null };
    let soltar = () => {};
    aoEnviar = () => new Promise((ok) => (soltar = ok));
    const tela = abrir(novoClient(), null);
    await escreverEEnviar(PERGUNTA.content);
    await waitFor(() =>
      expect(
        vi
          .mocked(global.fetch)
          .mock.calls.some(
            ([u, i]) => /messages$/.test(String(u)) && i?.method === "POST",
          ),
      ).toBe(true),
    );

    tela.unmount();
    soltar();
    await waitFor(() => expect(lerUltimaConversa()).toBe(CONVERSA));
    // E o stream não abre sem ninguém para fechá-lo.
    await new Promise((ok) => setTimeout(ok, 50));
    expect(vivos()).toHaveLength(0);
  });
});
