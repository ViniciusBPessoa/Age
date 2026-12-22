/**
 * A lista de atalhos, aberta com `?`.
 */

"use client";

import { Dialog } from "@/components/ui";
import { ATALHOS_DA_AGENDA } from "@/lib/atalhos";

export function AjudaDeAtalhos({
  aberta,
  onFechar,
}: {
  aberta: boolean;
  onFechar: () => void;
}) {
  return (
    <Dialog
      open={aberta}
      onClose={onFechar}
      title="Atalhos da agenda"
      description="Funcionam quando nenhum campo de texto está em foco."
    >
      <dl className="grid grid-cols-[auto_1fr] items-center gap-x-4 gap-y-2.5 text-sm">
        {ATALHOS_DA_AGENDA.map((a) => (
          <div key={a.teclas} className="contents">
            <dt>
              <kbd className="rounded-md bg-surface px-2 py-0.5 font-mono text-xs ring-1 ring-inset ring-line-strong">
                {a.teclas}
              </kbd>
            </dt>
            <dd className="text-ink-2">{a.o_que}</dd>
          </div>
        ))}
      </dl>
      <p className="mt-4 text-sm leading-relaxed text-muted">
        Com o mouse: clique num horário vazio para marcar, arraste um bloco para mudar o
        horário, puxe a borda de baixo para mudar a duração, e arraste uma tarefa da
        barra lateral para reservar tempo para ela.
      </p>
    </Dialog>
  );
}
