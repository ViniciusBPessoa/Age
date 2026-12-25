/** Google Agenda na tela: conectar, avisar do que falhou e não mexer no que é de fora. */

import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode, type ReactNode } from "react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { AvisoDoGoogle } from "@/components/calendar/aviso-do-google";
import { DetalhesDoEvento } from "@/components/calendar/detalhes-do-evento";
import { GoogleSection } from "@/components/settings/google";
import { VoltaDoGoogle } from "@/components/settings/volta-do-google";
import { RequestFailed, api } from "@/lib/api-client";
import { ocupa } from "@/lib/ocupa";
import type { AgeEvent, GoogleConnection, GoogleConnections } from "@/lib/types";

const TZ = "America/Sao_Paulo";
const CONEXAO: GoogleConnection = {
  id: "c1",
  provider: "google",
  account: "pessoa@exemplo.com",
  status: "active",
  last_synced_at: "2026-12-25T12:00:00Z",
  calendars: [
    {
      id: "a1",
      name: "Pessoal",
      color: null,
      read: true,
      titles: false,
      shared: false,
    },
    { id: "a2", name: "Turma", color: null, read: false, titles: false, shared: true },
  ],
  mirror: { enabled: false, needs_consent: true, paused: null },
};
const dados = (...connections: GoogleConnection[]): GoogleConnections => ({
  available: true,
  connections,
});
const mostra = (tela: ReactNode) =>
  render(
    <QueryClientProvider
      client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
    >
      {tela}
    </QueryClientProvider>,
  );
const secao = (d: GoogleConnections) => {
  vi.spyOn(api, "get").mockResolvedValue(d);
  mostra(<GoogleSection timezone={TZ} />);
};

let ida: ReturnType<typeof vi.fn>;
let volta: ReturnType<typeof vi.fn>;
let endereco: Record<string, unknown>;
beforeEach(() => {
  vi.restoreAllMocks();
  ida = vi.fn();
  volta = vi.fn();
  endereco = { pathname: "/oauth/callback/google", search: "" };
  vi.stubGlobal("location", { ...endereco, assign: ida, replace: volta });
});
afterEach(() => vi.unstubAllGlobals());

it("sem configuração, explica em vez de mostrar um botão morto", async () => {
  secao({ available: false, connections: [] });
  await screen.findByText(/COMO-RODAR/);
  expect(screen.queryByRole("button")).toBeNull();
});

it("conectar leva ao Google, e a nenhum outro lugar", async () => {
  const post = vi
    .spyOn(api, "post")
    .mockResolvedValueOnce({ url: "https://mau.exemplo/accounts.google.com/" })
    .mockResolvedValueOnce({ url: "https://accounts.google.com/o/oauth2?x=1" });
  secao(dados());
  fireEvent.click(await screen.findByRole("button", { name: "Conectar o Google" }));
  await screen.findByRole("alert");
  expect(ida).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Conectar o Google" }));
  await waitFor(() =>
    expect(ida).toHaveBeenCalledWith("https://accounts.google.com/o/oauth2?x=1"),
  );
  expect(post).toHaveBeenLastCalledWith("/calendar/connect/google/start", {
    mirror: false,
  });
});

it("títulos só se liberam em agenda que está sendo lida", async () => {
  const patch = vi.spyOn(api, "patch").mockResolvedValue(dados(CONEXAO));
  secao(dados(CONEXAO));
  const turma = (await screen.findByLabelText(
    "Assistente vê os títulos de Turma",
  )) as HTMLInputElement;
  expect(turma.disabled).toBe(true);
  fireEvent.click(screen.getByLabelText("Assistente vê os títulos de Pessoal"));
  await waitFor(() =>
    expect(patch).toHaveBeenCalledWith("/calendar/external/a1", { titles: true }),
  );
});

it("espelhar sem permissão volta ao Google; com ela, liga na hora", async () => {
  vi.spyOn(api, "post").mockResolvedValue({ url: "https://accounts.google.com/y" });
  const put = vi.spyOn(api, "put");
  secao(dados(CONEXAO));
  fireEvent.click(await screen.findByLabelText("Mostrar no Google o que está no Age"));
  await waitFor(() => expect(ida).toHaveBeenCalled());
  expect(put).not.toHaveBeenCalled();
});

it("conexão vencida pede para reconectar, e parada diz o que houve", async () => {
  secao(
    dados({
      ...CONEXAO,
      status: "expired",
      mirror: { enabled: true, needs_consent: false, paused: "many_deleted" },
    }),
  );
  await screen.findByRole("button", { name: "Reconectar" });
  expect(screen.queryByRole("button", { name: "Ler agora" })).toBeNull();
  screen.getByText(/aqui nada foi apagado/);
  const put = vi.spyOn(api, "put").mockResolvedValue(dados(CONEXAO));
  fireEvent.click(screen.getByRole("button", { name: "Pôr de volta" }));
  await waitFor(() =>
    expect(put).toHaveBeenCalledWith("/calendar/connections/c1/mirror", {
      enabled: true,
    }),
  );
});

it("desconectar pergunta antes, e só tira a agenda do Google se marcado", async () => {
  const del = vi.spyOn(api, "del").mockResolvedValue(undefined);
  secao(
    dados({
      ...CONEXAO,
      mirror: { enabled: true, needs_consent: false, paused: null },
    }),
  );
  fireEvent.click(await screen.findByRole("button", { name: "Desconectar" }));
  expect(del).not.toHaveBeenCalled();
  const caixa = document.querySelector("dialog")!;
  fireEvent.click(
    within(caixa).getByLabelText("Apagar também a agenda “Age” do Google"),
  );
  fireEvent.click(within(caixa).getByText("Desconectar", { selector: "button" }));
  await waitFor(() =>
    expect(del).toHaveBeenCalledWith("/calendar/connections/c1?remove_calendar=true"),
  );
});

// ---------------------------------------------------------------
it("a volta envia o pedido uma vez só e tira o código do endereço", async () => {
  const limpar = vi.spyOn(globalThis.history, "replaceState");
  vi.stubGlobal("location", {
    ...endereco,
    search: "?state=s&code=c",
    replace: volta,
  });
  const post = vi.spyOn(api, "post").mockResolvedValue(dados(CONEXAO));
  render(
    <StrictMode>
      <VoltaDoGoogle />
    </StrictMode>,
  );
  await waitFor(() => expect(volta).toHaveBeenCalledWith("/settings#google"));
  expect(post).toHaveBeenCalledTimes(1);
  expect(limpar).toHaveBeenCalledWith(null, "", "/oauth/callback/google");
  expect(limpar.mock.invocationCallOrder[0]).toBeLessThan(
    post.mock.invocationCallOrder[0]!,
  );
});

it("a volta sem permissão não chama o servidor", async () => {
  vi.stubGlobal("location", { ...endereco, search: "?error=access_denied" });
  const post = vi.spyOn(api, "post");
  render(<VoltaDoGoogle />);
  expect((await screen.findByRole("alert")).textContent).toMatch(/não deu a permissão/);
  expect(post).not.toHaveBeenCalled();
});

it("a volta com pedido vencido mostra a frase do servidor", async () => {
  vi.stubGlobal("location", { ...endereco, search: "?state=s&code=c" });
  vi.spyOn(api, "post").mockRejectedValue(
    new RequestFailed(400, "invalid_state", "Este pedido venceu."),
  );
  render(<VoltaDoGoogle />);
  expect((await screen.findByRole("alert")).textContent).toBe("Este pedido venceu.");
});

// ---------------------------------------------------------------
it("a agenda avisa quando o período não foi lido, e cala quando está em dia", async () => {
  vi.spyOn(api, "get").mockResolvedValue(dados(CONEXAO));
  const { unmount } = mostra(<AvisoDoGoogle lido={false} />);
  await screen.findByText(/ainda não foi lido/);
  unmount();
  const { container } = mostra(<AvisoDoGoogle lido />);
  await waitFor(() => expect(api.get).toHaveBeenCalledTimes(2));
  expect(container.textContent).toBe("");
});

const DE_FORA: AgeEvent = {
  id: "x",
  calendar_id: "g",
  title: "Reunião",
  start: "2026-12-26T14:00:00Z",
  end: "2026-12-26T15:00:00Z",
  all_day: false,
  description: null,
  location: null,
  recurrence: null,
  flexibility: "fixed",
  created_by_age: false,
  etag: null,
  color: null,
  series_id: null,
  external: {
    provider: "google",
    calendar: "Pessoal",
    busy: true,
    link: "https://www.google.com/calendar/event?eid=1",
  },
};

it("compromisso do Google mostra de onde veio e não oferece edição", () => {
  const nada = vi.fn();
  render(
    <DetalhesDoEvento
      evento={DE_FORA}
      timezone={TZ}
      ocupado={false}
      onEditar={nada}
      onDuplicar={nada}
      onApagar={nada}
      onCor={nada}
      onFlex={nada}
    />,
  );
  screen.getByText(/do Google Agenda, em Pessoal/);
  expect(screen.queryAllByRole("button")).toEqual([]);
  expect(screen.queryAllByRole("radio")).toEqual([]);
  const elo = screen.getByRole("link", { name: "Abrir no Google" });
  expect(elo.getAttribute("rel")).toContain("noreferrer");
});

it("quem ocupa o horário: o de fora diz, dia inteiro do Age não", () => {
  const livre = { ...DE_FORA.external!, busy: false };
  expect(ocupa(DE_FORA)).toBe(true);
  expect(ocupa({ ...DE_FORA, all_day: true })).toBe(true);
  expect(ocupa({ ...DE_FORA, external: livre })).toBe(false);
  expect(ocupa({ all_day: true, external: null })).toBe(false);
});
