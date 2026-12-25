/** Lembretes em Configurações: nascem desligados e só ligam com um toque. */

import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { beforeEach, expect, it, vi } from "vitest";

import { LembretesSection } from "@/components/settings/lembretes";
import { api } from "@/lib/api-client";
import * as push from "@/lib/push";
import type { Reminders } from "@/lib/types";

const AQUI = {
  id: "d1",
  label: "Chrome no Windows",
  created_at: "2026-12-25T12:00:00Z",
  endpoint_hash: "aa",
};
const dados = (mais: Partial<Reminders> = {}): Reminders => ({
  minutes: null,
  public_key: "chave",
  devices: [],
  ...mais,
});
const abre = () =>
  render(
    <QueryClientProvider
      client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
    >
      <LembretesSection />
    </QueryClientProvider>,
  );

beforeEach(() => {
  vi.restoreAllMocks();
  vi.spyOn(push, "suporteAPush").mockReturnValue("ok");
  vi.spyOn(push, "esteAparelho").mockImplementation((lista) =>
    Promise.resolve(lista.find((d) => d.id === "d1") ?? null),
  );
});

it("não pede permissão ao abrir a tela", async () => {
  const inscrever = vi.spyOn(push, "inscrever");
  vi.spyOn(api, "get").mockResolvedValue(dados());
  abre();
  await screen.findByRole("button", { name: "Ligar neste aparelho" });
  expect(inscrever).not.toHaveBeenCalled();
  expect(screen.queryByLabelText("Quando avisar")).toBeNull();
});

it("ligar inscreve o aparelho e começa em 10 minutos", async () => {
  const inscricao = { endpoint: "https://x", p256dh: "p", auth: "a", label: "Chrome" };
  vi.spyOn(push, "inscrever").mockResolvedValue(inscricao);
  vi.spyOn(api, "get").mockResolvedValue(dados());
  const post = vi.spyOn(api, "post").mockResolvedValue(dados());
  const put = vi
    .spyOn(api, "put")
    .mockResolvedValue(dados({ minutes: 10, devices: [AQUI] }));
  abre();
  fireEvent.click(await screen.findByRole("button", { name: "Ligar neste aparelho" }));
  await waitFor(() => expect(put).toHaveBeenCalledWith("/reminders", { minutes: 10 }));
  expect(post).toHaveBeenCalledWith("/reminders/devices", inscricao);
  await screen.findByText(/este aqui/);
  expect((screen.getByLabelText("Quando avisar") as HTMLSelectElement).value).toBe(
    "10",
  );
  expect(screen.queryByRole("button", { name: "Ligar neste aparelho" })).toBeNull();
});

it("permissão negada explica o que fazer", async () => {
  vi.spyOn(push, "inscrever").mockRejectedValue(new push.PermissaoNegada());
  vi.spyOn(api, "get").mockResolvedValue(dados());
  abre();
  fireEvent.click(await screen.findByRole("button", { name: "Ligar neste aparelho" }));
  expect((await screen.findByRole("alert")).textContent).toContain(
    "Libere nas permissões do site",
  );
});

it("no iPhone sem instalar, ensina a instalar em vez de oferecer o botão", async () => {
  vi.spyOn(push, "suporteAPush").mockReturnValue("instale");
  vi.spyOn(api, "get").mockResolvedValue(dados());
  abre();
  await screen.findByText(/Adicionar à Tela de Início/);
  expect(screen.queryByRole("button", { name: "Ligar neste aparelho" })).toBeNull();
});

it("desligar manda nulo", async () => {
  vi.spyOn(api, "get").mockResolvedValue(dados({ minutes: 30, devices: [AQUI] }));
  const put = vi.spyOn(api, "put").mockResolvedValue(dados({ devices: [AQUI] }));
  abre();
  fireEvent.change(await screen.findByLabelText("Quando avisar"), {
    target: { value: "" },
  });
  await waitFor(() =>
    expect(put).toHaveBeenCalledWith("/reminders", { minutes: null }),
  );
});
