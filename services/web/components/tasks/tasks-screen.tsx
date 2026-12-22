/**
 * A tela de tarefas: visão própria, agrupável, com o tempo reservado.
 *
 * O painel do topo é a resposta de §5.9.5 — "o que vence e não tem
 * tempo reservado", com a estimativa somada só do que não tem. Ela vem
 * pronta de `GET /tasks/overview`, em `summary_text`, e não é remontada
 * aqui: a frase é do domínio, e o backend a monta com os números que
 * ele mesmo cruzou.
 */

"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useMemo, useState } from "react";

import { PlanReviewNaAgenda } from "@/components/plan-review/plan-review";
import { ReserveTimeDialog } from "@/components/tasks/reserve-time-dialog";
import { EditarTarefaDialog } from "@/components/tasks/editar-tarefa-dialog";
import { TaskRow } from "@/components/tasks/task-list";
import {
  Alerta,
  Button,
  Checkbox,
  Dialog,
  Empty,
  Field,
  IconChevronDown,
  IconPlus,
  IconTasks,
  Input,
  LoadError,
  Numero,
  PageHeader,
  Select,
  SkeletonList,
  cx,
} from "@/components/ui";
import { RequestFailed, api } from "@/lib/api-client";
import { mensagemDeFalha, versoesVistas } from "@/lib/resultado-do-apply";
import { guardarAgrupamentoTarefas, lerAgrupamentoTarefas } from "@/lib/ultimo-lugar";
import { duration, range } from "@/lib/format";
import { usePedido } from "@/lib/pedido";
import type {
  ApplyResult,
  Plan,
  Priority,
  Reserved,
  Task,
  TaskListRef,
  TaskOverview,
} from "@/lib/types";

type GroupBy = "due" | "list" | "priority" | "horario" | "tema";

/** O que a busca pediu para abrir (`lib/pedido.ts`). */
export interface PedidoDeTarefas {
  nova?: boolean;
  tarefa?: string;
}

export function TasksScreen({
  timezone,
  pedido,
}: {
  timezone: string;
  pedido?: PedidoDeTarefas;
}) {
  const queryClient = useQueryClient();
  const [groupBy, setGroupByState] = useState<GroupBy>("due");
  /* Guarda quem está FECHADO, não quem está aberto: grupo novo (sessão
     que acabou de entrar, tema novo) nasce aberto, e não invisível. */
  const [fechados, setFechados] = useState<Set<string>>(new Set());

  /* A escolha lembrada entra DEPOIS do primeiro render. Ler no render
     daria divergência de hidratação, porque o servidor não tem
     `localStorage` — foi assim que a agenda quebrou uma vez. */
  useEffect(() => {
    const salvo = lerAgrupamentoTarefas();
    if (salvo !== null) setGroupByState(salvo);
  }, []);

  /* Toda troca passa por aqui para ser lembrada. Um `setGroupByState`
     solto noutro ponto voltaria a esquecer, e em silêncio. */
  const setGroupBy = useCallback((proximo: GroupBy) => {
    setGroupByState(proximo);
    guardarAgrupamentoTarefas(proximo);
    // Trocar de agrupamento recomeça com tudo aberto: os ids do modo
    // anterior não querem dizer nada no novo.
    setFechados(new Set());
  }, []);

  const alternarGrupo = useCallback((id: string) => {
    setFechados((atual) => {
      const proximo = new Set(atual);
      if (!proximo.delete(id)) proximo.add(id);
      return proximo;
    });
  }, []);
  const [showDone, setShowDone] = useState(false);
  const [reserving, setReserving] = useState<Task | null>(null);
  const [editando, setEditando] = useState<Task | null>(null);
  const [creating, setCreating] = useState(false);
  async function abrirTarefa(id: string) {
    try {
      const todas = await queryClient.fetchQuery({
        queryKey: ["tasks", "todas"],
        queryFn: () => api.get<Task[]>("/tasks", { status: "all" }),
        staleTime: 30_000,
      });
      const achada = todas.find((t) => t.id === id);
      if (achada) setEditando(achada);
      else setApplyError("Essa tarefa não existe mais.");
    } catch (err) {
      setApplyError(
        err instanceof RequestFailed ? err.message : "Não consegui abrir essa tarefa.",
      );
    }
  }
  usePedido(pedido, ({ nova, tarefa }) => {
    if (nova) setCreating(true);
    if (tarefa) void abrirTarefa(tarefa);
  });
  // O plano que a reserva acabou de gerar, à espera de aprovação. Vive
  // aqui e não no diálogo porque o diálogo fecha: a revisão tem de
  // continuar na tela depois dele (§5.8 — nada entra sem aprovação, e
  // uma proposta que desaparece junto com o modal nunca é aprovada).
  const [pendingPlanId, setPendingPlanId] = useState<string | null>(null);
  const [applyError, setApplyError] = useState<string | null>(null);
  const [applying, setApplying] = useState(false);

  const lists = useQuery({
    queryKey: ["task-lists"],
    queryFn: () => api.get<TaskListRef[]>("/tasks/lists"),
  });

  const tasks = useQuery({
    queryKey: ["tasks", showDone],
    // `status`, não `include_done`: o parâmetro da rota tem `alias`
    // (`Query(alias="status")`), e mandar o nome do argumento Python
    // seria ignorado em silêncio — a lista viria sempre só com as
    // abertas e o checkbox não faria nada.
    queryFn: () => api.get<Task[]>("/tasks", { status: showDone ? "all" : "open" }),
  });

  const overview = useQuery({
    queryKey: ["tasks", "overview"],
    // 30 dias, e não os 7 do default. O painel desta tela é a resposta
    // de §5.9.5 ("o que vence e não tem tempo reservado"), e com
    // janela de uma semana a prova do fim do mês não apareceria —
    // justamente o prazo que importa para quem estuda. A rota permite
    // até 366 porque a consulta é por `due_date` indexado.
    queryFn: () => api.get<TaskOverview>("/tasks/overview", { horizon_days: 30 }),
  });

  const plan = useQuery({
    queryKey: ["plan", pendingPlanId],
    queryFn: () => api.get<Plan>(`/plans/${pendingPlanId}`),
    enabled: pendingPlanId !== null,
  });

  // O que o Age propôs para cada tarefa e ainda espera aprovação.
  const planos = useQuery({
    queryKey: ["plans", "proposed"],
    queryFn: () => api.get<Plan[]>("/plans", { status: "proposed" }),
  });
  const propostos = useMemo(() => horariosPropostos(planos.data), [planos.data]);

  function refresh() {
    void queryClient.invalidateQueries({ queryKey: ["plans"] });
    void queryClient.invalidateQueries({ queryKey: ["tasks"] });
  }

  const toggle = useMutation({
    mutationFn: (task: Task) =>
      api.post(`/tasks/${task.id}/${task.status === "done" ? "reopen" : "complete"}`),
    onSuccess: refresh,
  });

  const remove = useMutation({
    mutationFn: (task: Task) => api.del(`/tasks/${task.id}`),
    onSuccess: refresh,
  });

  async function applyPlan(itemIds: string[], confirmBlocking: boolean) {
    if (!pendingPlanId) return;
    setApplying(true);
    setApplyError(null);
    try {
      const result = await api.post<ApplyResult>(`/plans/${pendingPlanId}/apply`, {
        item_ids: itemIds,
        confirm_blocking: confirmBlocking,
        versoes: plan.data ? versoesVistas(plan.data) : undefined,
      });
      /*
       * O cartao so sai quando algo REALMENTE entrou.
       *
       * Aqui havia `setPendingPlanId(null)` incondicional e um aviso
       * preso a `manual_fix_needed`, que um FAILED nao preenche: era a
       * mesma falha muda que o chat tinha, e que deixava a pessoa com
       * o cartao sumido, nada reservado e nenhuma explicacao.
       */
      const aviso = mensagemDeFalha(result);
      if (result.applied_count > 0) setPendingPlanId(null);
      refresh();
      // A agenda mudou também: o bloco reservado é um evento.
      void queryClient.invalidateQueries({ queryKey: ["events"] });
      if (aviso !== null) setApplyError(aviso);
    } catch (err) {
      // A mensagem do servidor, quando existe: ela diz QUAL conflito
      // impediu, e trocar isso por uma frase generica foi o que fez a
      // pessoa clicar oito vezes sem saber o que havia de errado.
      setApplyError(
        err instanceof RequestFailed
          ? err.message
          : "Não consegui aplicar a reserva. Tente de novo.",
      );
      // Recusado porque a proposta mudou: a tela mostra a de agora.
      void queryClient.invalidateQueries({ queryKey: ["plan"] });
    } finally {
      setApplying(false);
    }
  }

  const groups = useMemo(
    () => groupTasks(tasks.data ?? [], groupBy, lists.data ?? [], timezone),
    [tasks.data, groupBy, lists.data, timezone],
  );

  return (
    <div className="min-h-dvh pb-20 md:pb-10">
      <PageHeader
        title="Tarefas"
        subtitle={
          overview.data
            ? `${overview.data.total_open} ${
                overview.data.total_open === 1 ? "aberta" : "abertas"
              }`
            : undefined
        }
        action={
          <div className="-ml-2.5 flex flex-1 items-center justify-between gap-2 sm:ml-0">
            <label htmlFor="group-by" className="sr-only">
              Agrupar por
            </label>
            <Select
              bare
              id="group-by"
              value={groupBy}
              onChange={(e) => setGroupBy(e.target.value as GroupBy)}
            >
              <option value="due">por prazo</option>
              <option value="horario">por horário</option>
              <option value="tema">por tema</option>
              <option value="list">por lista</option>
              <option value="priority">por prioridade</option>
            </Select>
            <Button variant="primary" onClick={() => setCreating(true)}>
              <IconPlus />
              Tarefa
            </Button>
          </div>
        }
      />

      <div className="pagina space-y-7 pt-2">
        {/* §5.9.5: o cruzamento que as duas portas habilitam. */}
        {overview.data && overview.data.total_open > 0 ? (
          <div>
            <p className="flex flex-wrap gap-x-7 gap-y-2">
              {overview.data.overdue.length > 0 ? (
                <Numero
                  valor={overview.data.overdue.length}
                  rotulo={overview.data.overdue.length === 1 ? "atrasada" : "atrasadas"}
                  tom="danger"
                />
              ) : null}
              {overview.data.due_soon.length > 0 ? (
                <Numero
                  valor={overview.data.due_soon.length}
                  rotulo="vence em breve"
                  tom="warn"
                />
              ) : null}
              {overview.data.without_due_count > 0 ? (
                <Numero valor={overview.data.without_due_count} rotulo="sem prazo" />
              ) : null}
            </p>
            {overview.data.estimated_minutes_unscheduled > 0 ? (
              <p className="mt-2 text-sm text-muted">
                {duration(overview.data.estimated_minutes_unscheduled)} de trabalho
                estimado sem horário marcado.
              </p>
            ) : null}
          </div>
        ) : null}

        {plan.data && plan.data.status === "proposed" ? (
          <PlanReviewNaAgenda
            plan={plan.data}
            timezone={timezone}
            applying={applying}
            onApply={applyPlan}
            onReject={async () => {
              /*
               * O erro aparece, e `setPendingPlanId(null)` só acontece
               * se o servidor confirmou.
               *
               * Havia um `.catch(() => undefined)` aqui, o mesmo
               * padrão que escondeu oito respostas 404 na tela de
               * conversa. Com ele, um `reject` que falhasse parecia ter
               * dado certo: o cartão saía da tela e a proposta
               * continuava pendente no banco, reaparecendo depois sem
               * explicação.
               */
              try {
                await api.post(`/plans/${plan.data.id}/reject`);
                setPendingPlanId(null);
              } catch (err) {
                setApplyError(
                  err instanceof RequestFailed
                    ? err.message
                    : "Não consegui descartar a reserva. Tente de novo.",
                );
              }
            }}
          />
        ) : null}

        {applyError ? <Alerta>{applyError}</Alerta> : null}

        {tasks.isError ? (
          <LoadError
            message="Não consegui carregar sua lista."
            onRetry={() => void tasks.refetch()}
          />
        ) : tasks.isLoading ? (
          <SkeletonList rows={4} />
        ) : (tasks.data?.length ?? 0) === 0 ? (
          <Empty
            title="Nada na lista."
            action={
              <Button variant="primary" onClick={() => setCreating(true)}>
                <IconPlus />
                Criar a primeira
              </Button>
            }
          >
            Dá para pedir no chat também — &ldquo;preciso pagar o IPVA até dia 30&rdquo;
            vira tarefa com prazo.
          </Empty>
        ) : (
          groups.map((group) => {
            const aberto = !fechados.has(group.id);
            return (
              <section key={group.id}>
                <button
                  onClick={() => alternarGrupo(group.id)}
                  aria-expanded={aberto}
                  aria-controls={`grupo-${group.id}`}
                  className="flex min-h-[2.5rem] w-full items-center gap-2 text-left"
                >
                  <IconChevronDown
                    className={cx(
                      "h-3.5 w-3.5 text-muted transition-transform duration-200",
                      !aberto && "-rotate-90",
                    )}
                  />
                  {/* Quem encolhe é o TÍTULO, não a hora. No celular o
                      cabeçalho saía "segunda 19/10..." com a hora
                      cortada, porque o `truncate` estava na hora e o
                      título longo tomava a linha inteira. A hora é o
                      que este cabeçalho existe para dizer: é por ela
                      que a pessoa sabe o que faz nesta sessão. */}
                  <span className="min-w-0 truncate font-voz text-lg">
                    {group.label}
                  </span>
                  {group.meta ? (
                    <span className="tnum shrink-0 text-sm text-muted">
                      {group.meta}
                    </span>
                  ) : null}
                  <span className="tnum text-sm text-muted">{group.tasks.length}</span>
                </button>
                {aberto ? (
                  <ul id={`grupo-${group.id}`} className="border-t border-line">
                    {group.tasks.map((task) => (
                      <TaskRow
                        key={task.id}
                        task={task}
                        timezone={timezone}
                        busy={toggle.isPending || remove.isPending}
                        omitir={
                          groupBy === "tema"
                            ? { tema: group.label }
                            : groupBy === "horario"
                              ? { bloco: group.id }
                              : undefined
                        }
                        proposto={propostos.get(task.id)}
                        onToggle={(t) => toggle.mutate(t)}
                        onSchedule={setReserving}
                        onDelete={(t) => remove.mutate(t)}
                        onEdit={setEditando}
                      />
                    ))}
                  </ul>
                ) : null}
              </section>
            );
          })
        )}

        <label className="flex min-h-[2.5rem] w-fit cursor-pointer items-center gap-2.5 text-sm text-muted transition-colors hover:text-ink">
          <Checkbox
            checked={showDone}
            onChange={(e) => setShowDone(e.target.checked)}
          />
          mostrar concluídas
        </label>
      </div>

      {editando ? (
        <EditarTarefaDialog task={editando} onClose={() => setEditando(null)} />
      ) : null}

      {reserving ? (
        <ReserveTimeDialog
          task={reserving}
          timezone={timezone}
          onClose={() => setReserving(null)}
          onDone={(planId) => {
            setReserving(null);
            setPendingPlanId(planId);
            void queryClient.invalidateQueries({ queryKey: ["plans"] });
          }}
        />
      ) : null}

      <CreateTaskDialog
        open={creating}
        lists={lists.data ?? []}
        onClose={() => setCreating(false)}
        onDone={() => {
          setCreating(false);
          refresh();
        }}
      />
    </div>
  );
}

// ---------------------------------------------------------------
/**
 * O horário proposto de cada tarefa, pelo id dela.
 *
 * Reservar tempo cria um par: o item da tarefa e o do evento, ligados
 * por `links` (§5.7.1). A tarefa traz o id, o evento traz o horário.
 */
export function horariosPropostos(
  planos: Plan[] | undefined,
): Map<string, { start: string; end: string }> {
  const out = new Map<string, { start: string; end: string }>();
  for (const plano of Array.isArray(planos) ? planos : []) {
    if (plano.is_expired) continue;
    const porId = new Map(plano.items.map((i) => [i.id, i]));
    for (const item of plano.items) {
      if (item.target !== "task" || item.status !== "pending") continue;
      const tarefa = (item.after ?? item.before) as { id?: string } | null;
      if (!tarefa?.id) continue;
      for (const ligado of item.links) {
        const evento = porId.get(ligado)?.after as
          | { start?: string; end?: string }
          | null
          | undefined;
        if (evento?.start && evento.end) {
          out.set(tarefa.id, { start: evento.start, end: evento.end });
        }
      }
    }
  }
  return out;
}

export interface Group {
  /* `id` e não `label` como chave do React: duas sessões do mesmo
     assunto se chamam igual ("Estudo: Funções em Python"), e com o
     rótulo por chave elas colapsariam numa só. */
  id: string;
  label: string;
  /** A hora da sessão, no cabeçalho do grupo. */
  meta?: string;
  tasks: Task[];
}

/** O bloco mais cedo de uma tarefa, para ordenar e para datar. */
function primeiroBloco(task: Task) {
  return [...task.reserved].sort((a, b) => a.start.localeCompare(b.start))[0];
}

/**
 * "quinta 15/10 · 09:15–12:15" para o cabeçalho do grupo.
 *
 * Só `range`, sem `dateOf` na frente: `range` já começa por `dayOf`,
 * que é "EEE dd/MM". Com os dois o cabeçalho saía "19/10 · segunda
 * 19/10 · 12:15–13:15", com a data duas vezes na mesma linha. Nenhum
 * teste pegava: a asserção era `toContain("16:15")`, que passa com a
 * data repetida. Só apareceu vendo a tela com os blocos de verdade.
 */
function quandoFoi(bloco: Reserved, timezone: string): string {
  return range(bloco.start, bloco.end, timezone);
}

export function groupTasks(
  tasks: Task[],
  groupBy: GroupBy,
  lists: TaskListRef[],
  timezone: string,
): Group[] {
  if (groupBy === "horario") {
    /* Agrupa pelo bloco reservado. Não precisa de nada novo do
       servidor: `task.reserved` já vem em `GET /tasks`, e já é
       desenhado dentro de cada item. */
    const porBloco = new Map<string, { bloco: Reserved; tasks: Task[] }>();
    const semHorario: Task[] = [];

    for (const task of tasks) {
      if (task.reserved.length === 0) {
        semHorario.push(task);
        continue;
      }
      /* Uma tarefa em dois blocos aparece nos dois, de propósito: a
         pergunta desta visão é "o que eu faço nesta hora?", e esconder
         a tarefa no segundo bloco faria aquela sessão parecer mais
         vazia do que é. */
      for (const bloco of task.reserved) {
        const atual = porBloco.get(bloco.event_ref_id);
        if (atual) {
          atual.tasks.push(task);
        } else {
          porBloco.set(bloco.event_ref_id, { bloco, tasks: [task] });
        }
      }
    }

    const grupos: Group[] = [...porBloco.entries()]
      .sort((a, b) => a[1].bloco.start.localeCompare(b[1].bloco.start))
      .map(([id, { bloco, tasks: items }]) => ({
        id,
        label: bloco.title,
        meta: quandoFoi(bloco, timezone),
        tasks: items,
      }));

    // Sempre por último: é o balde de quem ainda precisa de horário.
    if (semHorario.length > 0) {
      grupos.push({ id: "sem-horario", label: "Sem horário", tasks: semHorario });
    }
    return grupos;
  }

  if (groupBy === "tema") {
    /* O tema é a PRIMEIRA etiqueta, por convenção: é o que o Age grava
       quando monta uma checklist. As outras etiquetas seguem sendo
       etiquetas, e continuam aparecendo no item. */
    const porTema = new Map<string, Task[]>();
    const semTema: Task[] = [];

    for (const task of tasks) {
      const tema = task.labels[0];
      if (!tema) {
        semTema.push(task);
        continue;
      }
      porTema.set(tema, [...(porTema.get(tema) ?? []), task]);
    }

    const grupos: Group[] = [...porTema.entries()]
      .sort((a, b) => a[0].localeCompare(b[0], "pt-BR"))
      .map(([tema, items]) => ({
        id: `tema:${tema}`,
        label: tema,
        /* Dentro do tema, a ordem é a do relógio: é o que responde "já
           passei do que deveria ter aprendido?". Quem ainda não tem
           sessão vai para o fim, porque não dá para dizer se atrasou. */
        tasks: [...items].sort((a, b) => {
          const pa = primeiroBloco(a)?.start;
          const pb = primeiroBloco(b)?.start;
          if (!pa && !pb) return 0;
          if (!pa) return 1;
          if (!pb) return -1;
          return pa.localeCompare(pb);
        }),
      }));

    if (semTema.length > 0) {
      grupos.push({ id: "sem-tema", label: "Sem tema", tasks: semTema });
    }
    return grupos;
  }

  if (groupBy === "list") {
    const byList = new Map<string, Task[]>();
    for (const task of tasks) {
      const key = lists.find((l) => l.id === task.list_id)?.name ?? "Outra lista";
      byList.set(key, [...(byList.get(key) ?? []), task]);
    }
    return [...byList.entries()].map(([label, items]) => ({
      id: `lista:${label}`,
      label,
      tasks: items,
    }));
  }

  if (groupBy === "priority") {
    const order: (Priority | "none")[] = ["urgent", "high", "normal", "low", "none"];
    const labels: Record<string, string> = {
      urgent: "Urgente",
      high: "Alta",
      normal: "Normal",
      low: "Baixa",
      none: "Sem prioridade",
    };
    return order
      .map((key) => ({
        id: `prioridade:${key}`,
        label: labels[key],
        tasks: tasks.filter((t) => (t.priority ?? "none") === key),
      }))
      .filter((group) => group.tasks.length > 0);
  }

  // Por prazo: a ordem de §8.1 — atrasadas, vencendo, depois o resto.
  // `is_overdue` vem do backend; agrupar por ele aqui é só leitura.
  const overdue = tasks.filter((t) => t.is_overdue && t.status !== "done");
  const withDue = tasks.filter(
    (t) => !t.is_overdue && (t.due_at ?? t.due_date) && t.status !== "done",
  );
  const noDue = tasks.filter((t) => !(t.due_at ?? t.due_date) && t.status !== "done");
  const done = tasks.filter((t) => t.status === "done");

  return [
    { id: "atrasadas", label: "Atrasadas", tasks: overdue },
    { id: "com-prazo", label: "Com prazo", tasks: withDue },
    { id: "sem-prazo", label: "Sem prazo", tasks: noDue },
    { id: "concluidas", label: "Concluídas", tasks: done },
  ].filter((group) => group.tasks.length > 0);
}

// ---------------------------------------------------------------
function CreateTaskDialog({
  open,
  lists,
  onClose,
  onDone,
}: {
  open: boolean;
  lists: TaskListRef[];
  onClose: () => void;
  onDone: () => void;
}) {
  const [title, setTitle] = useState("");
  const [dueDate, setDueDate] = useState("");
  const [priority, setPriority] = useState<Priority | "">("");
  const [estimated, setEstimated] = useState("");
  const [error, setError] = useState<string | null>(null);

  const create = useMutation({
    mutationFn: () =>
      api.post<Task>("/tasks", {
        title: title.trim(),
        due_date: dueDate || undefined,
        priority: priority || undefined,
        estimated_min: estimated ? Number(estimated) : undefined,
        list_id: lists.find((l) => l.is_default)?.id,
      }),
    onSuccess: () => {
      setTitle("");
      setDueDate("");
      setPriority("");
      setEstimated("");
      setError(null);
      onDone();
    },
    onError: () => setError("Não consegui criar. Tente de novo."),
  });

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title="Nova tarefa"
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            Cancelar
          </Button>
          <Button
            variant="primary"
            loading={create.isPending}
            disabled={title.trim().length === 0}
            onClick={() => create.mutate()}
          >
            Criar
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        <Field label="O quê" htmlFor="t-title" error={error}>
          <Input
            id="t-title"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            maxLength={500}
            autoFocus
          />
        </Field>

        <div className="grid grid-cols-2 gap-3">
          <Field label="Prazo" htmlFor="t-due">
            <Input
              id="t-due"
              type="date"
              value={dueDate}
              onChange={(e) => setDueDate(e.target.value)}
            />
          </Field>

          <Field label="Prioridade" htmlFor="t-prio">
            <Select
              id="t-prio"
              value={priority}
              onChange={(e) => setPriority(e.target.value as Priority | "")}
            >
              <option value="">normal</option>
              <option value="low">baixa</option>
              <option value="high">alta</option>
              <option value="urgent">urgente</option>
            </Select>
          </Field>
        </div>

        <Field
          label="Quanto tempo leva"
          htmlFor="t-est"
          hint="Em minutos. É o que permite responder se cabe na semana."
        >
          <Input
            id="t-est"
            type="number"
            min={1}
            max={1440}
            value={estimated}
            onChange={(e) => setEstimated(e.target.value)}
            placeholder="90"
          />
        </Field>
      </div>
    </Dialog>
  );
}
