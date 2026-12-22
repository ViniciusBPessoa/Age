/**
 * A paleta de busca: abrir, encontrar, escolher, e o que ela diz quando
 * não acha ou quando a busca falha.
 */

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { Busca } from "@/components/busca/busca";
import { abrirBusca } from "@/lib/busca";

const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));

let respostas: Record<string, unknown>;

beforeEach(() => {
  push.mockClear();
  respostas = {
    "/api/calendar/events/search": {
      events: [
        {
          id: "ev-1",
          title: "Prova de Cálculo II",
          start: "2026-10-20T13:00:00Z",
          end: "2026-10-20T15:00:00Z",
          all_day: false,
          flexibility: "fixed",
        },
      ],
    },
    "/api/tasks": [
      { id: "t-1", title: "Lista de cálculo", status: "done", due_date: null },
      { id: "t-2", title: "Resumo de cálculo", status: "open", due_date: "2026-10-18" },
      { id: "t-3", title: "Pagar IPVA", status: "open", due_date: null },
    ],
    "/api/conversations": {
      items: [
        {
          id: "c-1",
          title: "Plano de cálculo",
          created_at: "2026-10-01T12:00:00Z",
          last_message_at: null,
        },
      ],
    },
  };
  globalThis.fetch = vi.fn((url: RequestInfo | URL) => {
    const corpo = respostas[String(url).split("?")[0]];
    return Promise.resolve(
      corpo === undefined
        ? new Response("{}", { status: 500 })
        : new Response(JSON.stringify(corpo)),
    );
  }) as typeof fetch;
});

function montar() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <Busca timezone="America/Sao_Paulo" />
    </QueryClientProvider>,
  );
}

const campo = () => screen.getByRole("combobox");
const opcoes = () => screen.getAllByRole("option").map((o) => o.textContent);

async function procurar(termo: string) {
  montar();
  act(() => abrirBusca());
  fireEvent.change(campo(), { target: { value: termo } });
  await waitFor(() => expect(screen.queryByText("Procurando…")).toBeNull());
}

describe("abrir e fechar", () => {
  it("Ctrl+K abre em qualquer lugar e fecha de novo", () => {
    montar();
    expect(screen.queryByRole("combobox")).toBeNull();
    fireEvent.keyDown(window, { key: "k", ctrlKey: true });
    expect(campo()).toBeTruthy();
    fireEvent.keyDown(window, { key: "k", ctrlKey: true });
    expect(screen.queryByRole("combobox")).toBeNull();
  });

  it("não abre por cima de um formulário aberto", () => {
    montar();
    const outro = document.createElement("dialog");
    document.body.append(outro);
    outro.showModal();
    fireEvent.keyDown(window, { key: "k", ctrlKey: true });
    expect(screen.queryByRole("combobox")).toBeNull();
    outro.remove();
  });

  it("vazia, oferece as ações", () => {
    montar();
    act(() => abrirBusca());
    expect(opcoes()).toContain("Novo compromisso");
    expect(globalThis.fetch).not.toHaveBeenCalled();
  });
});

describe("encontrar", () => {
  it("traz compromisso, tarefa e conversa, com as abertas primeiro", async () => {
    await procurar("calculo");
    expect(opcoes()).toEqual([
      expect.stringMatching(/^Prova de Cálculo IIter 20\/10, 10:00/),
      "Resumo de cálculoaté 18/10",
      "Lista de cálculoconcluída",
      expect.stringMatching(/^Plano de cálculo/),
    ]);
  });

  it("setas e Enter abrem o item marcado, no dia dele", async () => {
    await procurar("calculo");
    expect(campo().getAttribute("aria-activedescendant")).toBe(
      screen.getAllByRole("option")[0].id,
    );
    fireEvent.keyDown(campo(), { key: "Enter" });
    expect(push).toHaveBeenCalledWith("/calendar?dia=2026-10-20&evento=ev-1");
    expect(screen.queryByRole("combobox")).toBeNull();
  });

  it("a seta para cima no primeiro vai para o último", async () => {
    await procurar("calculo");
    fireEvent.keyDown(campo(), { key: "ArrowUp" });
    fireEvent.keyDown(campo(), { key: "Enter" });
    expect(push).toHaveBeenCalledWith("/chat/c-1");
  });

  it("toque abre a tarefa", async () => {
    await procurar("resumo");
    fireEvent.click(screen.getByRole("option", { name: /Resumo/ }));
    expect(push).toHaveBeenCalledWith("/tasks?tarefa=t-2");
  });
});

describe("não encontrar", () => {
  it("diz que não achou e onde procurou", async () => {
    respostas["/api/calendar/events/search"] = { events: [] };
    respostas["/api/conversations"] = { items: [] };
    await procurar("xilofone");
    expect(await screen.findByText("Nada com “xilofone”.")).toBeTruthy();
  });

  it("falha numa fonte não esconde as outras e dá para tentar de novo", async () => {
    delete respostas["/api/conversations"];
    await procurar("calculo");
    expect(
      await screen.findByText("Não consegui procurar em suas conversas."),
    ).toBeTruthy();
    expect(opcoes()).toHaveLength(3);
    respostas["/api/conversations"] = { items: [] };
    fireEvent.click(screen.getByRole("button", { name: "Tentar de novo" }));
    await waitFor(() =>
      expect(screen.queryByText("Não consegui procurar em suas conversas.")).toBeNull(),
    );
  });
});

describe("marcar por frase", () => {
  it("“dentista 03/01/2030 15h” abre o formulário preenchido, em primeiro", async () => {
    await procurar("dentista 03/01/2030 15h");
    expect(opcoes()[0]).toBe("Dentista03/01/2030, 15:00");
    fireEvent.keyDown(campo(), { key: "Enter" });
    expect(push).toHaveBeenCalledWith(
      "/calendar?novo=1&frase=dentista%2003%2F01%2F2030%2015h",
    );
  });
});
