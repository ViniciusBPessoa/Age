/** Carga do dia no mês e no mini-mês, vinda de /calendar/workload. */

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import { CalendarTimeline } from "@/components/calendar-timeline/calendar-timeline";
import { MiniMes } from "@/components/calendar/mini-mes";

let resposta: () => Response;
beforeEach(() => {
  resposta = () =>
    new Response(
      JSON.stringify({
        max_hours_per_day: 6,
        days: [
          { day: "2026-12-22", busy_hours: 3, event_count: 1, over_limit: false },
          { day: "2026-12-23", busy_hours: 7.5, event_count: 3, over_limit: true },
          { day: "2026-12-24", busy_hours: 0, event_count: 0, over_limit: false },
        ],
      }),
    );
  globalThis.fetch = vi.fn(() => Promise.resolve(resposta())) as typeof fetch;
});

function miniMes(onEscolher = vi.fn()) {
  render(
    <QueryClientProvider
      client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
    >
      <MiniMes selecionado={new Date(2026, 11, 10)} onEscolher={onEscolher} />
    </QueryClientProvider>,
  );
  return onEscolher;
}

it("o mini-mês diz as horas de cada dia e avisa o que passou do limite", async () => {
  miniMes();
  await screen.findByRole("button", {
    name: "terça-feira, 22 de dezembro, 3h ocupadas",
  });
  const cheio = screen.getByRole("button", {
    name: "quarta-feira, 23 de dezembro, 7h30 ocupadas, acima do seu limite de 6h",
  });
  // A barra dupla: o aviso não depende só da cor.
  expect(cheio.querySelectorAll(".bg-warn")).toHaveLength(2);
  const vazio = screen.getByRole("button", { name: "quinta-feira, 24 de dezembro" });
  expect(vazio.querySelector("[aria-hidden]")).toBeNull();
});

it("se a carga falhar, os dias continuam funcionando e dá para tentar de novo", async () => {
  const boa = resposta;
  resposta = () => new Response("{}", { status: 500 });
  const escolher = miniMes();
  const aviso = await screen.findByRole("alert");
  fireEvent.click(screen.getByRole("button", { name: /^terça-feira, 22 de dezembro/ }));
  expect(escolher).toHaveBeenCalled();
  resposta = boa;
  fireEvent.click(within(aviso).getByRole("button", { name: "Tentar de novo" }));
  await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
});

it("o mês mostra as horas ao lado do número do dia", () => {
  render(
    <CalendarTimeline
      events={[]}
      timezone="America/Sao_Paulo"
      view="month"
      date={new Date(2026, 11, 22)}
      carga={
        new Map([
          ["2026-12-22", { texto: "3h", descricao: "3h ocupadas", acima: false }],
          [
            "2026-12-23",
            {
              texto: "7h30",
              descricao: "7h30 ocupadas, acima do seu limite de 6h",
              acima: true,
            },
          ],
        ])
      }
    />,
  );
  expect(screen.getByText("3h ocupadas")).toBeTruthy();
  const cheio = screen.getByText("7h30 ocupadas, acima do seu limite de 6h");
  expect(cheio.closest(".age-carga")?.querySelector("svg")).not.toBeNull();
});
