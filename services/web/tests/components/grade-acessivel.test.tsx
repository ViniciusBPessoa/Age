/** A grade não anuncia uma tabela que não existe, e o teclado a rola. */

import { render, waitFor } from "@testing-library/react";
import { expect, it } from "vitest";

import { CalendarTimeline } from "@/components/calendar-timeline/calendar-timeline";

const grade = (view: "week" | "month") =>
  render(
    <CalendarTimeline
      events={[]}
      timezone="America/Sao_Paulo"
      view={view}
      date={new Date("2026-12-25T12:00:00Z")}
    />,
  ).container.querySelector(".age-timeline")!;

it("tira os papéis de tabela, também os que chegam depois", async () => {
  const raiz = grade("month");
  // As linhas do mês nascem num segundo desenho, depois da primeira limpeza.
  await waitFor(() =>
    expect(raiz.querySelectorAll('[role="rowgroup"], [role="row"]')).toHaveLength(0),
  );

  // A biblioteca se redesenha sozinha, sem passar pelo nosso componente.
  const nova = document.createElement("div");
  nova.setAttribute("role", "rowgroup");
  raiz.append(nova);
  await waitFor(() => expect(nova.hasAttribute("role")).toBe(false));
  nova.setAttribute("role", "row");
  await waitFor(() => expect(nova.hasAttribute("role")).toBe(false));
});

it("a área das horas recebe foco mesmo sem compromisso", () => {
  const horas = grade("week").querySelector(".rbc-time-content")!;
  expect(horas.getAttribute("tabindex")).toBe("0");
});
