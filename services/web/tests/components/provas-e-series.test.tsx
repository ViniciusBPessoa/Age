/** Prova em Estudo, e compromisso que se repete na agenda e na proposta. */

import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { DetalhesDoEvento } from "@/components/calendar/detalhes-do-evento";
import { ItemDoPlano } from "@/components/plan-review/item-do-plano";
import { Provas } from "@/components/study/provas";
import { api } from "@/lib/api-client";
import { lerRoteiro } from "@/lib/roteiro";
import type { AgeEvent, Exam, PlanItem } from "@/lib/types";

const SP = "America/Sao_Paulo";
const com = (filho: ReactNode) => (
  <QueryClientProvider
    client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
  >
    {filho}
  </QueryClientProvider>
);

const prova = (mais: Partial<Exam>): Exam => ({
  id: "p1",
  event_id: "e1",
  subject: "Cálculo I",
  title: "Prova de Cálculo I",
  start: "2027-03-10T11:00:00Z",
  end: "2027-03-10T13:00:00Z",
  all_day: false,
  weight: 4,
  location: null,
  days_left: 3,
  estimated_min: 0,
  done_min: 0,
  reason: "em 3 dias, peso 4, sem plano de estudo",
  ...mais,
});

beforeEach(() => vi.restoreAllMocks());

describe("Provas", () => {
  const tela = (criando = false) =>
    render(
      com(
        <Provas timezone={SP} criando={criando} onCriar={vi.fn()} onFechar={vi.fn()} />,
      ),
    );

  it("mostra a ordem do servidor, com os dias e o motivo", async () => {
    vi.spyOn(api, "get").mockResolvedValue([
      prova({}),
      prova({ id: "p2", subject: "Física", days_left: 1, reason: "é amanhã" }),
    ]);
    tela();
    const itens = await screen.findAllByRole("listitem");
    expect(itens.map((i) => i.textContent)).toEqual([
      expect.stringContaining("3 diasCálculo I"),
      expect.stringContaining("amanhãFísica"),
    ]);
    expect(itens[0].textContent).toContain("peso 4, sem plano de estudo");
  });

  it("sem hora, manda dia inteiro; com hora e sem fim, duas horas", async () => {
    vi.spyOn(api, "get").mockResolvedValue([]);
    const post = vi.spyOn(api, "post").mockResolvedValue(prova({}));
    tela(true);
    const campo = (nome: RegExp) => screen.getByLabelText(nome);
    fireEvent.change(campo(/Matéria/), { target: { value: " Física " } });
    fireEvent.change(campo(/^Dia/), { target: { value: "2027-03-10" } });
    const form = document.querySelector("form")!;
    fireEvent.submit(form);
    await waitFor(() => expect(post).toHaveBeenCalledTimes(1));
    const inteiro = post.mock.calls[0][1] as Record<string, unknown>;
    expect(inteiro).toMatchObject({ subject: "Física", all_day: true, weight: null });

    fireEvent.change(campo(/Começa/), { target: { value: "14:00" } });
    fireEvent.change(campo(/Peso/), { target: { value: "2.5" } });
    fireEvent.submit(form);
    await waitFor(() => expect(post).toHaveBeenCalledTimes(2));
    const hora = post.mock.calls[1][1] as Record<string, string>;
    expect(hora).toMatchObject({ all_day: false, weight: 2.5 });
    expect(new Date(hora.end).getTime() - new Date(hora.start).getTime()).toBe(
      2 * 3_600_000,
    );
  });
});

describe("Compromisso que se repete", () => {
  const evento: AgeEvent = {
    id: "a1",
    calendar_id: "c",
    title: "Cálculo I",
    start: "2027-03-01T11:00:00Z",
    end: "2027-03-01T13:00:00Z",
    all_day: false,
    description: null,
    location: null,
    recurrence: "FREQ=WEEKLY",
    flexibility: "fixed",
    created_by_age: true,
    etag: "1",
    color: null,
    series_id: "a0",
    external: null,
  };
  const balao = (ev: AgeEvent) => {
    const onApagar = vi.fn();
    render(
      <DetalhesDoEvento
        evento={ev}
        timezone={SP}
        ocupado={false}
        onEditar={vi.fn()}
        onDuplicar={vi.fn()}
        onApagar={onApagar}
        onCor={vi.fn()}
        onFlex={vi.fn()}
      />,
    );
    return onApagar;
  };

  it("pergunta até onde apagar antes de apagar", () => {
    const onApagar = balao(evento);
    fireEvent.click(screen.getByRole("button", { name: "Apagar" }));
    expect(onApagar).not.toHaveBeenCalled();
    const grupo = screen.getByRole("group", { name: "Apagar até onde?" });
    fireEvent.click(within(grupo).getByRole("button", { name: "Deste em diante" }));
    expect(onApagar).toHaveBeenCalledWith("seguintes");
  });

  it("compromisso sozinho apaga direto", () => {
    const onApagar = balao({ ...evento, series_id: null });
    fireEvent.click(screen.getByRole("button", { name: "Apagar" }));
    expect(onApagar).toHaveBeenCalledWith("este");
  });

  it("na proposta, diz os dias, até quando e quantas vezes", () => {
    const item: PlanItem = {
      id: "i1",
      target: "event",
      op: "CREATE",
      reason: "aula da sua grade",
      before: null,
      after: {
        title: "Cálculo I",
        start: "2027-03-01T11:00:00Z",
        end: "2027-03-01T13:00:00Z",
        location: "Sala 12",
        serie: { vezes: 32, ate: "2027-06-16T11:00:00Z", dias: [0, 2] },
      },
      conflicts: [],
      links: [],
      status: "pending",
      is_blocking: false,
    };
    render(
      <ItemDoPlano
        item={item}
        timezone={SP}
        checked
        confirmado={false}
        linked={false}
        onToggle={vi.fn()}
        onReschedule={vi.fn()}
      />,
    );
    const linha = screen.getByRole("listitem");
    expect(linha.textContent).toMatch(
      /08:00–10:00, toda seg e qua, até 16\/06(\/2027)? \(32 vezes\), Sala 12/,
    );
    // O dia vem da regra: ajustar um só mudaria a série inteira.
    expect(screen.queryByText("Ajustar horário")).toBeNull();
  });
});

it("só aceita roteiro que existe", () => {
  expect(lerRoteiro("grade")).toBe("grade");
  expect(lerRoteiro("toString")).toBeUndefined();
  expect(lerRoteiro(["grade"])).toBeUndefined();
});
