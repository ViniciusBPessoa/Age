/**
 * Configurações (§8.1).
 *
 * "Perfil e timezone · Credenciais de LLM · Conexões de calendário e de
 * tarefas · Preferências de agendamento · Destino padrão (§5.7.2) ·
 * Sessões ativas · Uso e custo estimado."
 *
 * O destino padrão é a **camada 1** do seletor de três camadas de
 * §5.7.2 — a preferência da conta, que a conversa pode sobrepor e a
 * mensagem pode sobrepor de novo. Deixá-lo aqui, e não só no rodapé do
 * chat, é o que torna a precedência visível: dá para ver qual é o
 * padrão sem abrir uma conversa.
 *
 * Privacidade fica em `/settings/privacy`, em página própria, porque
 * são ações destrutivas e §8.1 as separa de propósito.
 */

"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";

import {
  Badge,
  Button,
  Field,
  IconChevronRight,
  IconTrash,
  Input,
  LoadError,
  PageHeader,
  Progress,
  Select,
} from "@/components/ui";
import { RequestFailed, api } from "@/lib/api-client";
import { presentationFor } from "@/lib/providers";
import { useMostrarCusto } from "@/lib/usar-custo";
import type {
  Credential,
  KeySource,
  Me,
  ProviderInfo,
  VerifyResult,
} from "@/lib/types";
import { Section, Bloco } from "@/components/settings/secao";
import { InstalarSection } from "@/components/settings/instalar";
import { GoogleSection } from "@/components/settings/google";
import { LembretesSection } from "@/components/settings/lembretes";
import { ProfileSection, SessionsSection } from "@/components/settings/conta";
import {
  AppearanceSection,
  ConnectionsSection,
  SchedulingSection,
} from "@/components/settings/preferencias";

export function SettingsScreen({ me }: { me: Me }) {
  return (
    <div className="min-h-dvh pb-20 md:pb-12">
      <PageHeader title="Configurações" />

      <div className="pagina pt-3">
        <ProfileSection me={me} />
        <AppearanceSection />
        <CredentialsSection />
        <ConnectionsSection timezone={me.timezone} />
        <GoogleSection timezone={me.timezone} />
        <SchedulingSection />
        <LembretesSection />
        <SessionsSection />
        <InstalarSection />
        <PrivacyLink />
      </div>
    </div>
  );
}

// ---------------------------------------------------------------
function CredentialsSection() {
  const queryClient = useQueryClient();
  const [adding, setAdding] = useState(false);
  const [providerKey, setProviderKey] = useState("");
  const [apiKey, setApiKey] = useState("");
  const [error, setError] = useState<string | null>(null);

  const providers = useQuery({
    queryKey: ["providers"],
    queryFn: () => api.get<ProviderInfo[]>("/llm/providers"),
  });

  const credentials = useQuery({
    queryKey: ["credentials"],
    queryFn: () => api.get<Credential[]>("/llm/credentials"),
  });

  // De qual chave este usuário depende hoje, e quanto da cota sobrou
  // (§3451). Sem isto a pessoa que usa a chave da casa bate num limite
  // invisível: a mensagem falha e nada na tela tinha avisado.
  const keySource = useQuery({
    queryKey: ["key-source"],
    queryFn: () => api.get<KeySource>("/llm/key-source"),
  });

  // A porta única do dinheiro (§12): a barra de cota mostra valor em
  // dólar, então passa pela mesma chave que o resto.
  const mostrarCusto = useMostrarCusto();

  function refresh() {
    void queryClient.invalidateQueries({ queryKey: ["credentials"] });
    // A origem da chave MUDA quando uma credencial é criada ou apagada —
    // é exatamente o que decide entre cota e sem cota. Sem invalidar
    // aqui, a tela continuaria dizendo "uso incluído" depois de a
    // pessoa colar a própria chave.
    void queryClient.invalidateQueries({ queryKey: ["key-source"] });
  }

  const upsert = useMutation({
    mutationFn: async () => {
      const created = await api.post<Credential>("/llm/credentials", {
        provider_key: providerKey,
        api_key: apiKey.trim(),
      });
      return api.post<VerifyResult>(`/llm/credentials/${created.id}/verify`);
    },
    onSuccess: (result) => {
      if (!result.ok) {
        setError(result.message ?? "A chave não funcionou.");
        refresh();
        return;
      }
      setAdding(false);
      setApiKey("");
      setError(null);
      refresh();
    },
    onError: (err) =>
      setError(err instanceof RequestFailed ? err.message : "Não consegui salvar."),
  });

  const verify = useMutation({
    mutationFn: (id: string) => api.post<VerifyResult>(`/llm/credentials/${id}/verify`),
    onSuccess: refresh,
  });

  const remove = useMutation({
    mutationFn: (id: string) => api.del(`/llm/credentials/${id}`),
    onSuccess: refresh,
  });

  return (
    <Section
      title="Credenciais de LLM"
      description={
        keySource.data?.source === "instance"
          ? "O uso já está incluído. A chave própria é opcional e remove o limite. Qualquer chave que você colar é cifrada antes de ir para o banco e nunca volta numa resposta da API."
          : "Sua chave, seu custo. O Age não cobra nada e não vê suas conversas. A chave é cifrada antes de ir para o banco e nunca volta numa resposta da API."
      }
    >
      <div>
        {/* O estado da cota, quando é a casa que paga. Vem antes da
            lista de credenciais porque é a informação que explica por
            que a lista pode estar vazia e o chat funcionar mesmo
            assim. */}
        {keySource.data?.source === "instance" ? (
          <Bloco className="py-3.5">
            <p className="text-sm font-semibold">Uso incluído</p>
            <p className="mt-1 text-sm leading-relaxed text-muted">
              Você está usando o modelo fornecido pelo Age
              {keySource.data.model ? ` (${keySource.data.model})` : ""}, sem precisar
              de chave própria.
              {/* Sem esta frase a tela se contradiz: "não precisa de
                  chave" com uma chave listada logo abaixo. Ela só
                  aparece quando há chave desativada, porque é só aí que
                  a aparente contradição existe. */}
              {credentials.data?.some((c) => !c.is_active)
                ? " A chave que você cadastrou está desativada — por isso não está sendo usada."
                : ""}
            </p>
            {keySource.data.limit_usd && mostrarCusto ? (
              <>
                {/* Barra de progresso com `<progress>` nativo: leitor de
                    tela anuncia o valor sozinho, e o rótulo em texto
                    fica ao lado para quem lê a tela. */}
                <div className="mt-3 flex items-center gap-3">
                  <Progress
                    value={keySource.data.used_usd ?? 0}
                    max={keySource.data.limit_usd}
                    label="Uso incluído no mês"
                    className="flex-1"
                  />
                  <span className="tnum shrink-0 text-sm text-muted">
                    US$ {(keySource.data.used_usd ?? 0).toFixed(2)} de US${" "}
                    {keySource.data.limit_usd.toFixed(2)}
                  </span>
                </div>
                <p className="mt-2 text-sm leading-relaxed text-faint">
                  A cota renova no dia 1º. Para não ter limite, cole sua própria chave
                  abaixo.
                </p>
              </>
            ) : null}
          </Bloco>
        ) : null}

        {credentials.isError ? (
          <LoadError
            message="Não consegui carregar suas credenciais."
            onRetry={() => void credentials.refetch()}
          />
        ) : null}

        {credentials.data?.map((credential) => {
          const info = presentationFor(credential.provider_key);
          return (
            <Bloco key={credential.id} className="py-3.5">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-sm font-semibold">
                  {providers.data?.find((p) => p.key === credential.provider_key)
                    ?.name ?? credential.provider_key}
                </span>
                <span className="text-sm text-muted">••••{credential.key_last4}</span>
                {/* `is_active` vem na API desde sempre e era ignorado
                    aqui, o que produzia uma tela que se contradiz: o
                    painel acima diz "sem precisar de chave própria" e
                    logo abaixo aparece uma chave, sem nada explicando
                    que ela está desligada. Medido na conta do usuário:
                    `is_active = false`, e nenhum sinal na tela.

                    Vem antes dos outros selos porque "desativada"
                    explica por que a chave existe e não está em uso —
                    e "não verificada" numa chave desligada é ruído. */}
                {!credential.is_active ? (
                  <Badge tone="neutral">desativada</Badge>
                ) : credential.last_error ? (
                  <Badge tone="danger">falhou</Badge>
                ) : credential.last_verified_at ? (
                  <Badge tone="ok">verificada</Badge>
                ) : (
                  <Badge tone="warn">não verificada</Badge>
                )}
                {credential.default_model ? (
                  <span className="text-sm text-muted">{credential.default_model}</span>
                ) : null}
              </div>

              {credential.last_error ? (
                <p className="mt-1 text-sm text-danger">{credential.last_error}</p>
              ) : null}

              <div className="mt-2 flex flex-wrap items-center gap-2">
                <Button
                  size="sm"
                  variant="secondary"
                  loading={verify.isPending && verify.variables === credential.id}
                  onClick={() => verify.mutate(credential.id)}
                >
                  verificar
                </Button>
                {info.keyUrl ? (
                  <a
                    href={info.keyUrl}
                    target="_blank"
                    rel="noreferrer noopener"
                    className="elo text-sm "
                  >
                    gerenciar no provedor
                  </a>
                ) : null}
                <Button
                  size="sm"
                  variant="ghost"
                  className="ml-auto text-danger hover:bg-danger/15 hover:text-danger"
                  onClick={() => remove.mutate(credential.id)}
                >
                  <IconTrash className="h-3.5 w-3.5" />
                  remover
                </Button>
              </div>
            </Bloco>
          );
        })}

        {adding ? (
          <div className="space-y-5">
            <Field label="Provedor" htmlFor="c-provider">
              <Select
                id="c-provider"
                value={providerKey}
                onChange={(e) => setProviderKey(e.target.value)}
              >
                <option value="">escolha…</option>
                {providers.data?.map((provider) => (
                  <option key={provider.key} value={provider.key}>
                    {provider.name}
                  </option>
                ))}
              </Select>
            </Field>

            <Field label="Chave" htmlFor="c-key" error={error}>
              <Input
                id="c-key"
                type="password"
                autoComplete="off"
                value={apiKey}
                onChange={(e) => setApiKey(e.target.value)}
              />
            </Field>

            <div className="flex gap-2">
              <Button
                variant="primary"
                size="sm"
                loading={upsert.isPending}
                disabled={!providerKey || apiKey.trim().length < 8}
                onClick={() => upsert.mutate()}
              >
                Salvar e verificar
              </Button>
              <Button variant="ghost" size="sm" onClick={() => setAdding(false)}>
                Cancelar
              </Button>
            </div>
          </div>
        ) : (
          <Button size="sm" onClick={() => setAdding(true)}>
            + Adicionar credencial
          </Button>
        )}
      </div>
    </Section>
  );
}

function PrivacyLink() {
  return (
    <Section title="Privacidade">
      <Link href="/settings/privacy" className="flex items-center gap-3.5 rounded-lg">
        <span className="min-w-0 flex-1">
          <span className="block text-sm font-semibold">Exportar e apagar dados</span>
          <span className="mt-0.5 block text-sm leading-relaxed text-muted">
            Export completo, apagar histórico, encerrar a conta — e o que cada uma
            dessas coisas não alcança.
          </span>
        </span>
        <IconChevronRight className="shrink-0 text-muted" />
      </Link>
    </Section>
  );
}
