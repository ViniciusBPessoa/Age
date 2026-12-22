/**
 * O registro que virou proposta aparece no cartão e só vale aprovado.
 *
 * Acontece quando a conversa leu página, PDF ou imagem: o pedido pode ter
 * vindo do documento, então quem decide é a pessoa.
 */

import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { PlanReview } from "@/components/plan-review/plan-review";
import type { Plan } from "@/lib/types";

const plano: Plan = {
  id: "p1",
  conversation_id: null,
  origin_note: null,
  status: "proposed",
  summary: "para registrar: 1",
  created_at: "2026-12-22T10:00:00Z",
  expires_at: "2099-01-01T00:00:00Z",
  is_expired: false,
  items: [
    {
      id: "r1",
      target: "record",
      op: "CREATE",
      reason: "Esta conversa tem conteúdo de fora.",
      before: null,
      after: { _kind: "record", title: "Guardar a preferência regra: 10:00" },
      conflicts: [],
      links: [],
      status: "pending",
      is_blocking: false,
    },
  ],
};

afterEach(cleanup);

describe("registro no cartão", () => {
  it("diz o que será gravado, sem horário nem ajuste, e aprova", () => {
    const onApply = vi.fn();
    render(
      <PlanReview
        plan={plano}
        timezone="America/Sao_Paulo"
        onApply={onApply}
        onReject={vi.fn()}
        onReschedule={vi.fn()}
      />,
    );
    expect(screen.getByText("Guardar a preferência regra: 10:00")).toBeTruthy();
    expect(screen.getByText("registro")).toBeTruthy();
    expect(screen.queryByText(/sem prazo|Ajustar horário/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Aplicar o item" }));
    expect(onApply).toHaveBeenCalledWith(["r1"], false);
  });
});
