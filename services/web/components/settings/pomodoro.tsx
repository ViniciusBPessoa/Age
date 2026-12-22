"use client";

/**
 * A conexão com o aplicativo Pomodoro (§7.4).
 *
 * O token só existe nesta tela no momento em que é criado: o servidor
 * guarda o hash, e nem a pessoa consegue vê-lo de novo. Por isso ele fica
 * no estado do componente, nunca no cache das consultas.
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { Bloco } from "@/components/settings/secao";
import {
  Alerta,
  Badge,
  Button,
  Dialog,
  Field,
  Input,
  LoadError,
  Spinner,
} from "@/components/ui";
import { RequestFailed, api } from "@/lib/api-client";
import { momentoCurto } from "@/lib/format";
import type { PomodoroConnection, PomodoroToken } from "@/lib/types";

const CHAVE = ["pomodoro", "connection"];

export function ConexaoDoPomodoro({ timezone }: { timezone: string }) {
  const queryClient = useQueryClient();
  const [token, setToken] = useState<string | null>(null);
  const [confirmando, setConfirmando] = useState(false);

  const conexao = useQuery({
    queryKey: CHAVE,
    queryFn: () => api.get<PomodoroConnection>("/pomodoro/connection"),
  });
  const reler = () => queryClient.invalidateQueries({ queryKey: CHAVE });

  const criar = useMutation({
    mutationFn: () => api.post<PomodoroToken>("/pomodoro/connection"),
    onSuccess: (criado) => setToken(criado.token),
    // Também no erro: "já conectado" quer dizer que outra aba criou.
    onSettled: reler,
  });

  const revogar = useMutation({
    mutationFn: () => api.del("/pomodoro/connection"),
    onSuccess: () => {
      setToken(null);
      setConfirmando(false);
      return reler();
    },
  });

  const atual = conexao.data;

  return (
    <Bloco className="py-3.5">
      <p className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm font-semibold">
        Pomodoro
        {atual?.connected ? <Badge tone="ok">conectado</Badge> : null}
      </p>
      <p className="mt-1 text-sm leading-relaxed text-muted">
        O aplicativo lê o seu dia, registra o tempo de foco e conclui sessões e tarefas.
        Ele não cria, move nem apaga nada na agenda, e não vê suas conversas.
      </p>

      {conexao.isError ? (
        <LoadError
          message="Não consegui ver a conexão do Pomodoro."
          onRetry={() => void conexao.refetch()}
        />
      ) : conexao.isLoading ? (
        <p className="mt-3 flex items-center gap-2 text-sm text-muted">
          <Spinner /> carregando…
        </p>
      ) : null}

      {token ? <TokenNovo token={token} onPronto={() => setToken(null)} /> : null}

      {atual?.connected ? (
        <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-2">
          <span className="tnum min-w-0 flex-1 text-sm text-muted">
            {atual.last_used_at
              ? `Último uso: ${momentoCurto(atual.last_used_at, timezone)}`
              : "Ainda não foi usado."}
          </span>
          <Button size="sm" variant="secondary" onClick={() => setConfirmando(true)}>
            Revogar acesso
          </Button>
        </div>
      ) : atual ? (
        <div className="mt-3">
          <Button size="sm" loading={criar.isPending} onClick={() => criar.mutate()}>
            Criar token
          </Button>
        </div>
      ) : null}

      {criar.isError ? (
        <Alerta className="mt-3">
          {criar.error instanceof RequestFailed
            ? criar.error.message
            : "Não consegui criar o token. Tente de novo."}
        </Alerta>
      ) : null}

      <Dialog
        open={confirmando}
        onClose={() => setConfirmando(false)}
        title="Revogar o acesso do Pomodoro?"
        footer={
          <>
            <Button variant="ghost" onClick={() => setConfirmando(false)}>
              Cancelar
            </Button>
            <Button
              variant="danger"
              loading={revogar.isPending}
              onClick={() => revogar.mutate()}
            >
              Revogar
            </Button>
          </>
        }
      >
        <p className="leading-relaxed">
          O aplicativo para de funcionar na hora, até você colar um token novo nele. O
          tempo de foco já registrado continua no Age.
        </p>
        {revogar.isError ? (
          <Alerta className="mt-3">Não consegui revogar. Tente de novo.</Alerta>
        ) : null}
      </Dialog>
    </Bloco>
  );
}

function TokenNovo({ token, onPronto }: { token: string; onPronto: () => void }) {
  const [aviso, setAviso] = useState("");

  async function copiar() {
    try {
      await navigator.clipboard.writeText(token);
      setAviso("Copiado.");
    } catch {
      setAviso("Não consegui copiar. Selecione o texto e copie.");
    }
  }

  return (
    <div className="mt-4 max-w-[36rem] space-y-3">
      <Field
        label="Token do Pomodoro"
        htmlFor="pomodoro-token"
        hint="Copie agora e cole no aplicativo. Ele não aparece de novo."
      >
        <Input
          id="pomodoro-token"
          readOnly
          autoComplete="off"
          spellCheck={false}
          value={token}
          onFocus={(e) => e.target.select()}
        />
      </Field>
      <div className="flex flex-wrap items-center gap-2">
        <Button size="sm" variant="primary" onClick={() => void copiar()}>
          Copiar token
        </Button>
        <Button size="sm" variant="ghost" onClick={onPronto}>
          Já colei
        </Button>
        <span role="status" className="text-sm text-muted">
          {aviso}
        </span>
      </div>
    </div>
  );
}
