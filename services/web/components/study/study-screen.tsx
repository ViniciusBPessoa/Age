/**
 * Painel de estudo (§8.1).
 *
 * "Assuntos com barra de progresso, tópicos, sessões feitas/puladas,
 * prazo. Marcar sessão como feita realimenta as estimativas (§5.9.8)."
 *
 * A realimentação é o ponto, e é por isso que o campo "quanto tempo
 * levou de verdade" não é opcional por descuido: ele é o que faz a
 * próxima estimativa melhorar. Mas também não é obrigatório — pedir o
 * número exato a quem só quer marcar "feito" transformaria o caminho
 * rápido em formulário, e aí ninguém marca nada.
 */

"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import {
  Badge,
  Button,
  Dialog,
  Empty,
  Field,
  IconCheck,
  IconChevronDown,
  IconSkip,
  Input,
  LoadError,
  PageHeader,
  Progress,
  Select,
  SkeletonList,
  Spinner,
  cx,
} from "@/components/ui";
import { Provas } from "@/components/study/provas";
import { api } from "@/lib/api-client";
import { dateOf, daysUntil, duration, percent, range } from "@/lib/format";
import { usePedido } from "@/lib/pedido";
import type { PendingSession, Subject, SubjectProgress } from "@/lib/types";

/**
 * O que o cabeçalho diz além do nome da tela.
 *
 * "Estudo" sozinho não informa nada, e era o que estava ali: as outras
 * telas dizem "5 abertas", esta não dizia nada. O que importa aqui é
 * quanto falta e qual prova vem primeiro — a pergunta que alguém faz
 * ao abrir a tela.
 */
function resumoDosAssuntos(
  subjects: Subject[] | undefined,
  timezone: string,
): string | undefined {
  if (!subjects || subjects.length === 0) return undefined;

  const feitas = subjects.reduce((n, s) => n + s.sessions_done, 0);
  const total = subjects.reduce((n, s) => n + s.sessions_planned, 0);
  const partes = [
    `${subjects.length} ${subjects.length === 1 ? "assunto" : "assuntos"}`,
  ];
  if (total > 0) partes.push(`${feitas} de ${total} sessões feitas`);

  // A prova mais próxima ainda por vir. Passada não serve de alerta.
  const proxima = subjects
    .filter((s) => s.deadline && daysUntil(s.deadline, timezone) >= 0)
    .sort((a, b) => (a.deadline! < b.deadline! ? -1 : 1))[0];
  if (proxima?.deadline) {
    const dias = daysUntil(proxima.deadline, timezone);
    const quando = dias === 0 ? "hoje" : dias === 1 ? "amanhã" : `em ${dias} dias`;
    partes.push(`${proxima.name} ${quando}`);
  }

  return partes.join(", ");
}

export function StudyScreen({
  timezone,
  pedido,
}: {
  timezone: string;
  /** O que a busca pediu para abrir (`lib/pedido.ts`). */
  pedido?: { prova: "nova" };
}) {
  const [novaProva, setNovaProva] = useState(false);
  usePedido(pedido, () => setNovaProva(true));
  const queryClient = useQueryClient();
  const [marking, setMarking] = useState<PendingSession | null>(null);
  const [open, setOpen] = useState<string | null>(null);

  const subjects = useQuery({
    queryKey: ["study", "subjects"],
    queryFn: () => api.get<Subject[]>("/study/subjects"),
  });

  const pending = useQuery({
    queryKey: ["study", "pending"],
    queryFn: () => api.get<PendingSession[]>("/study/sessions/pending"),
  });

  const progress = useQuery({
    queryKey: ["study", "progress", open],
    queryFn: () => api.get<SubjectProgress>(`/study/subjects/${open}`),
    enabled: open !== null,
  });

  function refresh() {
    void queryClient.invalidateQueries({ queryKey: ["study"] });
  }

  return (
    <div className="min-h-dvh pb-20 md:pb-10">
      <PageHeader
        title="Estudo"
        subtitle={resumoDosAssuntos(subjects.data, timezone)}
        action={
          pending.data && pending.data.length > 0 ? (
            <Badge tone="warn">{pending.data.length} sem marcar</Badge>
          ) : undefined
        }
      />

      <div className="pagina space-y-10 pt-4">
        {/* Marcação rápida (§8.1): "abrir o chat para dizer 'fui à
            academia' é atrito demais". Fica no topo porque é a ação com
            prazo — sessão de ontem não marcada hoje não é marcada
            nunca, e aí a recalibração de §5.9.8 perde o insumo. */}
        {pending.data && pending.data.length > 0 ? (
          <section>
            {/* A pergunta sozinha não diz por que está sendo feita, e
                o motivo é o que convence alguém a responder: sem a
                marcação, a estimativa não se recalibra (§5.9.8). */}
            <h2 className="text-xl">Como foi?</h2>
            <p className="text-sm text-muted">
              Marcar ajusta a estimativa das próximas sessões.
            </p>
            <ul className="mt-2 border-t border-line">
              {pending.data.map((session) => (
                <li
                  key={session.id}
                  className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-line py-3"
                >
                  <div className="min-w-[14rem] flex-1">
                    <p className="text-md font-semibold leading-snug">
                      {session.topic}
                      {session.of_parts && session.of_parts > 1 ? (
                        <span className="font-normal text-muted">
                          , parte {session.part}/{session.of_parts}
                        </span>
                      ) : null}
                    </p>
                    <p className="mt-0.5 flex flex-wrap gap-x-3 text-sm text-muted">
                      <span>{session.subject}</span>
                      <span className="tnum">
                        {range(
                          session.scheduled_start,
                          session.scheduled_end,
                          timezone,
                        )}
                      </span>
                      {session.focused_min > 0 ? (
                        <span className="tnum">
                          {duration(session.focused_min)} de foco
                        </span>
                      ) : null}
                    </p>
                  </div>
                  <div className="flex gap-2">
                    <Button
                      size="sm"
                      variant="secondary"
                      onClick={() => setMarking(session)}
                    >
                      <IconCheck />
                      feito
                    </Button>
                    <MarkSkipped session={session} onDone={refresh} />
                  </div>
                </li>
              ))}
            </ul>
          </section>
        ) : null}

        <Provas
          timezone={timezone}
          criando={novaProva}
          onCriar={() => setNovaProva(true)}
          onFechar={() => setNovaProva(false)}
        />

        <section>
          <h2 className="text-xl">Assuntos</h2>

          {subjects.isError ? (
            <LoadError
              message="Não consegui carregar seus assuntos."
              onRetry={() => void subjects.refetch()}
            />
          ) : subjects.isLoading ? (
            <SkeletonList rows={3} />
          ) : (subjects.data?.length ?? 0) === 0 ? (
            <Empty title="Nenhum plano de estudo ainda.">
              Peça no chat: &ldquo;preciso estudar cálculo II, prova dia 20&rdquo;. O
              Age decompõe em sessões, respeita pré-requisitos e distribui com revisão
              espaçada.
            </Empty>
          ) : (
            <ul className="mt-1">
              {subjects.data?.map((subject) => (
                <SubjectCard
                  key={subject.id}
                  subject={subject}
                  timezone={timezone}
                  expanded={open === subject.id}
                  progress={open === subject.id ? progress.data : undefined}
                  onToggle={() =>
                    setOpen((current) => (current === subject.id ? null : subject.id))
                  }
                />
              ))}
            </ul>
          )}
        </section>
      </div>

      {marking ? (
        <MarkDoneDialog
          session={marking}
          onClose={() => setMarking(null)}
          onDone={() => {
            setMarking(null);
            refresh();
          }}
        />
      ) : null}
    </div>
  );
}

// ---------------------------------------------------------------
function SubjectCard({
  subject,
  timezone,
  expanded,
  progress,
  onToggle,
}: {
  subject: Subject;
  timezone: string;
  expanded: boolean;
  progress?: SubjectProgress;
  onToggle: () => void;
}) {
  const dias = subject.deadline ? daysUntil(subject.deadline, timezone) : null;
  return (
    <li className="border-b border-line">
      <button
        type="button"
        onClick={onToggle}
        aria-expanded={expanded}
        className="group w-full py-5 text-left"
      >
        <span className="flex flex-wrap items-baseline gap-x-4 gap-y-0.5">
          <span className="font-voz text-lg">{subject.name}</span>
          <span className="tnum text-sm text-muted">
            {subject.sessions_done} de {subject.sessions_planned} sessões feitas
          </span>
          {subject.deadline ? (
            <span
              className={cx(
                "tnum ml-auto text-sm",
                dias !== null && dias >= 0 && dias <= 7
                  ? "font-semibold text-warn"
                  : "text-muted",
              )}
            >
              prova {dateOf(subject.deadline, timezone)}
            </span>
          ) : null}
        </span>
        <span className="mt-3 flex items-center gap-3">
          <Trilho
            total={subject.sessions_planned}
            feitas={subject.sessions_done}
            rotulo={`Progresso de ${subject.name}`}
          />
          <IconChevronDown
            className={cx(
              "text-muted transition-transform duration-200",
              expanded && "rotate-180",
            )}
          />
        </span>
      </button>

      {expanded ? (
        <div className="animate-fade-in pb-6">
          {progress ? (
            <dl className="flex flex-wrap gap-x-9 gap-y-3">
              <Stat
                label="Tópicos"
                value={`${progress.topics_completed}/${progress.topics_total}`}
              />
              <Stat label="Feito" value={duration(progress.total_done_min)} />
              {progress.focused_min > 0 ? (
                <Stat label="Focado" value={duration(progress.focused_min)} />
              ) : null}
              <Stat label="Estimado" value={duration(progress.total_estimated_min)} />
              <Stat label="Puladas" value={String(progress.sessions_skipped)} />
              <Stat label="Concluído" value={percent(progress.completion)} />
            </dl>
          ) : (
            <p className="flex items-center gap-2 text-sm text-muted">
              <Spinner /> carregando…
            </p>
          )}
        </div>
      ) : null}
    </li>
  );
}

/**
 * As sessões planejadas, uma a uma: feita é janela fechada, a que falta
 * continua aberta. Acima de 30 viraria risco, e aí é barra corrida.
 */
function Trilho({
  total,
  feitas,
  rotulo,
}: {
  total: number;
  feitas: number;
  rotulo: string;
}) {
  if (total > 30 || total === 0) {
    return <Progress value={feitas} max={total} label={rotulo} className="flex-1" />;
  }
  return (
    <span
      role="progressbar"
      aria-label={rotulo}
      aria-valuenow={feitas}
      aria-valuemin={0}
      aria-valuemax={total}
      className="flex h-7 flex-1 gap-1 rounded-lg bg-wall p-1"
    >
      {Array.from({ length: total }).map((_, i) => (
        <span
          key={i}
          className={cx("flex-1 rounded-[4px]", i < feitas ? "bg-brand" : "bg-surface")}
        />
      ))}
    </span>
  );
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <dt className="text-sm text-muted">{label}</dt>
      <dd className="tnum text-lg font-semibold">{value}</dd>
    </div>
  );
}

// ---------------------------------------------------------------
function MarkSkipped({
  session,
  onDone,
}: {
  session: PendingSession;
  onDone: () => void;
}) {
  const mark = useMutation({
    mutationFn: () =>
      api.post(`/study/sessions/${session.id}/mark`, { status: "skipped" }),
    onSuccess: onDone,
  });

  return (
    <Button
      size="sm"
      variant="quiet"
      loading={mark.isPending}
      onClick={() => mark.mutate()}
    >
      {mark.isPending ? null : <IconSkip className="h-3.5 w-3.5" />}
      pulei
    </Button>
  );
}

function MarkDoneDialog({
  session,
  onClose,
  onDone,
}: {
  session: PendingSession;
  onClose: () => void;
  onDone: () => void;
}) {
  const planned = Math.round(
    (new Date(session.scheduled_end).getTime() -
      new Date(session.scheduled_start).getTime()) /
      60000,
  );
  // O que o Pomodoro mediu é melhor palpite que o planejado.
  const [actual, setActual] = useState(String(session.focused_min || planned));
  const [difficulty, setDifficulty] = useState("");

  const mark = useMutation({
    mutationFn: () =>
      api.post(`/study/sessions/${session.id}/mark`, {
        status: "done",
        actual_min: actual ? Number(actual) : undefined,
        difficulty: difficulty ? Number(difficulty) : undefined,
      }),
    onSuccess: onDone,
  });

  return (
    <Dialog
      open
      onClose={onClose}
      title={`Feito: ${session.topic}`}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            Cancelar
          </Button>
          <Button
            variant="primary"
            loading={mark.isPending}
            onClick={() => mark.mutate()}
          >
            Registrar
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        <Field
          label="Quanto tempo levou"
          htmlFor="actual"
          hint={`Planejado: ${duration(planned)}. É o que recalibra as próximas estimativas.`}
        >
          <Input
            id="actual"
            type="number"
            min={1}
            max={600}
            value={actual}
            onChange={(e) => setActual(e.target.value)}
          />
        </Field>

        <Field label="Dificuldade" htmlFor="difficulty" hint="Opcional.">
          <Select
            id="difficulty"
            value={difficulty}
            onChange={(e) => setDifficulty(e.target.value)}
          >
            <option value="">não dizer</option>
            <option value="1">1, tranquilo</option>
            <option value="2">2</option>
            <option value="3">3, na média</option>
            <option value="4">4</option>
            <option value="5">5, difícil</option>
          </Select>
        </Field>
      </div>
    </Dialog>
  );
}
