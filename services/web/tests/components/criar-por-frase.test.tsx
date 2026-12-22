/**
 * "dentista qui 15h" no formulário de compromisso: o que foi entendido
 * aparece antes de salvar, e nunca passa por cima do que a pessoa escolheu.
 */

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { EventoDialog } from "@/components/calendar-timeline/evento-dialog";

const FUSO = "America/Sao_Paulo";
let enviado: Record<string, unknown> | null;

beforeEach(() => {
  enviado = null;
  // Terça, 22 de dezembro de 2026, 10:00 em São Paulo.
  vi.useFakeTimers({ now: new Date("2026-12-22T13:00:00Z"), toFake: ["Date"] });
  globalThis.fetch = vi.fn((_url, init) => {
    enviado = JSON.parse(String(init?.body));
    return Promise.resolve(new Response(JSON.stringify({ id: "e1" })));
  }) as typeof fetch;
});
afterEach(() => vi.useRealTimers());

function montar(props: Partial<Parameters<typeof EventoDialog>[0]> = {}) {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <EventoDialog
        timezone={FUSO}
        inicioSugerido={new Date("2026-12-22T14:00:00Z")}
        lerDoTitulo
        onClose={vi.fn()}
        {...props}
      />
    </QueryClientProvider>,
  );
}
const valor = (rotulo: string) =>
  (screen.getByLabelText(rotulo) as HTMLInputElement).value;
const escrever = (rotulo: string, value: string) =>
  fireEvent.change(screen.getByLabelText(rotulo), { target: { value } });
const criar = () => fireEvent.click(screen.getByRole("button", { name: "Criar" }));

it("abre com o foco no título, não no botão de fechar", () => {
  montar();
  expect(document.activeElement).toBe(screen.getByLabelText("O quê"));
});

it("mostra o que entendeu, preenche os campos e salva sem o horário no título", async () => {
  montar();
  escrever("O quê", "dentista qui 15h");
  expect(screen.getByRole("status").textContent).toContain(
    "Entendi Dentista, quinta-feira, 24 de dezembro, das 15:00 às 16:00.",
  );
  expect([valor("Dia"), valor("Começa"), valor("Termina")]).toEqual([
    "2026-12-24",
    "15:00",
    "16:00",
  ]);
  criar();
  await waitFor(() => expect(enviado).not.toBeNull());
  expect(enviado).toMatchObject({
    title: "Dentista",
    start: "2026-12-24T18:00:00.000Z",
    end: "2026-12-24T19:00:00.000Z",
  });
});

it("o que a pessoa muda num campo fica, e o resto do que foi lido também", async () => {
  montar();
  escrever("O quê", "dentista qui 15h");
  escrever("Termina", "17:30");
  expect([valor("O quê"), valor("Dia"), valor("Começa"), valor("Termina")]).toEqual([
    "Dentista",
    "2026-12-24",
    "15:00",
    "17:30",
  ]);
  // Escrever outro horário no título não desfaz a escolha.
  escrever("O quê", "Dentista sex 9h");
  expect(valor("Dia")).toBe("2026-12-24");
});

it("dá para recusar a leitura e ficar com o texto e o horário de antes", async () => {
  montar();
  escrever("O quê", "reunião dia 20 10h");
  fireEvent.click(screen.getByRole("button", { name: "Deixar como escrevi" }));
  expect(valor("Dia")).toBe("2026-12-22");
  criar();
  await waitFor(() => expect(enviado).not.toBeNull());
  expect(enviado).toMatchObject({ title: "reunião dia 20 10h" });
});

it("não lê o título quando o horário veio da grade nem ao editar", () => {
  montar({ lerDoTitulo: false });
  escrever("O quê", "dentista qui 15h");
  expect(valor("Dia")).toBe("2026-12-22");
  expect(screen.getByRole("status").textContent).toBe("");
});
