/**
 * O topo da conversa abaixo de 1024px: abre a lista de conversas, diz
 * em qual se está e começa outra.
 *
 * Antes não havia como trocar de conversa no celular.
 */

"use client";

import { AtalhosDoTopo, IconMenu, IconPlus } from "@/components/ui";

const BOTAO =
  "flex h-10 shrink-0 items-center gap-2 rounded-lg px-2.5 text-sm font-medium text-ink-2 transition-colors hover:bg-surface-2 hover:text-ink";

export function BarraDaConversa({
  titulo,
  onConversas,
  onNova,
}: {
  titulo: string | null;
  onConversas: () => void;
  onNova: () => void;
}) {
  return (
    <div className="flex items-center gap-1 border-b border-line px-1.5 py-1.5 md:px-6 lg:hidden">
      <button type="button" onClick={onConversas} className={BOTAO}>
        <IconMenu />
        Conversas
      </button>
      <p className="min-w-0 flex-1 truncate text-center font-voz text-base">{titulo}</p>
      <button
        type="button"
        onClick={onNova}
        aria-label="Nova conversa"
        className={BOTAO}
      >
        <IconPlus />
        <span className="max-[400px]:hidden">Nova</span>
      </button>
      <AtalhosDoTopo />
    </div>
  );
}
