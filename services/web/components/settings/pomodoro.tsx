"use client";

/**
 * A conexão com o aplicativo Pomodoro (§7.4).
 *
 * O token só existe nesta tela no momento em que é criado: o servidor
 * guarda o hash, e nem a pessoa consegue vê-lo de novo. Por isso ele fica
 * no estado do componente, nunca no cache das consultas.
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";

import { Bloco } from "@/components/settings/secao";
import {
  Alerta,
  Badge,
  Button,
  Dialog,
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
    // Quem volta do aplicativo quer ver se ele já entrou.
    staleTime: 0,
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
  // Depois do primeiro uso não há mais o que ensinar.
  const falta = atual && (token !== null || !atual.last_used_at);

  return (
    <Bloco className="py-3.5">
      <h3 className="font-sans text-sm font-semibold">Pomodoro</h3>
      <p className="mt-1 max-w-[36rem] text-sm leading-relaxed text-muted">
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

      {atual ? (
        <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-2">
          <Estado conexao={atual} timezone={timezone} />
          {atual.connected ? (
            <Button variant="secondary" onClick={() => setConfirmando(true)}>
              Revogar acesso
            </Button>
          ) : null}
        </div>
      ) : null}

      {falta ? (
        <ol className="mt-5 max-w-[36rem] space-y-5">
          <Passo n={1} titulo="Cole o endereço no aplicativo">
            <Copiavel rotulo="Endereço do Age" valor={window.location.origin} />
          </Passo>
          <Passo n={2} titulo="Crie o token e copie">
            {token ? (
              <Copiavel
                rotulo="Token do Pomodoro"
                valor={token}
                botao="Copiar token"
                principal
              />
            ) : atual.connected ? (
              <p className="text-sm leading-relaxed text-muted">
                O token já foi criado e não aparece de novo. Se você não copiou, revogue
                o acesso e crie outro.
              </p>
            ) : (
              <>
                <p className="mb-2 text-sm leading-relaxed text-muted">
                  Ele aparece uma vez só. Tenha o aplicativo aberto para colar.
                </p>
                <Button
                  variant="primary"
                  loading={criar.isPending}
                  onClick={() => criar.mutate()}
                >
                  Criar token
                </Button>
              </>
            )}
            {token ? (
              <Alerta tom="aviso" className="mt-3">
                Copie agora: ao sair desta tela, o token não aparece de novo.
              </Alerta>
            ) : null}
            {criar.isError ? (
              <Alerta className="mt-3">
                {criar.error instanceof RequestFailed
                  ? criar.error.message
                  : "Não consegui criar o token. Tente de novo."}
              </Alerta>
            ) : null}
          </Passo>
          <Passo n={3} titulo="Cole o token no aplicativo">
            <p className="text-sm leading-relaxed text-muted">
              Quando ele ler o seu dia, o último uso aparece aqui.
            </p>
            {token ? (
              <Button
                variant="ghost"
                className="-ml-4 mt-1"
                onClick={() => setToken(null)}
              >
                Já colei
              </Button>
            ) : null}
          </Passo>
        </ol>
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

/** Um dos três: sem token, criado e nunca usado, em uso. */
function Estado({
  conexao,
  timezone,
}: {
  conexao: PomodoroConnection;
  timezone: string;
}) {
  const [tom, nome, detalhe] = !conexao.connected
    ? (["neutral", "sem token", "O aplicativo ainda não tem acesso."] as const)
    : conexao.last_used_at
      ? ([
          "ok",
          "conectado",
          `Último uso: ${momentoCurto(conexao.last_used_at, timezone)}`,
        ] as const)
      : (["warn", "token criado", "Ainda não foi usado."] as const);
  return (
    <p
      role="status"
      className="flex min-h-10 min-w-0 flex-1 flex-wrap items-center gap-x-3"
    >
      <Badge tone={tom}>{nome}</Badge>
      <span className="tnum text-sm text-muted">{detalhe}</span>
    </p>
  );
}

function Passo({
  n,
  titulo,
  children,
}: {
  n: number;
  titulo: string;
  children: ReactNode;
}) {
  return (
    <li className="grid grid-cols-[1.25rem_minmax(0,1fr)] gap-x-2">
      <span aria-hidden className="tnum text-sm font-semibold text-muted">
        {n}.
      </span>
      <div className="min-w-0">
        <p className="mb-2 text-sm font-semibold">{titulo}</p>
        {children}
      </div>
    </li>
  );
}

/** Um valor para levar ao aplicativo. Se copiar falhar, dá para selecionar. */
function Copiavel({
  rotulo,
  valor,
  botao = "Copiar",
  principal = false,
}: {
  rotulo: string;
  valor: string;
  botao?: string;
  principal?: boolean;
}) {
  const [aviso, setAviso] = useState("");

  async function copiar() {
    try {
      await navigator.clipboard.writeText(valor);
      setAviso("Copiado.");
    } catch {
      setAviso("Não consegui copiar. Selecione o texto e copie.");
    }
  }

  return (
    <>
      <div className="flex flex-wrap gap-2">
        <Input
          aria-label={rotulo}
          readOnly
          autoComplete="off"
          spellCheck={false}
          value={valor}
          onFocus={(e) => e.target.select()}
          className="min-w-[12rem] flex-1"
        />
        <Button
          variant={principal ? "primary" : "secondary"}
          className="h-11"
          aria-label={botao === "Copiar" ? `Copiar: ${rotulo}` : undefined}
          onClick={() => void copiar()}
        >
          {botao}
        </Button>
      </div>
      <p role="status" className="mt-1 text-sm text-muted empty:hidden">
        {aviso}
      </p>
    </>
  );
}
