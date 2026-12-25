/**
 * O painel "Propostas esperando aprovação" e o de remarcar uma delas.
 */

"use client";

import { type Proposal } from "@/components/calendar-timeline/calendar-timeline";
import { PlanReviewNaAgenda } from "@/components/plan-review/plan-review";
import { Alerta, Button, Dialog, Input } from "@/components/ui";
import { campoDataHora, range } from "@/lib/format";
import type { Plan } from "@/lib/types";

import type { PropostasDaAgenda } from "./use-propostas-da-agenda";

export function DialogosDePropostas({
  propostas,
  proposals,
  planosPendentes,
  timezone,
}: {
  propostas: PropostasDaAgenda;
  proposals: Proposal[];
  planosPendentes: Plan[];
  timezone: string;
}) {
  const {
    gerenciando,
    setGerenciando,
    remarcando,
    setRemarcando,
    novoInicio,
    setNovoInicio,
    ocupado,
    erroDescarte,
    descartar,
    descartarPlano,
    aplicar,
    descartarTudo,
    salvarRemarcacao,
  } = propostas;

  return (
    <>
      <Dialog
        open={gerenciando}
        onClose={() => (ocupado ? undefined : setGerenciando(false))}
        size="lg"
        title="Propostas esperando aprovação"
        description="Nada aqui está na sua agenda ainda."
        footer={
          <>
            <Button
              variant="ghost"
              onClick={() => setGerenciando(false)}
              disabled={ocupado}
            >
              Fechar
            </Button>
            <Button
              variant="danger"
              onClick={() => void descartarTudo()}
              disabled={ocupado || proposals.length === 0}
            >
              {ocupado ? "Descartando…" : "Descartar todas"}
            </Button>
          </>
        }
      >
        {erroDescarte ? <Alerta className="mb-3">{erroDescarte}</Alerta> : null}

        {/* Um cartão por plano: `item_ids`, `confirm_blocking` e o undo são
            POR PLANO, e juntar itens de planos diferentes mentiria sobre
            atomicidade (§5.8). */}
        {planosPendentes.length > 0 ? (
          <div className="mb-8 space-y-10">
            {planosPendentes.length > 1 ? (
              <p className="text-sm text-muted">
                {planosPendentes.length} propostas separadas. Cada uma é aprovada por
                conta.
              </p>
            ) : null}
            {planosPendentes.map((plano) => (
              <PlanReviewNaAgenda
                key={plano.id}
                plan={plano}
                timezone={timezone}
                applying={ocupado}
                onApply={(itemIds, confirmBlocking) =>
                  void aplicar(plano, itemIds, confirmBlocking)
                }
                onReject={() => void descartarPlano(plano)}
              />
            ))}
          </div>
        ) : null}

        {proposals.length === 0 ? (
          <p className="text-sm text-muted">Nenhuma proposta pendente.</p>
        ) : (
          <>
            <p className="mb-2 max-w-[38rem] border-t border-line pt-5 text-sm leading-relaxed text-muted">
              Precisa remarcar ou tirar alguma antes de aprovar? Também dá para arrastar
              o bloco hachurado na agenda.
            </p>
            <ul className="max-w-[38rem]">
              {proposals.map((proposta) => (
                <li
                  key={proposta.id}
                  className="flex flex-wrap items-center gap-x-1 py-1.5"
                >
                  <div className="min-w-[11rem] flex-1">
                    <p className="truncate text-sm font-semibold text-ink">
                      {proposta.title}
                    </p>
                    <p className="tnum text-sm text-muted">
                      {range(proposta.start, proposta.end, timezone)}
                      {proposta.repete ? ", e se repete" : null}
                    </p>
                  </div>
                  {proposta.repete ? null : (
                    <Button
                      variant="quiet"
                      size="sm"
                      disabled={ocupado}
                      onClick={() => {
                        setRemarcando(proposta);
                        setNovoInicio(campoDataHora(proposta.start));
                      }}
                    >
                      Remarcar
                    </Button>
                  )}
                  <Button
                    variant="quiet"
                    size="sm"
                    disabled={ocupado}
                    onClick={() => void descartar(proposta.id)}
                    aria-label={`Descartar ${proposta.title}`}
                  >
                    Descartar
                  </Button>
                </li>
              ))}
            </ul>
          </>
        )}
      </Dialog>

      <Dialog
        open={remarcando !== null}
        onClose={() => (ocupado ? undefined : setRemarcando(null))}
        title="Remarcar proposta"
        description={remarcando?.title}
        footer={
          <>
            <Button
              variant="ghost"
              onClick={() => setRemarcando(null)}
              disabled={ocupado}
            >
              Cancelar
            </Button>
            <Button
              variant="primary"
              onClick={() => void salvarRemarcacao()}
              disabled={ocupado || !novoInicio}
            >
              Salvar
            </Button>
          </>
        }
      >
        <label htmlFor="novo-inicio" className="mb-1.5 block text-sm font-semibold">
          Novo início (a duração não muda)
        </label>
        <Input
          id="novo-inicio"
          type="datetime-local"
          value={novoInicio}
          onChange={(e) => setNovoInicio(e.target.value)}
        />
      </Dialog>
    </>
  );
}
