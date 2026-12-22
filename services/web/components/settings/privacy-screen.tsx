/**
 * Configurações → Privacidade (§6.2.5, §9.6).
 *
 * "Separada do resto, porque são ações destrutivas."
 *
 * ## Os três limites não são digitados aqui
 *
 * Eles vêm de `GET /privacy/limits`. O backend os mantém em constantes
 * de módulo com uma nota explícita sobre por quê: "o texto vive aqui
 * para não divergir entre a tela e a resposta da API — e para que
 * mudá-lo seja uma decisão, não um descuido". Copiar as frases para
 * dentro do componente desfaria exatamente isso, e a divergência
 * apareceria num lugar onde ela é grave: um aviso de privacidade que a
 * tela afirma e a API nega.
 *
 * ## A pré-visualização vem antes da confirmação
 *
 * `GET /privacy/deletion-preview` diz quantos itens saem **e o que
 * fica**. Mostrar o que fica é o que diferencia uma exclusão informada
 * de um clique em "apagar tudo" seguido de arrependimento — e o número
 * mais importante da tela é `will_delete.events = 0`, porque a dúvida
 * real de quem aperta "apagar histórico" é se a agenda vai junto.
 *
 * ## Apagar conta exige digitar o e-mail
 *
 * É a única ação do produto que faz isso, e é proporcional ao dano de
 * um clique errado. A validação é do backend; aqui a caixa só fica
 * desabilitada antes, para não convidar a tentativa.
 */

"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useState } from "react";

import {
  Alerta,
  Button,
  Checkbox,
  Dialog,
  Field,
  IconAlert,
  IconCheck,
  IconDownload,
  Input,
  LoadError,
  Numero,
  PageHeader,
  Spinner,
} from "@/components/ui";
import { RequestFailed, api } from "@/lib/api-client";
import { dateOf } from "@/lib/format";
import type { DeletionPreview, PrivacyLimits } from "@/lib/types";

export function PrivacyScreen({
  email,
  timezone,
}: {
  email: string;
  timezone: string;
}) {
  const router = useRouter();
  const [confirmHistory, setConfirmHistory] = useState(false);
  const [confirmAccount, setConfirmAccount] = useState(false);
  const [typedEmail, setTypedEmail] = useState("");
  const [understood, setUnderstood] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const limits = useQuery({
    queryKey: ["privacy", "limits"],
    queryFn: () => api.get<PrivacyLimits>("/privacy/limits"),
  });

  const preview = useQuery({
    queryKey: ["privacy", "preview", "history"],
    queryFn: () =>
      api.get<DeletionPreview>("/privacy/deletion-preview", { scope: "history" }),
  });

  const accountPreview = useQuery({
    queryKey: ["privacy", "preview", "account"],
    queryFn: () =>
      api.get<DeletionPreview>("/privacy/deletion-preview", { scope: "account" }),
  });

  const deleteHistory = useMutation({
    mutationFn: () => api.post<{ message: string }>("/privacy/delete-history"),
    onSuccess: (result) => {
      setConfirmHistory(false);
      setNotice(result.message);
      void preview.refetch();
    },
    onError: () => setError("Não consegui apagar o histórico. Tente de novo."),
  });

  const deleteAccount = useMutation({
    mutationFn: () =>
      api.post<{ message: string }>("/privacy/delete-account", {
        confirm_email: typedEmail.trim(),
        understood_external_events: understood,
      }),
    onSuccess: () => {
      // A conta foi encerrada: o token para de valer na hora (a
      // checagem está em `get_db`), então insistir na sessão daria 401
      // em tudo. Vai para o login com a sessão limpa.
      router.replace("/login");
    },
    onError: (err) =>
      setError(
        err instanceof RequestFailed ? err.message : "Não consegui encerrar a conta.",
      ),
  });

  return (
    <div className="min-h-dvh pb-20 md:pb-12">
      <PageHeader
        title="Privacidade"
        subtitle="O que sai, o que fica, e o que não volta."
      />

      <div className="pagina max-w-[46rem] space-y-10 pt-4">
        {notice ? <Alerta tom="ok">{notice}</Alerta> : null}
        {error ? <Alerta>{error}</Alerta> : null}

        {/* --- Histórico --- */}
        <section>
          <h2 className="text-xl">Histórico de conversas</h2>

          <div className="mt-3 space-y-5">
            {preview.isError ? (
              <LoadError
                message="Não consegui contar seus dados."
                onRetry={() => void preview.refetch()}
              />
            ) : preview.isLoading ? (
              <p className="flex items-center gap-2 text-sm text-muted">
                <Spinner /> contando…
              </p>
            ) : preview.data ? (
              <>
                {/* Os números grandes: é o que a pessoa confere antes
                    de apertar um botão irreversível. */}
                <div className="flex gap-6">
                  <Numero
                    valor={preview.data.will_delete.conversations}
                    rotulo="conversas"
                  />
                  <Numero
                    valor={preview.data.will_delete.messages}
                    rotulo="mensagens"
                  />
                </div>

                <div className="flex flex-wrap gap-2">
                  {/* Download direto, não `fetch` + blob: o navegador
                      já sabe baixar, e passar o JSON pela memória do JS
                      só para recriar o download teria um teto de
                      tamanho que o export não precisa ter. */}
                  <a
                    href="/api/privacy/export"
                    download="age-export.json"
                    className="inline-flex h-10 items-center gap-2 rounded-lg bg-surface px-4 text-sm font-semibold ring-1 ring-inset ring-line-strong transition-colors hover:bg-surface-2"
                  >
                    <IconDownload />
                    Exportar tudo (JSON)
                  </a>
                  <Button variant="danger" onClick={() => setConfirmHistory(true)}>
                    Apagar todo o histórico
                  </Button>
                </div>

                {/* O que FICA. É a informação que a pessoa procura antes
                    de apertar o botão. */}
                <div className="border-t border-line pt-5">
                  <p className="text-sm font-semibold">Apagar conversas NÃO apaga:</p>
                  <ul className="mt-2 space-y-1">
                    {preview.data.will_preserve.map((item) => (
                      <li
                        key={item}
                        className="flex items-start gap-2 text-sm leading-relaxed text-muted"
                      >
                        <IconCheck className="mt-0.5 h-3 w-3 shrink-0 text-ok" />
                        {item}
                      </li>
                    ))}
                  </ul>
                  <p className="mt-2.5 border-t border-line pt-2.5 text-sm leading-relaxed text-muted">
                    Só o diálogo sai. Dá para desfazer até{" "}
                    {dateOf(preview.data.undo_until, timezone)}.
                  </p>
                </div>
              </>
            ) : null}
          </div>
        </section>

        {/* --- Os limites honestos --- */}
        <section>
          <h2 className="text-xl">O que apagar aqui não alcança</h2>

          {limits.data ? (
            <ul className="mt-3 space-y-3">
              {[limits.data.llm, limits.data.backup, limits.data.external_events].map(
                (text) => (
                  <li
                    key={text}
                    className="flex items-start gap-3 text-base leading-relaxed"
                  >
                    <IconAlert className="mt-1 text-warn" />
                    {text}
                  </li>
                ),
              )}
            </ul>
          ) : (
            <p className="mt-2 text-sm text-muted">
              <Spinner /> carregando…
            </p>
          )}
        </section>

        {/* --- Conta --- */}
        <section>
          <h2 className="text-xl">Conta</h2>

          <div className="mt-2 space-y-4">
            <p className="text-sm leading-relaxed text-muted">
              Encerrar a conta agenda a exclusão com{" "}
              {limits.data?.undo_window_days ?? 30} dias de janela — entrar de novo
              dentro desse prazo cancela. Depois disso, não tem volta.
            </p>

            {accountPreview.data ? (
              <p className="text-sm text-muted">
                Sai tudo: {accountPreview.data.will_delete.conversations} conversas,{" "}
                {accountPreview.data.will_delete.events} eventos,{" "}
                {accountPreview.data.will_delete.tasks} tarefas,{" "}
                {accountPreview.data.will_delete.routines} rotinas,{" "}
                {accountPreview.data.will_delete.focus_sessions} registros de foco.
                {accountPreview.data.external_events_created > 0 ? (
                  <>
                    {" "}
                    Os {accountPreview.data.external_events_created} eventos que o Age
                    criou no seu calendário externo <strong>ficam</strong>.
                  </>
                ) : null}
              </p>
            ) : null}

            <Button variant="danger" onClick={() => setConfirmAccount(true)}>
              Encerrar minha conta
            </Button>
          </div>
        </section>
      </div>

      {/* --- Confirmação: histórico --- */}
      <Dialog
        open={confirmHistory}
        onClose={() => setConfirmHistory(false)}
        title="Apagar todo o histórico de conversas?"
        footer={
          <>
            <Button variant="ghost" onClick={() => setConfirmHistory(false)}>
              Cancelar
            </Button>
            <Button
              variant="danger"
              loading={deleteHistory.isPending}
              onClick={() => deleteHistory.mutate()}
            >
              Apagar {preview.data?.will_delete.conversations ?? ""} conversas
            </Button>
          </>
        }
      >
        <p className="leading-relaxed">
          Sua agenda, tarefas, rotinas e planos de estudo continuam como estão. Só o
          diálogo sai, e dá para desfazer por {limits.data?.undo_window_days ?? 30}{" "}
          dias.
        </p>
      </Dialog>

      {/* --- Confirmação: conta --- */}
      <Dialog
        open={confirmAccount}
        onClose={() => {
          setConfirmAccount(false);
          setTypedEmail("");
          setUnderstood(false);
        }}
        title="Encerrar a conta"
        footer={
          <>
            <Button
              variant="ghost"
              onClick={() => {
                setConfirmAccount(false);
                setTypedEmail("");
              }}
            >
              Cancelar
            </Button>
            <Button
              variant="danger"
              loading={deleteAccount.isPending}
              disabled={typedEmail.trim().toLowerCase() !== email.toLowerCase()}
              onClick={() => deleteAccount.mutate()}
            >
              Encerrar
            </Button>
          </>
        }
      >
        <div className="space-y-3">
          <p className="leading-relaxed">
            Isto agenda a exclusão de tudo: conversas, agenda, tarefas, rotinas e
            planos. Você tem {limits.data?.undo_window_days ?? 30} dias para mudar de
            ideia entrando de novo.
          </p>

          <Field
            label={`Digite ${email} para confirmar`}
            htmlFor="confirm-email"
            hint="É a única ação do produto que pede isto. O motivo é o tamanho do estrago de um clique errado."
          >
            <Input
              id="confirm-email"
              type="email"
              autoComplete="off"
              value={typedEmail}
              onChange={(e) => setTypedEmail(e.target.value)}
            />
          </Field>

          {(accountPreview.data?.external_events_created ?? 0) > 0 ? (
            <label className="flex items-start gap-2 text-sm leading-relaxed">
              <Checkbox
                checked={understood}
                onChange={(e) => setUnderstood(e.target.checked)}
              />
              <span>
                Entendi que os {accountPreview.data?.external_events_created} eventos
                que o Age criou no meu calendário externo não serão apagados — eles são
                meus e estão na minha agenda.
              </span>
            </label>
          ) : null}
        </div>
      </Dialog>
    </div>
  );
}
