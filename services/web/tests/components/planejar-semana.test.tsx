/**
 * "Planejar a semana" deixa o roteiro no campo e não manda nada: quem
 * começa a conversa é a pessoa.
 */

import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import { Composer } from "@/components/chat/composer";
import { ChatEmptyState } from "@/components/chat/messages";
import { salvarRascunho } from "@/lib/rascunho";
import { ROTEIRO_DA_SEMANA } from "@/lib/roteiro";

beforeEach(() => window.localStorage.clear());

const onSend = vi.fn();
const composer = (roteiro: { texto: string } | null) => (
  <Composer
    providers={[]}
    credentials={[]}
    providerKey="deepseek"
    model="deepseek-flash"
    target="both"
    onSend={onSend}
    onProviderChange={vi.fn()}
    onTargetChange={vi.fn()}
    roteiro={roteiro}
  />
);
const texto = () => (screen.getByRole("textbox") as HTMLTextAreaElement).value;

it("escreve no campo, com foco, sem enviar", () => {
  render(composer({ texto: ROTEIRO_DA_SEMANA }));
  expect(texto()).toBe(ROTEIRO_DA_SEMANA);
  expect(document.activeElement).toBe(screen.getByRole("textbox"));
  expect(onSend).not.toHaveBeenCalled();
});

it("não apaga o que a pessoa já tinha escrito, nem repete o roteiro", () => {
  salvarRascunho(null, "tenho prova na sexta");
  const { rerender } = render(composer({ texto: ROTEIRO_DA_SEMANA }));
  const esperado = `tenho prova na sexta\n\n${ROTEIRO_DA_SEMANA}`;
  expect(texto()).toBe(esperado);
  rerender(composer({ texto: ROTEIRO_DA_SEMANA }));
  expect(texto()).toBe(esperado);
});

it("está na conversa vazia, e não envia ao tocar", () => {
  const onPick = vi.fn();
  const onPlanejar = vi.fn();
  render(
    <ChatEmptyState calendarName="Agenda" onPick={onPick} onPlanejar={onPlanejar} />,
  );
  fireEvent.click(screen.getByRole("button", { name: /planejar a minha semana/ }));
  expect(onPlanejar).toHaveBeenCalledTimes(1);
  expect(onPick).not.toHaveBeenCalled();
});
