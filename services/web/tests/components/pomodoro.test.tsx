/**
 * Conexão do Pomodoro nas Configurações, e o tempo focado nas telas.
 */

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import { ConexaoDoPomodoro } from "@/components/settings/pomodoro";
import { StudyScreen } from "@/components/study/study-screen";
import { RequestFailed, api } from "@/lib/api-client";

const SP = "America/Sao_Paulo";
const TOKEN = "agepomo_conta.segredo";
let conexao: { connected: boolean; created_at: null; last_used_at: string | null };
let cliente: QueryClient;

beforeEach(() => {
  vi.restoreAllMocks();
  cliente = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  conexao = { connected: false, created_at: null, last_used_at: null };
  vi.spyOn(api, "get").mockImplementation(async () => conexao as never);
  vi.spyOn(api, "post").mockImplementation(async () => {
    conexao = { ...conexao, connected: true };
    return { token: TOKEN, created_at: "2026-12-22T12:00:00Z" } as never;
  });
  vi.spyOn(api, "del").mockImplementation(async () => {
    conexao = { connected: false, created_at: null, last_used_at: null };
    return undefined as never;
  });
});

const abre = (tela = <ConexaoDoPomodoro timezone={SP} />) =>
  render(<QueryClientProvider client={cliente}>{tela}</QueryClientProvider>);

it("mostra o token uma vez, e depois só o último uso", async () => {
  const { unmount } = abre();
  fireEvent.click(await screen.findByRole("button", { name: "Criar token" }));
  const campo = await screen.findByLabelText("Token do Pomodoro");
  expect((campo as HTMLInputElement).value).toBe(TOKEN);
  expect(await screen.findByText("Ainda não foi usado.")).toBeTruthy();
  // O token não fica no cache, de onde outra tela o leria.
  expect(
    JSON.stringify(
      cliente
        .getQueryCache()
        .getAll()
        .map((q) => q.state),
    ),
  ).not.toContain(TOKEN);

  fireEvent.click(screen.getByRole("button", { name: "Já colei" }));
  expect(screen.queryByLabelText("Token do Pomodoro")).toBeNull();

  unmount();
  conexao = { ...conexao, last_used_at: "2026-12-22T17:30:00Z" };
  cliente.clear();
  abre();
  expect(await screen.findByText(/Último uso: .*14:30/)).toBeTruthy();
  expect(screen.queryByText(TOKEN)).toBeNull();
});

it("revogar pede confirmação", async () => {
  conexao = { ...conexao, connected: true };
  abre();
  fireEvent.click(await screen.findByRole("button", { name: "Revogar acesso" }));
  expect(api.del).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Revogar", hidden: true }));
  await waitFor(() => expect(api.del).toHaveBeenCalledWith("/pomodoro/connection"));
  expect(await screen.findByRole("button", { name: "Criar token" })).toBeTruthy();
});

it("diz em que pé está, e só ensina enquanto falta", async () => {
  const { unmount } = abre();
  expect(await screen.findByText("sem token")).toBeTruthy();
  expect(screen.getAllByRole("listitem")).toHaveLength(3);
  expect(screen.getByText(/aparece uma vez só/)).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Revogar acesso" })).toBeNull();
  unmount();

  // Criado em outra visita: o token não volta, e a tela diz o que fazer.
  conexao = { ...conexao, connected: true };
  cliente.clear();
  const segunda = abre();
  expect(await screen.findByText("token criado")).toBeTruthy();
  expect(screen.getByText(/revogue o acesso e crie outro/)).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Criar token" })).toBeNull();
  segunda.unmount();

  conexao = { ...conexao, last_used_at: "2026-12-22T17:30:00Z" };
  cliente.clear();
  abre();
  expect(await screen.findByText("conectado")).toBeTruthy();
  expect(screen.queryByRole("list")).toBeNull();
});

it("copia o endereço do Age, sem caminho nenhum", async () => {
  const writeText = vi.fn().mockResolvedValue(undefined);
  vi.stubGlobal("navigator", { ...navigator, clipboard: { writeText } });
  abre();
  const campo = await screen.findByLabelText("Endereço do Age");
  expect((campo as HTMLInputElement).value).toBe(window.location.origin);
  fireEvent.click(screen.getByRole("button", { name: "Copiar: Endereço do Age" }));
  expect(await screen.findByText("Copiado.")).toBeTruthy();
  expect(writeText).toHaveBeenCalledWith(window.location.origin);

  writeText.mockRejectedValue(new Error("sem permissão"));
  fireEvent.click(screen.getByRole("button", { name: "Copiar: Endereço do Age" }));
  expect(await screen.findByText(/Selecione o texto/)).toBeTruthy();
  vi.unstubAllGlobals();
});

it("diz o que falhou ao criar e ao carregar", async () => {
  vi.spyOn(api, "post").mockRejectedValue(
    new RequestFailed(409, "already_connected", "O Pomodoro já está conectado."),
  );
  const { unmount } = abre();
  fireEvent.click(await screen.findByRole("button", { name: "Criar token" }));
  expect(await screen.findByText("O Pomodoro já está conectado.")).toBeTruthy();
  unmount();

  cliente.clear();
  vi.spyOn(api, "get").mockRejectedValue(new RequestFailed(500, "x", "x"));
  abre();
  expect(
    await screen.findByText("Não consegui ver a conexão do Pomodoro."),
  ).toBeTruthy();
});

it("a sessão mostra o tempo focado, e ele já vem no campo ao marcar", async () => {
  const sessao = {
    id: "s1",
    topic: "Integrais",
    subject: "Cálculo II",
    scheduled_start: "2026-12-21T17:00:00Z",
    scheduled_end: "2026-12-21T18:00:00Z",
    kind: "study",
    part: 1,
    of_parts: 1,
    focused_min: 25,
  };
  vi.spyOn(api, "get").mockImplementation(
    async (rota) => (rota.endsWith("/pending") ? [sessao] : []) as never,
  );
  abre(<StudyScreen timezone={SP} />);
  expect(await screen.findByText("25min de foco")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "feito" }));
  expect((screen.getByLabelText("Quanto tempo levou") as HTMLInputElement).value).toBe(
    "25",
  );
});
