/**
 * "3 itens entraram na sua agenda. Desfazer", no lugar dos botões de
 * aprovar: é ali que o olho está quando a aprovação termina. Some no
 * próximo envio, porque desfazer é reação ao que acabou de acontecer.
 */

"use client";

import { IconX } from "@/components/ui";

export function AvisoDeAplicado({
  count,
  desfazendo,
  onDesfazer,
  onDispensar,
}: {
  count: number;
  desfazendo: boolean;
  onDesfazer: () => Promise<void>;
  onDispensar: () => void;
}) {
  return (
    <div role="status" className="flex flex-wrap items-center gap-x-4 gap-y-1">
      <span className="text-md font-semibold">
        {count === 1
          ? "1 item entrou na sua agenda."
          : `${count} itens entraram na sua agenda.`}
      </span>
      <button
        type="button"
        disabled={desfazendo}
        onClick={() => void onDesfazer()}
        className="elo min-h-[2.5rem] disabled:opacity-50"
      >
        {desfazendo ? "Desfazendo…" : "Desfazer"}
      </button>
      <button
        type="button"
        onClick={onDispensar}
        aria-label="Dispensar aviso"
        className="-ml-2 grid h-10 w-10 place-items-center rounded-lg text-muted transition-colors hover:text-ink"
      >
        <IconX />
      </button>
    </div>
  );
}
