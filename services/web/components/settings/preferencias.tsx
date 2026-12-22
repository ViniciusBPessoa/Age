"use client";

/** Aparência, conexões e como o Age agenda. */

import { SeletorDeTema } from "@/components/seletor-de-tema";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import {
  Checkbox,
  Badge,
  Field,
  IconCalendar,
  IconTasks,
  Input,
  LoadError,
  Select,
  Spinner,
} from "@/components/ui";
import { api } from "@/lib/api-client";
import type {
  AutonomyLevel,
  CalendarRef,
  Preferences,
  Target,
  TaskListRef,
} from "@/lib/types";
import { ConexaoDoPomodoro } from "@/components/settings/pomodoro";
import { Section, Bloco } from "@/components/settings/secao";

const TARGET_LABEL: Record<Target, string> = {
  event: "Agenda: com hora marcada",
  task: "Lista: sem ocupar horário",
  both: "Ambos: tarefa e bloco de tempo",
  ask: "Perguntar a cada vez",
};

const AUTONOMY_LABEL: Record<AutonomyLevel, string> = {
  propose: "Sempre propor e esperar aprovação",
  auto_create: "Criar sozinho o que não tem conflito",
  auto_all: "Criar e remanejar sozinho",
};

// ---------------------------------------------------------------
/**
 * Aparência: claro, escuro ou seguir o sistema.
 *
 * Fica nas configurações, além do botão rápido da barra lateral,
 * porque é onde a pessoa procura quando quer fixar a escolha.
 */
export function AppearanceSection() {
  return (
    <Section
      title="Aparência"
      description="O Age segue o tema do seu aparelho, ou fica sempre claro ou sempre escuro."
    >
      <Bloco>
        <SeletorDeTema className="w-full sm:w-auto" />
      </Bloco>
    </Section>
  );
}

// ---------------------------------------------------------------
export function ConnectionsSection({ timezone }: { timezone: string }) {
  const calendars = useQuery({
    queryKey: ["calendars"],
    queryFn: () => api.get<CalendarRef[]>("/calendar/calendars"),
  });

  const lists = useQuery({
    queryKey: ["task-lists"],
    queryFn: () => api.get<TaskListRef[]>("/tasks/lists"),
  });

  return (
    <Section title="Conexões">
      <div>
        {(calendars.data ?? []).map((calendar) => (
          <Bloco
            key={calendar.id}
            className="flex flex-wrap items-center gap-x-3 gap-y-1 py-3.5"
          >
            <span className="flex items-center gap-2 text-sm font-semibold">
              <IconCalendar className="text-muted" />
              {calendar.name}
            </span>
            {calendar.is_primary ? <Badge>principal</Badge> : null}
            {calendar.writable ? (
              <Badge tone="ok">leitura e escrita</Badge>
            ) : (
              <Badge tone="warn">só leitura</Badge>
            )}
          </Bloco>
        ))}

        {(lists.data ?? []).map((list) => (
          <Bloco
            key={list.id}
            className="flex flex-wrap items-center gap-x-3 gap-y-1 py-3.5"
          >
            <span className="flex items-center gap-2 text-sm font-semibold">
              <IconTasks className="text-muted" />
              {list.name}
            </span>
            {list.is_default ? <Badge>padrão</Badge> : null}
          </Bloco>
        ))}

        <ConexaoDoPomodoro timezone={timezone} />

        {/* Dito na cara em vez de um botão que não funciona: §8.1 põe
            "conectar Google →" na tela, mas o adaptador foi adiado de
            propósito (a suíte de contrato existe e o espera). Um botão
            morto seria pior que a ausência honesta. */}
        <Bloco className="py-3.5">
          <p className="text-sm">Google Calendar e Google Tasks</p>
          <p className="mt-1 text-sm leading-relaxed text-muted">
            Ainda não nesta versão. A agenda e a lista do Age já fazem tudo o que o
            produto descreve, e quando o Google entrar, o que você criou continua onde
            está.
          </p>
        </Bloco>
      </div>
    </Section>
  );
}

// ---------------------------------------------------------------
export function SchedulingSection() {
  const queryClient = useQueryClient();
  const [saved, setSaved] = useState(false);

  const preferences = useQuery({
    queryKey: ["preferences"],
    queryFn: () => api.get<Preferences>("/preferences"),
  });

  const save = useMutation({
    mutationFn: (patch: Partial<Preferences>) =>
      api.put<Preferences>("/preferences", patch),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["preferences"] });
      setSaved(true);
      setTimeout(() => setSaved(false), 2500);
    },
  });

  if (preferences.isLoading) {
    return (
      <Section title="Agendamento">
        <p className="text-sm text-muted">
          <Spinner /> carregando…
        </p>
      </Section>
    );
  }

  const current = preferences.data;
  if (!current) {
    return (
      <Section title="Agendamento">
        <LoadError
          message="Não consegui carregar suas preferências."
          onRetry={() => void preferences.refetch()}
        />
      </Section>
    );
  }

  return (
    <Section title="Agendamento">
      <div className="space-y-5">
        {/* Camada 1 de §5.7.2. */}
        <Field
          label="Destino padrão"
          htmlFor="p-target"
          hint="A conversa pode mudar isto, e uma mensagem pode mudar de novo. Este é o ponto de partida."
        >
          <Select
            id="p-target"
            value={current.default_target}
            onChange={(e) => save.mutate({ default_target: e.target.value as Target })}
          >
            {(Object.keys(TARGET_LABEL) as Target[]).map((value) => (
              <option key={value} value={value}>
                {TARGET_LABEL[value]}
              </option>
            ))}
          </Select>
        </Field>

        <Field
          label="Autonomia"
          htmlFor="p-autonomy"
          hint="Quanto o Age pode fazer sem perguntar."
        >
          <Select
            id="p-autonomy"
            value={current.autonomy_level}
            onChange={(e) =>
              save.mutate({ autonomy_level: e.target.value as AutonomyLevel })
            }
          >
            {(Object.keys(AUTONOMY_LABEL) as AutonomyLevel[]).map((value) => (
              <option key={value} value={value}>
                {AUTONOMY_LABEL[value]}
              </option>
            ))}
          </Select>
        </Field>

        <div className="grid grid-cols-2 gap-3">
          <Field label="Sessão padrão (min)" htmlFor="p-session">
            <Input
              id="p-session"
              type="number"
              min={15}
              max={180}
              defaultValue={current.session_min}
              onBlur={(e) => {
                const value = Number(e.target.value);
                if (value !== current.session_min) save.mutate({ session_min: value });
              }}
            />
          </Field>

          <Field label="Sessão máxima (min)" htmlFor="p-session-max">
            <Input
              id="p-session-max"
              type="number"
              min={15}
              max={300}
              defaultValue={current.session_max}
              onBlur={(e) => {
                const value = Number(e.target.value);
                if (value !== current.session_max) save.mutate({ session_max: value });
              }}
            />
          </Field>

          <Field label="Pausa entre sessões (min)" htmlFor="p-break">
            <Input
              id="p-break"
              type="number"
              min={0}
              max={60}
              defaultValue={current.break_min}
              onBlur={(e) => {
                const value = Number(e.target.value);
                if (value !== current.break_min) save.mutate({ break_min: value });
              }}
            />
          </Field>

          <Field label="Máximo por dia (h)" htmlFor="p-cap">
            <Input
              id="p-cap"
              type="number"
              min={1}
              max={16}
              defaultValue={current.max_hours_per_day}
              onBlur={(e) => {
                const value = Number(e.target.value);
                if (value !== current.max_hours_per_day) {
                  save.mutate({ max_hours_per_day: value });
                }
              }}
            />
          </Field>
        </div>

        <label className="flex items-center gap-2 text-sm">
          <Checkbox
            checked={current.spaced_repetition_enabled}
            onChange={(e) =>
              save.mutate({ spaced_repetition_enabled: e.target.checked })
            }
          />
          Revisão espaçada nos planos de estudo
        </label>

        {/* A chave do custo fica aqui, e o painel que ela controla fica
            no Relatório: Configurações é onde se ajusta, Relatório é
            onde se olha número.

            Só aparece quando a instância permite. Com
            `cost_display_enabled` desligado, oferecer o controle seria
            mentir — a pessoa marcaria a caixa e nada apareceria. */}
        {current.show_cost_usd !== undefined ? (
          <label className="flex items-start gap-2 text-sm">
            <Checkbox
              checked={current.show_cost_usd}
              onChange={(e) => save.mutate({ show_cost_usd: e.target.checked })}
            />
            <span>
              Mostrar custo em dinheiro
              <span className="mt-0.5 block text-sm text-muted">
                Desligado, o Relatório e o chat continuam mostrando o consumo em tokens
                — só o valor em dólar some.
              </span>
            </span>
          </label>
        ) : null}

        <label className="flex items-start gap-2 text-sm">
          <Checkbox
            checked={current.private_mode}
            onChange={(e) => save.mutate({ private_mode: e.target.checked })}
          />
          <span>
            Modo privado
            <span className="mt-0.5 block text-sm text-muted">
              Manda só o necessário ao provedor de LLM: títulos de evento viram
              &ldquo;ocupado&rdquo; (§9.3).
            </span>
          </span>
        </label>

        {saved ? (
          <p role="status" className="text-sm font-semibold text-ok">
            salvo
          </p>
        ) : null}
      </div>
    </Section>
  );
}
