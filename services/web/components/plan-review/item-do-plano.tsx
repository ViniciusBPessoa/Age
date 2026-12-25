"use client";

/** Um item da proposta, com o ajuste de horário. */

import { useState } from "react";
import {
  Button,
  Checkbox,
  IconAlert,
  IconLink,
  IconTasks,
  Input,
  cx,
} from "@/components/ui";
import { campoDataHora, dayOf, duration, range, timeOf } from "@/lib/format";
import type { PlanItem, PlanOp } from "@/lib/types";
import { Payload, payload, seRepete } from "@/components/plan-review/dias";

/**
 * O rótulo de cada operação, em português.
 *
 * As chaves são MAIÚSCULAS porque é assim que a API manda. A versão
 * anterior usava minúsculas e o mapa nunca acertava — a tela mostrava
 * `CREATE` e `MOVE` crus, e pior, as comparações de `op` espalhadas
 * por este arquivo também falhavam.
 */
const OP_LABEL: Record<PlanOp, string> = {
  CREATE: "Criar",
  MOVE: "Mover",
  RESIZE: "Ajustar",
  DELETE: "Remover",
  COMPLETE: "Concluir",
  REORDER: "Reordenar",
  UPDATE: "Atualizar",
  LINK: "Ligar ao horário",
};

export function ItemDoPlano({
  item,
  timezone,
  checked,
  confirmado,
  comDia,
  linked,
  onToggle,
  onReschedule,
}: {
  item: PlanItem;
  timezone: string;
  checked: boolean;
  confirmado: boolean;
  /** Há parede ao lado: em tela larga o dia vai escrito em cada item. */
  comDia?: boolean;
  linked: boolean;
  onToggle: () => void;
  onReschedule?: (itemId: string, start: string, end: string) => Promise<void>;
}) {
  const before = payload(item.before);
  const after = payload(item.after);
  const isTask = item.target === "task";
  const subject = after ?? before;
  const blocking = item.conflicts.some((c) => c.severity === "blocking");
  // Normaliza uma vez. Comparar `item.op` direto em sete lugares foi
  // como a divergência de caixa passou despercebida por tanto tempo.
  const op = item.op.toUpperCase() as PlanOp;
  const horas = (p: Payload) =>
    `${timeOf(p.start!, timezone)}–${timeOf(p.end ?? p.start!, timezone)}`;

  return (
    <li className="py-1.5">
      <label
        className={cx(
          "flex items-start gap-3",
          confirmado ? "cursor-default" : "cursor-pointer",
        )}
      >
        <Checkbox
          luz={!confirmado}
          checked={checked}
          disabled={confirmado}
          onChange={onToggle}
          className="mt-0.5"
          aria-describedby={`reason-${item.id}`}
        />

        <span className={cx("min-w-0 flex-1 text-sm", !checked && "text-muted")}>
          <span className="flex flex-wrap items-baseline gap-x-2">
            {/* "Criar" é o caso comum, e repetido em cada linha vira
                ruído. O leitor de tela continua recebendo. */}
            <span
              className={cx(
                op === "CREATE" ? "sr-only" : "font-semibold",
                op === "DELETE" ? "text-danger" : "text-warn",
              )}
            >
              {OP_LABEL[op] ?? item.op}
            </span>
            <span className="text-base font-semibold leading-snug [overflow-wrap:anywhere]">
              {subject?.title ?? "(sem título)"}
            </span>
            {/* Agenda ou lista: §5.7 insiste que são coisas diferentes. */}
            {isTask ? (
              <span className="inline-flex items-center gap-1 text-muted">
                <IconTasks className="h-3.5 w-3.5 self-center" />
                lista
              </span>
            ) : null}
            {item.target === "record" ? (
              <span className="text-muted">registro</span>
            ) : null}
            {linked ? (
              // §5.7.1: o par se aprova junto, e dizer isso evita a
              // surpresa de marcar um e ver o outro mudar.
              <span className="inline-flex items-center gap-1 text-muted">
                <IconLink className="h-3.5 w-3.5 self-center" />
                par ligado
              </span>
            ) : null}
          </span>

          {/* O quando. Tarefa mostra prazo; evento mostra o intervalo:
              prazo não ocupa a agenda (§5.7). */}
          <span className={cx("tnum mt-0.5 block", checked && "text-ink")}>
            {op === "MOVE" && before?.start && after?.start ? (
              <>
                <span className="text-muted line-through">
                  {range(before.start, before.end ?? before.start, timezone)}
                </span>
                {" → "}
                {range(after.start, after.end ?? after.start, timezone)}
              </>
            ) : subject?.start && subject.serie ? (
              <>
                {horas(subject)}, {seRepete(subject.serie, timezone)}
              </>
            ) : subject?.start && subject.all_day ? (
              <>{dayOf(subject.start, timezone)}, sem hora marcada</>
            ) : subject?.start && subject.end ? (
              comDia ? (
                <>
                  <span className="plano-larga">
                    {range(subject.start, subject.end, timezone)}
                  </span>
                  <span className="plano-estreita">{horas(subject)}</span>
                </>
              ) : (
                range(subject.start, subject.end, timezone)
              )
            ) : subject?.due_at ? (
              <>prazo {range(subject.due_at, subject.due_at, timezone)}</>
            ) : subject?.due_date ? (
              <>prazo {subject.due_date.split("-").reverse().join("/")}</>
            ) : isTask ? (
              "sem prazo"
            ) : null}
            {subject?.estimated_min ? (
              <span className="text-muted">, {duration(subject.estimated_min)}</span>
            ) : null}
            {subject?.exam?.peso ? (
              <span className="text-muted">
                , peso {subject.exam.peso.toLocaleString("pt-BR")}
              </span>
            ) : null}
            {subject?.location ? (
              <span className="text-muted">, {subject.location}</span>
            ) : null}
          </span>

          {/* O motivo. §5.7 exige que todo item carregue um. */}
          <span
            id={`reason-${item.id}`}
            className="mt-0.5 block leading-snug text-muted"
          >
            {item.reason}
          </span>

          {item.conflicts.map((conflict, index) => (
            <span
              key={index}
              className={cx(
                "mt-1 flex items-start gap-1.5 leading-snug",
                conflict.severity === "blocking" ? "text-danger" : "text-warn",
              )}
            >
              <IconAlert className="mt-0.5 h-3.5 w-3.5" />
              <span>{conflict.message}</span>
            </span>
          ))}

          {/* §8.1: mover algo que a pessoa marcou como quase-fixo merece
              ser dito. */}
          {op === "MOVE" && before?.flexibility === "semi_flexible" && !blocking ? (
            <span className="mt-1 flex items-center gap-1.5 text-warn">
              <IconAlert className="h-3.5 w-3.5" />
              evento semi-flexível
            </span>
          ) : null}
        </span>
      </label>

      {/*
       * Ajustar sem sair da tela: "esse bloco serve, mas não às 8h15".
       *
       * Fora do `<label>` de propósito: dentro dele, qualquer clique
       * alterna a caixa de marcação, e abrir o ajuste desmarcaria o
       * item que a pessoa está querendo manter.
       */}
      {onReschedule &&
      !isTask &&
      subject?.start &&
      subject.end &&
      !subject.serie &&
      !subject.all_day ? (
        <AjusteDeHorario
          item={item}
          inicio={subject.start}
          fim={subject.end}
          onSalvar={onReschedule}
        />
      ) : null}
    </li>
  );
}

function AjusteDeHorario({
  item,
  inicio,
  fim,
  onSalvar,
}: {
  item: PlanItem;
  inicio: string;
  fim: string;
  onSalvar: (itemId: string, start: string, end: string) => Promise<void>;
}) {
  const [aberto, setAberto] = useState(false);
  const [salvando, setSalvando] = useState(false);
  const [erro, setErro] = useState<string | null>(null);
  const [quando, setQuando] = useState(() => campoDataHora(inicio));
  const [minutos, setMinutos] = useState(() =>
    Math.max(
      5,
      Math.round((new Date(fim).getTime() - new Date(inicio).getTime()) / 60000),
    ),
  );

  async function salvar() {
    setSalvando(true);
    setErro(null);
    try {
      const comeco = new Date(quando);
      if (Number.isNaN(comeco.getTime())) {
        setErro("Data inválida.");
        return;
      }
      await onSalvar(
        item.id,
        comeco.toISOString(),
        new Date(comeco.getTime() + minutos * 60000).toISOString(),
      );
      setAberto(false);
    } catch {
      setErro("Não consegui salvar. Tente de novo.");
    } finally {
      setSalvando(false);
    }
  }

  if (!aberto) {
    return (
      <button
        type="button"
        onClick={() => setAberto(true)}
        className="elo ml-[1.875rem] inline-flex min-h-[2rem] items-center text-sm"
      >
        Ajustar horário
      </button>
    );
  }

  return (
    <div className="ml-[1.875rem] mt-2">
      <div className="flex flex-wrap items-end gap-2">
        <span className="flex flex-col gap-1">
          <label htmlFor={`quando-${item.id}`} className="text-sm text-muted">
            Começa
          </label>
          <Input
            id={`quando-${item.id}`}
            type="datetime-local"
            value={quando}
            onChange={(e) => setQuando(e.target.value)}
            className="w-[13.5rem] px-2.5"
          />
        </span>
        <span className="flex flex-col gap-1">
          <label htmlFor={`dura-${item.id}`} className="text-sm text-muted">
            Minutos
          </label>
          <Input
            id={`dura-${item.id}`}
            type="number"
            min={5}
            step={5}
            value={minutos}
            onChange={(e) => setMinutos(Number(e.target.value))}
            className="w-24 px-2.5"
          />
        </span>
        <span className="flex gap-1">
          <Button variant="secondary" onClick={() => void salvar()} disabled={salvando}>
            {salvando ? "Salvando…" : "Salvar"}
          </Button>
          <Button variant="quiet" onClick={() => setAberto(false)} disabled={salvando}>
            Cancelar
          </Button>
        </span>
      </div>
      {erro ? (
        <p role="alert" className="mt-2 text-sm text-danger">
          {erro}
        </p>
      ) : null}
    </div>
  );
}
