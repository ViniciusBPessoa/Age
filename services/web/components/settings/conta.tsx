"use client";

/** Perfil e aparelhos conectados. */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Button, Field, Input, Select } from "@/components/ui";
import { api, auth } from "@/lib/api-client";
import { moment } from "@/lib/format";
import type { Me, SessionInfo } from "@/lib/types";
import { Section, Bloco } from "@/components/settings/secao";

// ---------------------------------------------------------------
export function ProfileSection({ me }: { me: Me }) {
  const router = useRouter();
  const [name, setName] = useState(me.name ?? "");
  const [timezone, setTimezone] = useState(me.timezone);
  const [saved, setSaved] = useState(false);

  const save = useMutation({
    mutationFn: () =>
      api.patch<Me>("/auth/me", { name: name.trim() || null, timezone }),
    onSuccess: () => {
      setSaved(true);
      // `refresh()` e não só estado local: o fuso atravessa TODA a
      // interface (§9.5), e as telas o recebem do servidor. Sem
      // recarregar, a agenda continuaria desenhada no fuso antigo.
      router.refresh();
      setTimeout(() => setSaved(false), 2500);
    },
  });

  // A lista do browser, que é a fonte autoritativa de nomes de fuso
  // disponíveis no ambiente — datilografar "America/Sao_Paulo" errado
  // é fácil, e o backend recusaria com um 422 pouco explicativo.
  const zones =
    typeof Intl.supportedValuesOf === "function"
      ? Intl.supportedValuesOf("timeZone")
      : [me.timezone, "America/Sao_Paulo", "UTC"];

  return (
    <Section title="Perfil">
      <div className="space-y-5">
        <Field label="Nome" htmlFor="s-name">
          <Input
            id="s-name"
            value={name}
            onChange={(e) => setName(e.target.value)}
            maxLength={120}
          />
        </Field>

        <Field
          label="Fuso horário"
          htmlFor="s-tz"
          hint="Todo horário que o Age mostra e calcula usa este fuso."
        >
          <Select
            id="s-tz"
            value={timezone}
            onChange={(e) => setTimezone(e.target.value)}
          >
            {zones.map((zone) => (
              <option key={zone} value={zone}>
                {zone}
              </option>
            ))}
          </Select>
        </Field>

        <p className="text-sm text-muted">{me.email}</p>

        <div className="flex items-center gap-3">
          <Button
            variant="primary"
            size="sm"
            loading={save.isPending}
            onClick={() => save.mutate()}
          >
            Salvar
          </Button>
          {saved ? (
            <span role="status" className="text-sm font-semibold text-ok">
              salvo
            </span>
          ) : null}
        </div>
      </div>
    </Section>
  );
}

// ---------------------------------------------------------------
export function SessionsSection() {
  const router = useRouter();
  const queryClient = useQueryClient();

  const sessions = useQuery({
    queryKey: ["sessions"],
    queryFn: () => api.get<SessionInfo[]>("/auth/sessions"),
  });

  const revoke = useMutation({
    mutationFn: (id: string) => api.del(`/auth/sessions/${id}`),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["sessions"] }),
  });

  return (
    <Section title="Sessões ativas">
      <div>
        {sessions.data?.map((session) => (
          <Bloco
            key={session.id}
            className="flex flex-wrap items-center gap-x-3 gap-y-1 py-3.5"
          >
            <div className="min-w-0 flex-1">
              <p className="truncate text-sm">
                {session.device_label ?? "Dispositivo desconhecido"}
                {session.is_current ? (
                  <span className="ml-2 text-sm font-semibold text-ok">este</span>
                ) : null}
              </p>
              <p className="text-sm text-muted">
                {session.ip ?? "sem IP"} · criada {moment(session.created_at, "UTC")}
              </p>
            </div>
            {!session.is_current ? (
              <Button
                size="sm"
                variant="ghost"
                onClick={() => revoke.mutate(session.id)}
              >
                encerrar
              </Button>
            ) : null}
          </Bloco>
        ))}

        <Button
          size="sm"
          variant="secondary"
          onClick={async () => {
            await auth.logout().catch(() => undefined);
            router.replace("/login");
          }}
        >
          Sair desta sessão
        </Button>
      </div>
    </Section>
  );
}
