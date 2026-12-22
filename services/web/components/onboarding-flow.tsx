/**
 * Os três passos do onboarding (§8.1).
 *
 *   1. Modelo   — de onde vem a inteligência. Obrigatório.
 *   2. Agenda   — onde escrever. SALTÁVEL, porque `LocalCalendar` é o
 *                 default (§3.2.1) e dá para usar o produto sem OAuth.
 *   3. Pronto   — o que dizer primeiro.
 *
 * Duas decisões que valem explicação:
 *
 * **O botão do passo 2 é "deixar para depois", não "pular".** §8.1 é
 * explícito: "pular" sugere que a pessoa perdeu algo e que a decisão é
 * final. "Depois" diz a verdade — o Age já funciona com a agenda
 * local, e conectar o Google é opcional e reversível.
 *
 * **A chave é verificada antes de deixar avançar.** `POST
 * /llm/credentials/{id}/verify` faz uma chamada real ao provedor.
 * Descobrir que a chave está errada na primeira mensagem é pior:
 * naquele momento a pessoa não sabe se o erro é a chave, o produto ou
 * o que ela escreveu.
 */

"use client";

import { useRouter } from "next/navigation";
import { useMemo, useState } from "react";

import {
  Alerta,
  Badge,
  Button,
  Field,
  IconCalendar,
  IconCheck,
  IconChevronLeft,
  IconKey,
  IconTasks,
  Input,
  NomeDoAge,
  Select,
  cx,
} from "@/components/ui";
import { RequestFailed, api } from "@/lib/api-client";
import { brl } from "@/lib/format";
import { formatUsd, useMostrarCusto } from "@/lib/usar-custo";
import {
  HIDDEN_IN_ONBOARDING,
  HIGHLIGHT_LABEL,
  presentationFor,
} from "@/lib/providers";
import type {
  CalendarRef,
  Credential,
  KeySource,
  Me,
  ProviderInfo,
  TaskListRef,
  VerifyResult,
} from "@/lib/types";

const STEPS = ["Modelo", "Agenda", "Pronto"] as const;

export function OnboardingFlow({
  me,
  providers,
  initialCredentials,
  calendars,
  taskLists,
  keySource,
}: {
  me: Me;
  providers: ProviderInfo[] | null;
  initialCredentials: Credential[];
  calendars: CalendarRef[];
  taskLists: TaskListRef[];
  keySource: KeySource | null;
}) {
  const router = useRouter();
  const [step, setStep] = useState(Math.min(me.onboarding_step, 2));
  const [credentials, setCredentials] = useState(initialCredentials);

  // Avança e grava, para retomar no mesmo lugar se a pessoa sair.
  async function goTo(next: number) {
    setStep(next);
    try {
      await api.patch<Me>("/auth/me", { onboarding_step: next });
    } catch {
      // Falhar aqui não deve travar o fluxo: o passo é conveniência de
      // retomada, não dado crítico. A pessoa continua pela tela.
    }
  }

  async function finish() {
    try {
      await api.patch<Me>("/auth/me", { onboarding_step: 3 });
    } catch {
      // Mesma razão acima.
    }
    router.replace("/chat");
  }

  return (
    <main className="mx-auto w-full max-w-[38rem] px-5 pb-16 pt-6 md:pt-12">
      <div className="mb-8 flex items-center gap-2.5">
        <NomeDoAge />
      </div>

      <Stepper current={step} />

      {step === 0 ? (
        <StepModel
          providers={providers}
          credentials={credentials}
          keySource={keySource}
          onCredentials={setCredentials}
          onDone={() => goTo(1)}
        />
      ) : null}

      {step === 1 ? (
        <StepCalendar
          calendars={calendars}
          taskLists={taskLists}
          onBack={() => goTo(0)}
          onDone={() => goTo(2)}
        />
      ) : null}

      {step === 2 ? <StepReady onFinish={finish} /> : null}
    </main>
  );
}

// ---------------------------------------------------------------
function Stepper({ current }: { current: number }) {
  return (
    <ol
      className="mb-10 mt-8 grid grid-cols-3 gap-1 rounded-xl bg-wall p-1"
      aria-label={`Passo ${current + 1} de ${STEPS.length}`}
    >
      {STEPS.map((label, index) => {
        const done = index < current;
        const active = index === current;
        return (
          <li
            key={label}
            aria-current={active ? "step" : undefined}
            className={cx(
              "flex h-10 items-center justify-center gap-1.5 rounded-lg text-sm transition-colors duration-300",
              active ? "bg-surface font-semibold text-ink" : "text-ink-2",
            )}
          >
            {done ? <IconCheck /> : null}
            {label}
          </li>
        );
      })}
    </ol>
  );
}

// ---------------------------------------------------------------
// Passo 1 — modelo
// ---------------------------------------------------------------
function StepModel({
  providers,
  credentials,
  keySource,
  onCredentials,
  onDone,
}: {
  providers: ProviderInfo[] | null;
  credentials: Credential[];
  keySource: KeySource | null;
  onCredentials: (next: Credential[]) => void;
  onDone: () => void;
}) {
  const visible = useMemo(
    () => (providers ?? []).filter((p) => !HIDDEN_IN_ONBOARDING.has(p.key)),
    [providers],
  );

  const [selected, setSelected] = useState(() => visible[0]?.key ?? "");
  const [apiKey, setApiKey] = useState("");
  const [model, setModel] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  // Credencial que já passou pela verificação. Quem já colou a chave
  // antes de sair não precisa colar de novo.
  const verified = credentials.find((c) => c.last_verified_at && !c.last_error);

  const provider = visible.find((p) => p.key === selected);
  const presentation = presentationFor(selected);
  const needsKey = presentation.keyUrl !== null || selected !== "ollama";

  // O operador forneceu uma chave (§3451), então este passo deixa de
  // ser obrigatório: a pessoa cria a conta e já conversa. É a diferença
  // entre um produto que alguém abre e usa e um que exige criar conta
  // no DeepSeek antes da primeira mensagem — o risco de produto que
  // §14 classificou como alto.
  const casaPaga = keySource?.source === "instance";

  // A porta única do dinheiro (§12): o teto em dólar só vai à tela se a
  // exibição de custo estiver ligada.
  const mostrarCusto = useMostrarCusto();

  async function saveAndVerify() {
    setError(null);
    setBusy(true);
    try {
      const created = await api.post<Credential>("/llm/credentials", {
        provider_key: selected,
        api_key: apiKey.trim(),
        default_model: model || provider?.default_model || undefined,
      });

      // Verificação imediata, antes de deixar avançar (§8.1).
      const result = await api.post<VerifyResult>(
        `/llm/credentials/${created.id}/verify`,
      );
      if (!result.ok) {
        setError(
          result.message ??
            "A chave não funcionou. Confira se copiou inteira e se a conta no provedor está ativa.",
        );
        setBusy(false);
        return;
      }

      // O `created` veio ANTES da verificação, então tem
      // `last_verified_at: null` — a rota de upsert zera o campo de
      // propósito ("chave nova precisa reverificar"). Guardar esse
      // objeto cru faria a tela, ao voltar um passo, achar que a chave
      // nunca foi verificada e pedir de novo.
      onCredentials([
        ...credentials.filter((c) => c.id !== created.id),
        { ...created, last_verified_at: new Date().toISOString(), last_error: null },
      ]);
      onDone();
    } catch (err) {
      setError(
        err instanceof RequestFailed
          ? err.message
          : "Não consegui salvar a chave. Tente de novo.",
      );
      setBusy(false);
    }
  }

  if (providers === null) {
    return (
      <section>
        <h1 className="text-3xl">Escolha de onde vem a inteligência</h1>
        <Alerta className="mt-4">
          Não consegui carregar a lista de provedores — o serviço de IA pode estar
          subindo ainda.
        </Alerta>
        <Button variant="secondary" className="mt-4" onClick={() => location.reload()}>
          Tentar de novo
        </Button>
      </section>
    );
  }

  return (
    <section>
      <h1 className="text-3xl">
        {casaPaga ? "Você já pode começar" : "Escolha de onde vem a inteligência"}
      </h1>
      <p className="mt-2 text-base leading-relaxed text-muted">
        {casaPaga
          ? "O uso já está incluído, não precisa configurar nada para conversar. Se preferir usar sua própria chave de API, pode colar abaixo e aí não há limite de uso."
          : "O Age usa sua própria chave de API. Você paga só pelo que usar, direto no provedor. Nós não cobramos nada e não vemos suas conversas."}
      </p>

      {/* O caminho sem atrito, em primeiro lugar na tela: quem só quer
          usar o produto clica aqui e acabou. A opção de chave própria
          continua logo abaixo, para quem a quer — mas deixa de ser a
          única porta. */}
      {casaPaga && !verified ? (
        <div className="mt-6 rounded-xl bg-surface px-5 py-5">
          <p className="text-sm leading-relaxed">
            <strong>Uso incluído</strong>
            {/* O teto em dinheiro só aparece se a exibição de custo
                estiver ligada: com ela desligada, "por conta da casa"
                já diz o que a pessoa precisa saber para começar, e o
                valor é a parte que o operador pode querer esconder. */}
            {keySource?.limit_usd && mostrarCusto
              ? ` — até ${formatUsd(keySource.limit_usd)} por mês, por conta da casa.`
              : ", por conta da casa."}
          </p>
          <Button variant="primary" className="mt-3.5" onClick={onDone}>
            Começar a usar
          </Button>
        </div>
      ) : null}

      {verified ? (
        <div className="mt-6 flex flex-wrap items-center gap-3 rounded-xl bg-surface px-5 py-4">
          <IconCheck className="h-5 w-5 text-ok" />
          <p className="min-w-0 flex-1 text-sm">
            Você já configurou <strong>{verified.provider_key}</strong>.
          </p>
          <Button variant="primary" size="sm" onClick={onDone}>
            Continuar
          </Button>
        </div>
      ) : null}

      {/* Quando a casa paga, o formulário de chave continua inteiro
          logo abaixo, mas precedido de um rótulo que o reposiciona como
          alternativa — e não como o pedágio da tela. A seção não é
          escondida num `<details>` de propósito: quem veio justamente
          para colar a própria chave não deveria ter de descobrir um
          clique a mais. */}
      {casaPaga ? (
        <p className="mt-6 border-t border-line pt-5 text-sm font-medium">
          Ou use sua própria chave
          <span className="ml-2 font-normal text-muted">
            sem limite de uso, pago direto no provedor
          </span>
        </p>
      ) : null}

      <fieldset className={cx("space-y-2", casaPaga ? "mt-3.5" : "mt-5")}>
        <legend className="sr-only">Provedor de LLM</legend>
        {visible.map((p) => {
          const info = presentationFor(p.key);
          const checked = p.key === selected;
          return (
            <label
              key={p.key}
              className={cx(
                "flex cursor-pointer gap-3 rounded-xl px-4 py-3.5 transition-colors",
                checked
                  ? "bg-surface ring-1 ring-inset ring-ink"
                  : "ring-1 ring-inset ring-line-strong hover:bg-surface-2",
              )}
            >
              <input
                type="radio"
                name="provider"
                value={p.key}
                checked={checked}
                onChange={() => {
                  setSelected(p.key);
                  setModel("");
                  setError(null);
                }}
                className="mt-0.5 h-4 w-4 shrink-0 cursor-pointer accent-ink"
              />
              <span className="flex-1">
                <span className="flex flex-wrap items-center gap-2">
                  <span className="text-sm font-semibold">{p.name}</span>
                  {info.highlight ? (
                    <Badge tone={info.highlight === "free_tier" ? "ok" : "brand"}>
                      {HIGHLIGHT_LABEL[info.highlight]}
                    </Badge>
                  ) : null}
                  {info.costPerConversation ? (
                    <span className="tnum text-xs text-muted">
                      ~{brl(info.costPerConversation)} por conversa
                    </span>
                  ) : null}
                </span>
                {info.note ? (
                  <span className="mt-1 block text-sm leading-relaxed text-muted">
                    {info.note}
                  </span>
                ) : null}
              </span>
            </label>
          );
        })}
      </fieldset>

      {provider ? (
        <div className="mt-5 space-y-4">
          {presentation.keyUrl ? (
            <a
              href={presentation.keyUrl}
              target="_blank"
              rel="noreferrer noopener"
              className="elo inline-flex min-h-[2.5rem] items-center gap-1.5 text-sm"
            >
              <IconKey className="h-4 w-4" />
              Criar chave no {provider.name}
            </a>
          ) : null}

          {needsKey ? (
            <Field
              label="Cole a chave aqui"
              htmlFor="api-key"
              error={error}
              hint="A chave é cifrada antes de ir para o banco, e nunca volta numa resposta da API."
            >
              <Input
                id="api-key"
                type="password"
                autoComplete="off"
                spellCheck={false}
                value={apiKey}
                onChange={(e) => setApiKey(e.target.value)}
                placeholder="sk-…"
              />
            </Field>
          ) : null}

          {provider.models.length > 1 ? (
            <Field label="Modelo" htmlFor="model">
              <Select
                id="model"
                value={model || provider.default_model}
                onChange={(e) => setModel(e.target.value)}
              >
                {provider.models.map((m) => (
                  <option key={m} value={m}>
                    {m}
                    {m === provider.default_model ? " (recomendado)" : ""}
                  </option>
                ))}
              </Select>
            </Field>
          ) : null}

          <Button
            variant="primary"
            size="lg"
            full
            loading={busy}
            disabled={needsKey && apiKey.trim().length < 8}
            onClick={saveAndVerify}
          >
            {busy ? "Verificando com o provedor…" : "Verificar e continuar"}
          </Button>
        </div>
      ) : null}
    </section>
  );
}

// ---------------------------------------------------------------
// Passo 2 — agenda (saltável)
// ---------------------------------------------------------------
function StepCalendar({
  calendars,
  taskLists,
  onBack,
  onDone,
}: {
  calendars: CalendarRef[];
  taskLists: TaskListRef[];
  onBack: () => void;
  onDone: () => void;
}) {
  return (
    <section>
      <h1 className="text-3xl">Onde o Age vai escrever</h1>
      <p className="mt-2 text-base leading-relaxed text-muted">
        Já existe uma agenda e uma lista aqui dentro, prontas para usar. Dá para
        conectar o Google depois, sem perder nada do que você criar agora.
      </p>

      <ul className="mt-6 border-t border-line">
        {calendars.map((c) => (
          <li key={c.id} className="flex items-center gap-3 border-b border-line py-3">
            <IconCalendar className="h-5 w-5 text-muted" />
            <span className="min-w-0 flex-1 text-sm font-medium">
              {c.name}
              {c.is_primary ? (
                <span className="ml-2 text-sm font-normal text-muted">principal</span>
              ) : null}
            </span>
            <Badge tone="ok">conectada</Badge>
          </li>
        ))}
        {taskLists.map((l) => (
          <li key={l.id} className="flex items-center gap-3 border-b border-line py-3">
            <IconTasks className="h-5 w-5 text-muted" />
            <span className="min-w-0 flex-1 text-sm font-medium">{l.name}</span>
            <Badge tone="ok">conectada</Badge>
          </li>
        ))}
      </ul>

      <div className="mt-5">
        <p className="text-sm font-medium text-ink-2">Google Calendar</p>
        <p className="mt-1 text-sm leading-relaxed text-muted">
          Ainda não disponível nesta versão. Quando estiver, aparece em Configurações,
          em Conexões, e o que você já tiver criado continua onde está.
        </p>
      </div>

      <div className="mt-6 flex flex-wrap items-center gap-2">
        <Button variant="primary" size="lg" onClick={onDone}>
          Usar a agenda do Age
        </Button>
        {/* "Depois", não "pular": a decisão é reversível, e dizer
            "pular" sugere que a pessoa está perdendo algo (§8.1). */}
        <Button variant="ghost" onClick={onDone}>
          Decidir depois
        </Button>
        <Button variant="quiet" size="sm" className="ml-auto" onClick={onBack}>
          <IconChevronLeft className="h-3.5 w-3.5" />
          Voltar
        </Button>
      </div>
    </section>
  );
}

// ---------------------------------------------------------------
// Passo 3 — pronto
// ---------------------------------------------------------------
/**
 * Os exemplos são os mesmos do estado vazio do chat (§8.1), e isso é
 * de propósito: a pessoa acabou de ler estas frases aqui, então
 * reencontrá-las na tela seguinte confirma que entendeu o produto, em
 * vez de apresentar quatro ideias novas.
 */
const EXAMPLES = [
  "preciso estudar cálculo II, prova dia 20",
  "quero academia 3x por semana",
  "o que eu tenho pra fazer essa semana?",
  "minha semana que vem tá pesada?",
];

function StepReady({ onFinish }: { onFinish: () => void }) {
  return (
    <section>
      <h1 className="text-3xl">Pronto.</h1>
      <p className="mt-2 text-base leading-relaxed text-muted">
        O Age conversa — você escreve o que precisa organizar, ele propõe, e nada entra
        na sua agenda sem você aprovar.
      </p>

      <p className="mt-7 text-sm font-semibold">Experimente dizer</p>
      <ul className="mt-2 space-y-2">
        {EXAMPLES.map((example) => (
          <li key={example} className="font-voz text-lg">
            {example}
          </li>
        ))}
      </ul>

      <Button variant="primary" size="lg" full className="mt-6" onClick={onFinish}>
        Começar
      </Button>
    </section>
  );
}
