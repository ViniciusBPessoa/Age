/**
 * A paleta de busca: Ctrl+K em qualquer tela, ou a lupa no celular.
 *
 * Encontra compromisso, tarefa e conversa, e executa as ações do dia a
 * dia sem procurar o botão. O foco fica sempre no campo; as setas andam
 * pela lista e o Enter abre, no padrão combobox com listbox.
 */

"use client";

import { useRouter } from "next/navigation";
import { useEffect, useId, useMemo, useRef, useState, type ReactNode } from "react";

import { useBusca } from "@/components/busca/use-busca";
import {
  Estado,
  IconChat,
  IconPlus,
  IconSearch,
  IconTasks,
  LoadError,
  cx,
} from "@/components/ui";
import { EVENTO_ABRIR_BUSCA } from "@/lib/busca";
import { dateOf, diaIso, momentoCurto } from "@/lib/format";
import { lerFrase, type Frase } from "@/lib/frase";

interface Opcao {
  id: string;
  rotulo: string;
  detalhe?: string;
  icone: ReactNode;
  destino: string | (() => void);
}

export function Busca({ timezone }: { timezone: string }) {
  const ref = useRef<HTMLDialogElement>(null);
  const [aberta, setAberta] = useState(false);

  useEffect(() => {
    const abrir = () => {
      // Por cima de um formulário aberto, escolher algo o perderia.
      if (document.querySelector("dialog[open]")) return;
      setAberta(true);
    };
    const tecla = (e: KeyboardEvent) => {
      if (e.key.toLowerCase() !== "k" || !(e.ctrlKey || e.metaKey)) return;
      if (e.altKey || e.shiftKey) return;
      e.preventDefault();
      if (ref.current?.open) setAberta(false);
      else abrir();
    };
    globalThis.addEventListener("keydown", tecla);
    globalThis.addEventListener(EVENTO_ABRIR_BUSCA, abrir);
    return () => {
      globalThis.removeEventListener("keydown", tecla);
      globalThis.removeEventListener(EVENTO_ABRIR_BUSCA, abrir);
    };
  }, []);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    if (aberta && !el.open) el.showModal();
    if (!aberta && el.open) el.close();
  }, [aberta]);

  return (
    <dialog
      ref={ref}
      aria-label="Buscar no Age"
      onCancel={(e) => {
        e.preventDefault();
        setAberta(false);
      }}
      onClick={(e) => {
        if (e.target === ref.current) setAberta(false);
      }}
      className="mx-auto mb-0 mt-2 w-[min(38rem,calc(100vw-1rem))] max-w-none overflow-hidden rounded-2xl bg-canvas p-0 text-ink shadow-float open:animate-scale-in md:mt-[12dvh]"
    >
      {aberta ? <Paleta timezone={timezone} onFechar={() => setAberta(false)} /> : null}
    </dialog>
  );
}

function Paleta({ timezone, onFechar }: { timezone: string; onFechar: () => void }) {
  const router = useRouter();
  const base = useId();
  const [termo, setTermo] = useState("");
  const [marcada, setMarcada] = useState(0);
  const busca = useBusca(termo);

  // "dentista qui 15h": o formulário abre preenchido, para conferir.
  const frase = useMemo(() => lerFrase(termo, timezone), [termo, timezone]);

  const grupos = useMemo(() => {
    const lista: { titulo: string; opcoes: Opcao[] }[] = [
      {
        titulo: "Marcar na agenda",
        opcoes: frase?.titulo
          ? [
              {
                id: "marcar",
                rotulo: frase.titulo,
                detalhe: diaEHora(frase),
                icone: <IconPlus className="h-[18px] w-[18px]" />,
                destino: `/calendar?novo=1&frase=${encodeURIComponent(termo.trim())}`,
              },
            ]
          : [],
      },
      {
        titulo: "Compromissos",
        opcoes: busca.eventos.map((e) => ({
          id: `evento-${e.id}`,
          rotulo: e.title,
          detalhe: e.all_day
            ? `${dateOf(e.start, timezone)}, dia inteiro`
            : momentoCurto(e.start, timezone),
          icone: <Estado tipo={e.flexibility} />,
          destino: `/calendar?dia=${diaIso(e.start, timezone)}&evento=${encodeURIComponent(e.id)}`,
        })),
      },
      {
        titulo: "Tarefas",
        opcoes: busca.tarefas.map((t) => ({
          id: `tarefa-${t.id}`,
          rotulo: t.title,
          detalhe:
            t.status === "done"
              ? "concluída"
              : t.due_at
                ? `até ${dateOf(t.due_at, timezone)}`
                : t.due_date
                  ? `até ${t.due_date.slice(8, 10)}/${t.due_date.slice(5, 7)}`
                  : undefined,
          icone: <IconTasks className="h-[18px] w-[18px]" />,
          destino: `/tasks?tarefa=${encodeURIComponent(t.id)}`,
        })),
      },
      {
        titulo: "Conversas",
        opcoes: busca.conversas.map((c) => ({
          id: `conversa-${c.id}`,
          rotulo: c.title ?? "Sem título",
          detalhe: dateOf(c.last_message_at ?? c.created_at, timezone),
          icone: <IconChat className="h-[18px] w-[18px]" />,
          destino: `/chat/${c.id}`,
        })),
      },
      {
        titulo: "Ações",
        opcoes: busca.acoes.map(({ id, rotulo, Icone, destino }) => ({
          id: `acao-${id}`,
          rotulo,
          icone: <Icone className="h-[18px] w-[18px]" />,
          destino,
        })),
      },
    ];
    return lista.filter((g) => g.opcoes.length > 0);
  }, [
    busca.eventos,
    busca.tarefas,
    busca.conversas,
    busca.acoes,
    frase,
    termo,
    timezone,
  ]);

  const opcoes = grupos.flatMap((g) => g.opcoes);
  const atual = Math.min(marcada, opcoes.length - 1);
  const idDe = (o: Opcao) => `${base}-${o.id}`;

  // A opção marcada pelas setas fica à vista.
  const idAtual = opcoes[atual] ? idDe(opcoes[atual]) : undefined;
  useEffect(() => {
    if (idAtual) document.getElementById(idAtual)?.scrollIntoView({ block: "nearest" });
  }, [idAtual]);

  function escolher(o: Opcao) {
    onFechar();
    if (typeof o.destino === "string") router.push(o.destino);
    else o.destino();
  }

  function aoTeclar(e: React.KeyboardEvent) {
    const passos: Record<string, number> = {
      ArrowDown: atual + 1,
      ArrowUp: atual - 1,
      PageDown: Math.min(atual + 6, opcoes.length - 1),
      PageUp: Math.max(atual - 6, 0),
    };
    if (e.key in passos && opcoes.length > 0) {
      e.preventDefault();
      setMarcada((passos[e.key] + opcoes.length) % opcoes.length);
    } else if (e.key === "Enter" && !e.nativeEvent.isComposing) {
      e.preventDefault();
      if (opcoes[atual]) escolher(opcoes[atual]);
    }
  }

  const nadaEncontrado =
    busca.procura &&
    !busca.procurando &&
    busca.falhou.length === 0 &&
    opcoes.length === 0;

  return (
    <>
      <div className="flex items-center gap-3 border-b-2 border-line px-4 transition-colors focus-within:border-ink">
        <IconSearch className="h-5 w-5 shrink-0 text-muted" />
        <input
          // O navegador não foca sozinho num <dialog> que já existia vazio.
          autoFocus
          role="combobox"
          aria-expanded
          aria-controls={`${base}-lista`}
          aria-activedescendant={idAtual}
          aria-label="Buscar compromisso, tarefa, conversa ou ação"
          placeholder="Buscar ou fazer alguma coisa"
          autoComplete="off"
          enterKeyHint="go"
          maxLength={100}
          value={termo}
          onChange={(e) => {
            setTermo(e.target.value);
            setMarcada(0);
          }}
          onKeyDown={aoTeclar}
          className="h-14 min-w-0 flex-1 bg-transparent text-base text-ink outline-none placeholder:text-faint focus-visible:outline-none"
        />
        <button
          type="button"
          onClick={onFechar}
          className="-mr-2 h-10 shrink-0 rounded-lg px-3 text-sm text-muted transition-colors hover:bg-surface-2 hover:text-ink"
        >
          Fechar
        </button>
      </div>

      <div className="max-h-[min(26rem,calc(100dvh-8rem))] overflow-y-auto px-2 pb-2">
        <p
          role="status"
          className={cx("px-2 text-sm text-muted", busca.procurando && "pt-3")}
        >
          {busca.procurando ? (
            "Procurando…"
          ) : busca.procura && opcoes.length > 0 ? (
            <span className="sr-only">{`${opcoes.length} encontrados`}</span>
          ) : null}
        </p>
        {busca.falhou.length > 0 ? (
          <div className="px-2 pt-3">
            <LoadError
              message={`Não consegui procurar em ${juntar(busca.falhou)}.`}
              onRetry={busca.tentarDeNovo}
            />
          </div>
        ) : null}
        {nadaEncontrado ? (
          <div className="px-2 py-6">
            <p className="font-voz text-lg">Nada com “{termo.trim()}”.</p>
            <p className="mt-1 text-sm leading-relaxed text-muted">
              Procuro no título dos compromissos e das tarefas, e no texto das
              conversas.
            </p>
          </div>
        ) : null}
        <div id={`${base}-lista`} role="listbox" aria-label="Resultados">
          {grupos.map((g) => (
            <div key={g.titulo} role="group" aria-label={g.titulo}>
              <p
                aria-hidden
                className="px-2 pb-1 pt-3 text-sm font-semibold text-muted"
              >
                {g.titulo}
              </p>
              {g.opcoes.map((o) => {
                const ativa = opcoes[atual] === o;
                return (
                  <div
                    key={o.id}
                    id={idDe(o)}
                    role="option"
                    aria-selected={ativa}
                    onClick={() => escolher(o)}
                    onPointerMove={() => setMarcada(opcoes.indexOf(o))}
                    className={cx(
                      "flex min-h-[2.75rem] cursor-pointer items-center gap-3 rounded-lg px-2 py-1.5 text-base",
                      ativa ? "bg-surface-3 text-ink" : "text-ink-2",
                    )}
                  >
                    <span className="grid w-6 shrink-0 place-items-center text-muted">
                      {o.icone}
                    </span>
                    <span className="min-w-0 flex-1 truncate">{o.rotulo}</span>
                    {o.detalhe ? (
                      <span className="tnum shrink-0 text-sm text-muted">
                        {o.detalhe}
                      </span>
                    ) : null}
                  </div>
                );
              })}
            </div>
          ))}
        </div>
      </div>
    </>
  );
}

/** "seus compromissos e suas tarefas" */
function juntar(nomes: string[]): string {
  return nomes.length < 2
    ? nomes.join("")
    : `${nomes.slice(0, -1).join(", ")} e ${nomes[nomes.length - 1]}`;
}

/** "qui 24/12, 15:00", no mesmo formato dos compromissos achados. */
function diaEHora({ data, inicio }: Frase): string {
  const curto = momentoCurto(`${data}T${inicio ?? "00:00"}:00Z`, "UTC");
  return inicio ? curto : curto.replace(/, 00:00$/, "");
}
