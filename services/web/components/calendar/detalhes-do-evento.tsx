/**
 * O balão de um compromisso: o que é, quando, e as ações à mão.
 *
 * Substitui o modal que abria no meio da tela. As ações seguem a ordem
 * do Google Agenda (editar, duplicar, apagar) e mantêm a regra antiga
 * desta tela: a destrutiva fica longe da comum. Cor e flexibilidade
 * mudam com um toque, sem abrir o formulário.
 */

"use client";

import { format } from "date-fns";
import { ptBR } from "date-fns/locale";
import { TZDate } from "@date-fns/tz";
import { useState } from "react";

import { SeletorDeCor, SeletorDeFlex } from "@/components/calendar/seletores";
import {
  Button,
  Estado,
  IconClock,
  IconEdit,
  IconLink,
  IconPin,
  IconRoutine,
  IconAge,
  IconTrash,
} from "@/components/ui";
import type { AgeEvent, AlcanceDaSerie, EventColor, Flexibility } from "@/lib/types";

const ALCANCES: [AlcanceDaSerie, string][] = [
  ["este", "Só este dia"],
  ["seguintes", "Deste em diante"],
  ["todos", "Todas as datas"],
];

export function DetalhesDoEvento({
  evento,
  timezone,
  ocupado,
  onEditar,
  onDuplicar,
  onApagar,
  onCor,
  onFlex,
}: {
  evento: AgeEvent;
  timezone: string;
  ocupado: boolean;
  onEditar: () => void;
  onDuplicar: () => void;
  onApagar: (alcance: AlcanceDaSerie) => void;
  onCor: (cor: EventColor | null) => void;
  onFlex: (f: Flexibility) => void;
}) {
  const [escolhendo, setEscolhendo] = useState(false);
  const zi = new TZDate(new Date(evento.start), timezone);
  const zf = new TZDate(new Date(evento.end), timezone);
  const quando = evento.all_day
    ? format(zi, "EEEE, d 'de' MMMM", { locale: ptBR })
    : `${format(zi, "EEEE, d 'de' MMMM", { locale: ptBR })} · ${format(zi, "HH:mm")} – ${format(
        zf,
        "HH:mm",
      )}`;

  return (
    <div className="space-y-4">
      <div className="flex items-start gap-3 pr-9">
        <Estado tipo={evento.flexibility} className="mt-1.5" />
        <div className="min-w-0">
          <h2 className="text-xl leading-snug [overflow-wrap:anywhere]">
            {evento.title}
          </h2>
          <p className="mt-1 flex items-center gap-1.5 text-sm text-ink-2">
            <IconClock className="h-3.5 w-3.5 shrink-0 text-muted" />
            <span className="first-letter:uppercase">{quando}</span>
          </p>
          {evento.series_id ? (
            <p className="mt-1 flex items-center gap-1.5 text-sm text-muted">
              <IconRoutine className="h-3.5 w-3.5 shrink-0" />
              se repete; editar muda só este dia
            </p>
          ) : null}
          {evento.location ? (
            <p className="mt-1 flex items-center gap-1.5 text-sm text-muted">
              <IconPin className="h-3.5 w-3.5 shrink-0" />
              {evento.location}
            </p>
          ) : null}
          {evento.external ? (
            <p className="mt-1 flex items-center gap-1.5 text-sm text-muted">
              <IconLink className="h-3.5 w-3.5 shrink-0" />
              <span className="min-w-0 [overflow-wrap:anywhere]">
                do Google Agenda
                {evento.external.calendar ? `, em ${evento.external.calendar}` : ""}
                {evento.external.busy ? "" : "; não ocupa o horário"}
              </span>
            </p>
          ) : null}
          {evento.created_by_age ? (
            <p className="mt-1 flex items-center gap-1.5 text-sm text-muted">
              <IconAge className="h-3.5 w-3.5" />
              criado pelo Age
            </p>
          ) : null}
        </div>
      </div>

      {evento.description ? (
        <p className="whitespace-pre-wrap rounded-xl bg-surface px-3.5 py-3 text-sm leading-relaxed text-ink-2">
          {evento.description}
        </p>
      ) : null}

      {evento.external ? (
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1 border-t border-line pt-3 text-sm">
          <p className="min-w-0 flex-1 text-muted">Só se muda no Google.</p>
          {evento.external.link ? (
            <a
              href={evento.external.link}
              target="_blank"
              rel="noreferrer"
              className="elo inline-flex min-h-10 items-center"
            >
              Abrir no Google
            </a>
          ) : null}
        </div>
      ) : (
        <>
          <div className="space-y-1.5">
            <p className="text-sm font-semibold">O Age pode mover?</p>
            <SeletorDeFlex valor={evento.flexibility} onChange={onFlex} />
          </div>

          <div className="space-y-1.5">
            <p className="text-sm font-semibold">Cor</p>
            <SeletorDeCor valor={evento.color ?? null} onChange={onCor} />
          </div>

          {escolhendo ? (
            <div role="group" aria-label="Apagar até onde?" className="space-y-1.5">
              <p className="text-sm font-semibold">Apagar até onde?</p>
              <div className="flex flex-wrap gap-2">
                {ALCANCES.map(([alcance, rotulo]) => (
                  <Button
                    key={alcance}
                    variant="secondary"
                    size="sm"
                    disabled={ocupado}
                    onClick={() => onApagar(alcance)}
                  >
                    {rotulo}
                  </Button>
                ))}
              </div>
            </div>
          ) : null}

          <div className="flex items-center gap-2 border-t border-line pt-3">
            <Button
              variant="danger"
              size="sm"
              aria-expanded={evento.series_id ? escolhendo : undefined}
              onClick={() =>
                evento.series_id ? setEscolhendo((v) => !v) : onApagar("este")
              }
              disabled={ocupado}
            >
              <IconTrash className="h-3.5 w-3.5" />
              Apagar
            </Button>
            <span className="flex-1" />
            <Button variant="ghost" size="sm" onClick={onDuplicar} disabled={ocupado}>
              Duplicar
            </Button>
            <Button variant="secondary" size="sm" onClick={onEditar} disabled={ocupado}>
              <IconEdit className="h-3.5 w-3.5" />
              Editar
            </Button>
          </div>
        </>
      )}
    </div>
  );
}
