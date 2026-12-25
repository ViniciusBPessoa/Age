/** Google Agenda: conectar, escolher o que ler, espelhar e sair (§3.2.5). */

"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { Section } from "@/components/settings/secao";
import {
  Alerta,
  Button,
  Checkbox,
  Dialog,
  LoadError,
  Spinner,
  cx,
} from "@/components/ui";
import { RequestFailed, api } from "@/lib/api-client";
import { momentoCurto } from "@/lib/format";
import type { GoogleCalendar, GoogleConnection, GoogleConnections } from "@/lib/types";

export const CHAVE_DO_GOOGLE = ["google"];
const MAXIMO = 3;

/** Leva a pessoa ao Google. `mirror` pede também para criar a agenda "Age". */
async function irAoGoogle(mirror: boolean) {
  const { url } = await api.post<{ url: string }>("/calendar/connect/google/start", {
    mirror,
  });
  if (!url.startsWith("https://accounts.google.com/")) throw new Error("endereço");
  globalThis.location.assign(url);
}

const frase = (erro: unknown) =>
  erro instanceof RequestFailed
    ? erro.message
    : "Não consegui falar com o Age. Tente de novo.";

export function GoogleSection({ timezone }: { timezone: string }) {
  const google = useQuery({
    queryKey: CHAVE_DO_GOOGLE,
    queryFn: () => api.get<GoogleConnections>("/calendar/connections"),
    // Quem acabou de conectar está olhando: mostra assim que a leitura chega.
    refetchInterval: (q) =>
      q.state.data?.connections.some((c) => c.status === "active" && !c.last_synced_at)
        ? 3000
        : false,
  });
  const conectar = useMutation({ mutationFn: () => irAoGoogle(false) });
  const dados = google.data;

  return (
    <Section
      id="google"
      title="Google Agenda"
      description="O Age lê seus compromissos do Google e planeja em volta deles. Nas agendas que você já tem, ele não escreve nada."
    >
      {google.isError ? (
        <LoadError
          message="Não consegui ver a conexão com o Google."
          onRetry={() => void google.refetch()}
        />
      ) : !dados ? (
        <p className="flex items-center gap-2 text-sm text-muted">
          <Spinner /> carregando…
        </p>
      ) : (
        <div className="max-w-[40rem] space-y-8">
          {dados.connections.map((c) => (
            <Conexao key={c.id} conexao={c} timezone={timezone} />
          ))}
          {!dados.available ? (
            <p className="text-sm leading-relaxed text-muted">
              Este Age ainda não tem o Google configurado. O passo a passo para quem o
              instalou está no arquivo COMO-RODAR.md, em “Google Agenda”.
            </p>
          ) : dados.connections.length < MAXIMO ? (
            <div className="space-y-2">
              {conectar.isError ? <Alerta>{frase(conectar.error)}</Alerta> : null}
              <Button
                variant={dados.connections.length === 0 ? "primary" : "secondary"}
                loading={conectar.isPending}
                onClick={() => conectar.mutate()}
              >
                {dados.connections.length === 0
                  ? "Conectar o Google"
                  : "Conectar outra conta"}
              </Button>
              {dados.connections.length === 0 ? (
                <p className="text-sm leading-relaxed text-muted">
                  O Google vai pedir duas permissões, só de leitura. Marque as duas.
                </p>
              ) : null}
            </div>
          ) : null}
        </div>
      )}
    </Section>
  );
}

function Conexao({
  conexao,
  timezone,
}: {
  conexao: GoogleConnection;
  timezone: string;
}) {
  const queryClient = useQueryClient();
  const [saindo, setSaindo] = useState<"espelho" | "conexao" | null>(null);
  const { mirror } = conexao;

  /** Mudou o que é lido: a agenda na tela também. */
  const guardar = (novo: GoogleConnections) => {
    queryClient.setQueryData(CHAVE_DO_GOOGLE, novo);
    void queryClient.invalidateQueries({ queryKey: ["events"] });
  };
  const agenda = useMutation({
    mutationFn: ({ id, ...corpo }: { id: string; read?: boolean; titles?: boolean }) =>
      api.patch<GoogleConnections>(`/calendar/external/${id}`, corpo),
    onSuccess: guardar,
  });
  const ler = useMutation({
    mutationFn: () => api.post(`/calendar/connections/${conexao.id}/sync`),
    onSuccess: () =>
      // A leitura roda no servidor, logo depois da resposta.
      setTimeout(() => {
        void queryClient.invalidateQueries({ queryKey: CHAVE_DO_GOOGLE });
        void queryClient.invalidateQueries({ queryKey: ["events"] });
      }, 5000),
  });
  const reconectar = useMutation({
    mutationFn: () => irAoGoogle(mirror.enabled),
  });
  const espelhar = useMutation({
    mutationFn: async () => {
      if (mirror.needs_consent) return irAoGoogle(true);
      guardar(
        await api.put<GoogleConnections>(`/calendar/connections/${conexao.id}/mirror`, {
          enabled: true,
        }),
      );
    },
  });
  const erro = agenda.error ?? ler.error ?? reconectar.error ?? espelhar.error;

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <div className="min-w-0 basis-full sm:flex-1 sm:basis-56">
          <h3 className="truncate font-sans text-base font-semibold">
            {conexao.account ?? "Conta do Google"}
          </h3>
          <p role="status" className="text-sm text-muted">
            {conexao.last_synced_at
              ? `lida ${momentoCurto(conexao.last_synced_at, timezone)}`
              : conexao.status === "active"
                ? "lendo pela primeira vez…"
                : "ainda não lida"}
          </p>
        </div>
        {conexao.status === "expired" ? null : (
          <Button
            variant="secondary"
            loading={ler.isPending}
            onClick={() => ler.mutate()}
          >
            Ler agora
          </Button>
        )}
        <Button
          variant={conexao.status === "expired" ? "secondary" : "ghost"}
          onClick={() => setSaindo("conexao")}
        >
          Desconectar
        </Button>
      </div>

      {conexao.status === "expired" ? (
        <Alerta
          tom="aviso"
          acao={
            <Button
              variant="secondary"
              loading={reconectar.isPending}
              onClick={() => reconectar.mutate()}
            >
              Reconectar
            </Button>
          }
        >
          O Google parou de aceitar o acesso do Age. O que aparece na agenda pode estar
          desatualizado.
        </Alerta>
      ) : conexao.status === "error" ? (
        <Alerta tom="aviso">
          A última leitura não deu certo. O Age tenta de novo sozinho.
        </Alerta>
      ) : null}
      {erro ? <Alerta>{frase(erro)}</Alerta> : null}

      <div>
        <h4 className="font-sans text-sm font-semibold">Agendas</h4>
        <ul className="mt-1 border-t border-line">
          {conexao.calendars.map((c) => (
            <Agenda
              key={c.id}
              agenda={c}
              parada={agenda.isPending}
              onMudar={(corpo) => agenda.mutate({ id: c.id, ...corpo })}
            />
          ))}
        </ul>
        <p className="mt-2 text-sm leading-relaxed text-muted">
          Sem os títulos, o assistente só sabe que o horário está ocupado. Com eles, o
          nome e o lugar do compromisso vão para o provedor do modelo junto com a
          conversa.
        </p>
      </div>

      <div className="space-y-2">
        <Marcar
          rotulo="Mostrar no Google o que está no Age"
          marcado={mirror.enabled}
          parada={espelhar.isPending}
          onMudar={(ligar) => (ligar ? espelhar.mutate() : setSaindo("espelho"))}
        />
        <p className="text-sm leading-relaxed text-muted">
          Cria no Google uma agenda separada, chamada Age. O que você mover ou apagar
          nela muda aqui também.
          {mirror.needs_consent ? " O Google vai pedir mais uma permissão." : ""}
        </p>
        {mirror.paused ? (
          <Alerta
            tom="aviso"
            acao={
              <Button
                variant="secondary"
                loading={espelhar.isPending}
                onClick={() => espelhar.mutate()}
              >
                {mirror.paused === "calendar_gone" ? "Criar de novo" : "Pôr de volta"}
              </Button>
            }
          >
            {mirror.paused === "calendar_gone"
              ? "A agenda “Age” foi apagada no Google. Aqui, nada saiu."
              : "Muitos compromissos sumiram de uma vez da agenda “Age” no Google. O Age parou de enviar, e aqui nada foi apagado."}
          </Alerta>
        ) : null}
      </div>

      {saindo ? (
        <Sair
          conexao={conexao}
          modo={saindo}
          onFechar={() => setSaindo(null)}
          onFeito={() => {
            setSaindo(null);
            void queryClient.invalidateQueries({ queryKey: CHAVE_DO_GOOGLE });
            void queryClient.invalidateQueries({ queryKey: ["events"] });
          }}
        />
      ) : null}
    </div>
  );
}

function Agenda({
  agenda,
  parada,
  onMudar,
}: {
  agenda: GoogleCalendar;
  parada: boolean;
  onMudar: (corpo: { read?: boolean; titles?: boolean }) => void;
}) {
  return (
    <li className="flex flex-wrap items-center gap-x-5 border-b border-line py-1 text-sm">
      <span className="min-w-0 basis-full truncate pt-2 sm:flex-1 sm:basis-40 sm:py-2">
        {agenda.name}
        {agenda.shared ? <span className="text-muted">, de outra pessoa</span> : null}
      </span>
      <Marcar
        rotulo="Ler"
        de={agenda.name}
        marcado={agenda.read}
        parada={parada}
        onMudar={(read) => onMudar({ read })}
      />
      <Marcar
        rotulo="Assistente vê os títulos"
        de={agenda.name}
        marcado={agenda.read && agenda.titles}
        parada={parada || !agenda.read}
        onMudar={(titles) => onMudar({ titles })}
      />
    </li>
  );
}

function Marcar({
  rotulo,
  de,
  marcado,
  parada = false,
  onMudar,
}: {
  rotulo: string;
  /** A agenda, para o leitor de tela não ouvir "Ler" cinco vezes. */
  de?: string;
  marcado: boolean;
  parada?: boolean;
  onMudar: (valor: boolean) => void;
}) {
  return (
    <label
      className={cx(
        "flex min-h-10 cursor-pointer items-center gap-2.5 text-sm",
        parada && "cursor-default text-muted",
      )}
    >
      <Checkbox
        checked={marcado}
        disabled={parada}
        onChange={(e) => onMudar(e.target.checked)}
      />
      {rotulo}
      {de ? <span className="sr-only"> de {de}</span> : null}
    </label>
  );
}

/** Desligar o espelho, ou a conta inteira. */
function Sair({
  conexao,
  modo,
  onFechar,
  onFeito,
}: {
  conexao: GoogleConnection;
  modo: "espelho" | "conexao";
  onFechar: () => void;
  onFeito: () => void;
}) {
  const [tirar, setTirar] = useState(false);
  const sair = useMutation({
    mutationFn: () =>
      modo === "conexao"
        ? api.del(`/calendar/connections/${conexao.id}?remove_calendar=${tirar}`)
        : api.put(`/calendar/connections/${conexao.id}/mirror`, {
            enabled: false,
            remove_calendar: tirar,
          }),
    onSuccess: onFeito,
  });
  const conta = modo === "conexao";
  return (
    <Dialog
      open
      onClose={onFechar}
      title={conta ? "Desconectar o Google?" : "Parar de mostrar no Google?"}
      footer={
        <>
          <Button variant="ghost" onClick={onFechar}>
            Voltar
          </Button>
          <Button
            variant={conta ? "danger" : "primary"}
            loading={sair.isPending}
            onClick={() => sair.mutate()}
          >
            {conta ? "Desconectar" : "Parar"}
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        {sair.isError ? <Alerta>{frase(sair.error)}</Alerta> : null}
        <p className="leading-relaxed">
          {conta
            ? "Os compromissos lidos do Google saem do Age. No Google eles continuam como estão, e o que você criou aqui também fica."
            : "O que muda no Age deixa de ir para o Google. Aqui, nada sai."}
        </p>
        {conexao.mirror.enabled ? (
          <Marcar
            rotulo="Apagar também a agenda “Age” do Google"
            marcado={tirar}
            onMudar={setTirar}
          />
        ) : null}
      </div>
    </Dialog>
  );
}
