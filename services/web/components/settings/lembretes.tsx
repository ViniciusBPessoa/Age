/** Lembrete antes do compromisso, só para quem liga (§5.12). */

"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import { Section } from "@/components/settings/secao";
import {
  Alerta,
  Button,
  Field,
  IconTrash,
  LoadError,
  Select,
  Spinner,
} from "@/components/ui";
import { RequestFailed, api } from "@/lib/api-client";
import {
  PermissaoNegada,
  desinscrever,
  esteAparelho,
  inscrever,
  suporteAPush,
  type Suporte,
} from "@/lib/push";
import type { ReminderDevice, Reminders } from "@/lib/types";

const ANTECEDENCIAS: [number, string][] = [
  [5, "5 minutos antes"],
  [10, "10 minutos antes"],
  [15, "15 minutos antes"],
  [30, "30 minutos antes"],
  [60, "1 hora antes"],
  [120, "2 horas antes"],
  [1440, "1 dia antes"],
];
const CHAVE = ["reminders"];

function explica(erro: unknown): string {
  if (erro instanceof PermissaoNegada) {
    return "O navegador está bloqueando as notificações do Age. Libere nas permissões do site e tente de novo.";
  }
  if (erro instanceof RequestFailed) return erro.message;
  return "Não consegui ligar neste aparelho. O Age precisa estar aberto por um endereço seguro (https).";
}

export function LembretesSection() {
  const queryClient = useQueryClient();
  const lembretes = useQuery({
    queryKey: CHAVE,
    queryFn: () => api.get<Reminders>("/reminders"),
  });
  const guardar = (novo: Reminders) => queryClient.setQueryData(CHAVE, novo);

  // Só no cliente: o servidor não sabe em que aparelho a tela vai abrir.
  const [suporte, setSuporte] = useState<Suporte | null>(null);
  const [aqui, setAqui] = useState<ReminderDevice | null>(null);
  useEffect(() => setSuporte(suporteAPush()), []);
  const lista = lembretes.data?.devices;
  useEffect(() => {
    if (!lista) return;
    let valendo = true;
    esteAparelho(lista)
      .then((achado) => valendo && setAqui(achado))
      .catch(() => valendo && setAqui(null));
    return () => {
      valendo = false;
    };
  }, [lista]);

  const definir = useMutation({
    mutationFn: (minutes: number | null) =>
      api.put<Reminders>("/reminders", { minutes }),
    onSuccess: guardar,
  });
  const ligar = useMutation({
    mutationFn: async () => {
      const inscricao = await inscrever(lembretes.data!.public_key);
      await api.post<Reminders>("/reminders/devices", inscricao);
      return api.put<Reminders>("/reminders", {
        minutes: lembretes.data!.minutes ?? 10,
      });
    },
    onSuccess: guardar,
  });
  const tirar = useMutation({
    mutationFn: async (aparelho: ReminderDevice) => {
      await api.del(`/reminders/devices/${aparelho.id}`);
      if (aparelho.id === aqui?.id) await desinscrever().catch(() => undefined);
    },
    onSettled: () => queryClient.invalidateQueries({ queryKey: CHAVE }),
  });
  const testar = useMutation({
    mutationFn: () => api.post<{ delivered: number }>("/reminders/test"),
    onSettled: () => queryClient.invalidateQueries({ queryKey: CHAVE }),
  });

  const dados = lembretes.data;
  const erro = ligar.error ?? definir.error ?? tirar.error ?? testar.error;

  return (
    <Section
      id="lembretes"
      title="Lembretes"
      description="Uma notificação antes de cada compromisso com hora marcada, mesmo com o Age fechado. O Age não avisa mais nada: não cobra e não chama para conversar."
    >
      {lembretes.isError ? (
        <LoadError
          message="Não consegui carregar os lembretes."
          onRetry={() => void lembretes.refetch()}
        />
      ) : !dados || suporte === null ? (
        <p className="flex items-center gap-2 text-sm text-muted">
          <Spinner /> carregando…
        </p>
      ) : (
        <div className="max-w-[36rem] space-y-5">
          {erro ? <Alerta>{explica(erro)}</Alerta> : null}

          {aqui ? null : suporte === "ok" ? (
            <div className="space-y-2">
              <Button
                variant="primary"
                loading={ligar.isPending}
                onClick={() => ligar.mutate()}
              >
                Ligar neste aparelho
              </Button>
              <p className="text-sm leading-relaxed text-muted">
                O nome do compromisso aparece na tela, inclusive bloqueada. Quem entrega
                a notificação não consegue ler.
              </p>
            </div>
          ) : (
            <p className="text-sm leading-relaxed text-muted">
              {suporte === "instale"
                ? "No iPhone e no iPad, adicione o Age à Tela de Início (Compartilhar, depois “Adicionar à Tela de Início”), abra por lá e volte aqui."
                : "Este navegador não recebe notificações do Age. Abra por um endereço seguro (https) em um navegador atual."}
            </p>
          )}

          {dados.devices.length > 0 ? (
            <>
              <Field label="Quando avisar" htmlFor="lembrete-quando">
                <Select
                  id="lembrete-quando"
                  value={dados.minutes ?? ""}
                  disabled={definir.isPending}
                  onChange={(e) =>
                    definir.mutate(e.target.value ? Number(e.target.value) : null)
                  }
                >
                  <option value="">não avisar</option>
                  {ANTECEDENCIAS.map(([minutos, rotulo]) => (
                    <option key={minutos} value={minutos}>
                      {rotulo}
                    </option>
                  ))}
                </Select>
              </Field>

              <div>
                <h3 className="font-sans text-sm font-semibold">Aparelhos</h3>
                <ul className="mt-1 border-t border-line">
                  {dados.devices.map((aparelho) => (
                    <li
                      key={aparelho.id}
                      className="flex items-center gap-3 border-b border-line py-1.5 text-sm"
                    >
                      <span className="min-w-0 flex-1 truncate">
                        {aparelho.label ?? "Aparelho"}
                        {aparelho.id === aqui?.id ? (
                          <span className="text-muted">, este aqui</span>
                        ) : null}
                      </span>
                      <Button
                        size="icon"
                        variant="quiet"
                        aria-label={`Parar de avisar em ${aparelho.label ?? "aparelho"}`}
                        disabled={tirar.isPending}
                        onClick={() => tirar.mutate(aparelho)}
                      >
                        <IconTrash />
                      </Button>
                    </li>
                  ))}
                </ul>
              </div>

              <div className="flex flex-wrap items-center gap-3">
                <Button
                  variant="secondary"
                  loading={testar.isPending}
                  onClick={() => testar.mutate()}
                >
                  Mandar um teste
                </Button>
                <p role="status" className="text-sm text-muted">
                  {testar.isSuccess
                    ? testar.data.delivered > 0
                      ? "Enviado. Deve aparecer em instantes."
                      : "Nenhum aparelho recebeu. Tire da lista e ligue de novo."
                    : null}
                </p>
              </div>
            </>
          ) : null}
        </div>
      )}
    </Section>
  );
}
