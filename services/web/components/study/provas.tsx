/**
 * As provas que vêm (§5.11), na ordem em que pedem estudo.
 *
 * A ordem e o motivo vêm do servidor: a mesma conta que o Age cita na
 * conversa, para a tela e a resposta nunca discordarem.
 */

"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import {
  Alerta,
  Button,
  Dialog,
  Field,
  IconEdit,
  IconPlus,
  Input,
  LoadError,
  SkeletonList,
  cx,
} from "@/components/ui";
import { RequestFailed, api } from "@/lib/api-client";
import { campoDataHora, dayOf, moment } from "@/lib/format";
import type { Exam } from "@/lib/types";

function faltam(dias: number): string {
  if (dias === 0) return "hoje";
  if (dias === 1) return "amanhã";
  return `${dias} dias`;
}

export function Provas({
  timezone,
  criando,
  onCriar,
  onFechar,
}: {
  timezone: string;
  criando: boolean;
  onCriar: () => void;
  onFechar: () => void;
}) {
  const [editando, setEditando] = useState<Exam | null>(null);
  const provas = useQuery({
    queryKey: ["study", "exams"],
    queryFn: () => api.get<Exam[]>("/study/exams"),
  });
  const lista = provas.data ?? [];

  return (
    <section>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-xl">Provas</h2>
        <Button size="sm" variant="secondary" onClick={onCriar}>
          <IconPlus className="h-3.5 w-3.5" />
          Nova prova
        </Button>
      </div>

      {provas.isError ? (
        <LoadError
          message="Não consegui carregar suas provas."
          onRetry={() => void provas.refetch()}
        />
      ) : provas.isLoading ? (
        <SkeletonList rows={2} />
      ) : lista.length === 0 ? (
        <p className="mt-2 max-w-[36rem] text-sm leading-relaxed text-muted">
          Cadastre a matéria, a data e quanto vale. O Age conta os dias, usa a data como
          prazo do estudo e diz qual estudar primeiro.
        </p>
      ) : (
        <>
          {lista.length > 1 ? (
            <p className="mt-1 text-sm text-muted">
              A primeira é a que mais pede estudo agora.
            </p>
          ) : null}
          <ol className="mt-2 border-t border-line">
            {lista.map((prova) => (
              <li
                key={prova.id}
                className="flex flex-wrap items-center gap-x-5 gap-y-1 border-b border-line py-3"
              >
                <p
                  className={cx(
                    "tnum w-20 shrink-0 text-lg font-semibold",
                    prova.days_left <= 7 && "text-warn",
                  )}
                >
                  {faltam(prova.days_left)}
                </p>
                <div className="min-w-[12rem] flex-1">
                  <p className="text-md font-semibold leading-snug [overflow-wrap:anywhere]">
                    {prova.subject}
                  </p>
                  <p className="tnum mt-0.5 text-sm text-muted">
                    {prova.all_day
                      ? dayOf(prova.start, timezone)
                      : moment(prova.start, timezone)}
                    {prova.location ? `, ${prova.location}` : null}
                  </p>
                  <p className="tnum text-sm text-muted">{prova.reason}</p>
                </div>
                <Button
                  size="icon"
                  variant="quiet"
                  aria-label={`Editar a prova de ${prova.subject}`}
                  onClick={() => setEditando(prova)}
                >
                  <IconEdit />
                </Button>
              </li>
            ))}
          </ol>
        </>
      )}

      {criando || editando ? (
        <ProvaDialog
          key={editando?.id ?? "nova"}
          prova={editando}
          onClose={() => {
            setEditando(null);
            onFechar();
          }}
        />
      ) : null}
    </section>
  );
}

function ProvaDialog({ prova, onClose }: { prova: Exam | null; onClose: () => void }) {
  const queryClient = useQueryClient();
  const comeco = prova ? campoDataHora(prova.start) : "";
  const [materia, setMateria] = useState(prova?.subject ?? "");
  const [dia, setDia] = useState(comeco.slice(0, 10));
  const [de, setDe] = useState(prova && !prova.all_day ? comeco.slice(11) : "");
  const [ate, setAte] = useState(
    prova && !prova.all_day ? campoDataHora(prova.end).slice(11) : "",
  );
  const [peso, setPeso] = useState(prova?.weight != null ? String(prova.weight) : "");
  const [local, setLocal] = useState(prova?.location ?? "");

  function corpo() {
    const semHora = de === "";
    const inicio = new Date(`${dia}T${semHora ? "00:00" : de}`);
    const fim = semHora
      ? new Date(inicio.getFullYear(), inicio.getMonth(), inicio.getDate() + 1)
      : ate
        ? new Date(`${dia}T${ate}`)
        : new Date(inicio.getTime() + 2 * 3_600_000);
    return {
      subject: materia.trim(),
      start: inicio.toISOString(),
      end: fim.toISOString(),
      all_day: semHora,
      weight: peso ? Number(peso) : null,
      location: local.trim(),
    };
  }

  function pronto() {
    onClose();
    void queryClient.invalidateQueries({ queryKey: ["study"] });
    void queryClient.invalidateQueries({ queryKey: ["events"] });
  }

  const salvar = useMutation({
    mutationFn: () =>
      prova
        ? api.patch<Exam>(`/study/exams/${prova.id}`, corpo())
        : api.post<Exam>("/study/exams", corpo()),
    onSuccess: pronto,
  });
  const apagar = useMutation({
    mutationFn: () => api.del(`/study/exams/${prova?.id}`),
    onSuccess: pronto,
  });

  const aoContrario = de !== "" && ate !== "" && ate <= de;
  const erro = salvar.error ?? apagar.error;
  const ocupado = salvar.isPending || apagar.isPending;

  return (
    <Dialog
      open
      onClose={onClose}
      title={prova ? "Editar prova" : "Nova prova"}
      description="Ela entra na agenda como compromisso fixo."
      footer={
        <>
          {prova ? (
            <Button
              variant="danger"
              className="mr-auto"
              loading={apagar.isPending}
              disabled={ocupado}
              onClick={() => apagar.mutate()}
            >
              Apagar
            </Button>
          ) : null}
          <Button variant="ghost" onClick={onClose}>
            Cancelar
          </Button>
          <Button
            type="submit"
            form="form-da-prova"
            variant="primary"
            loading={salvar.isPending}
            disabled={ocupado || !materia.trim() || !dia || aoContrario}
          >
            Salvar
          </Button>
        </>
      }
    >
      <form
        id="form-da-prova"
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          salvar.mutate();
        }}
      >
        {erro ? (
          <Alerta>
            {erro instanceof RequestFailed ? erro.message : "Não consegui salvar."}
          </Alerta>
        ) : null}
        <Field
          label="Matéria"
          htmlFor="prova-materia"
          hint="Use o mesmo nome do assunto em Estudo, para a data virar prazo dele."
        >
          <Input
            id="prova-materia"
            data-foco
            required
            maxLength={200}
            value={materia}
            onChange={(e) => setMateria(e.target.value)}
          />
        </Field>
        <div className="grid gap-4 sm:grid-cols-3">
          <Field label="Dia" htmlFor="prova-dia">
            <Input
              id="prova-dia"
              type="date"
              required
              value={dia}
              onChange={(e) => setDia(e.target.value)}
            />
          </Field>
          <Field label="Começa" htmlFor="prova-de" hint="Vazio se não souber.">
            <Input
              id="prova-de"
              type="time"
              value={de}
              onChange={(e) => setDe(e.target.value)}
            />
          </Field>
          <Field
            label="Termina"
            htmlFor="prova-ate"
            error={aoContrario ? "Precisa ser depois do começo." : null}
            hint="Vazio conta 2h."
          >
            <Input
              id="prova-ate"
              type="time"
              disabled={!de}
              value={ate}
              onChange={(e) => setAte(e.target.value)}
            />
          </Field>
        </div>
        <div className="grid gap-4 sm:grid-cols-3">
          <Field label="Peso" htmlFor="prova-peso" hint="Opcional. Só para comparar.">
            <Input
              id="prova-peso"
              type="number"
              min={0.1}
              max={100}
              step="any"
              inputMode="decimal"
              value={peso}
              onChange={(e) => setPeso(e.target.value)}
            />
          </Field>
          <Field label="Local" htmlFor="prova-local" className="sm:col-span-2">
            <Input
              id="prova-local"
              maxLength={300}
              value={local}
              onChange={(e) => setLocal(e.target.value)}
            />
          </Field>
        </div>
      </form>
    </Dialog>
  );
}
