/**
 * O que foi encontrado para o termo: ações, compromissos, tarefas e
 * conversas.
 *
 * As ações e as tarefas saem do que já está no navegador; compromissos e
 * conversas são procurados no servidor, porque estão em qualquer data.
 */

"use client";

import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import { ACOES } from "@/components/busca/acoes";
import { api } from "@/lib/api-client";
import { casa } from "@/lib/busca";
import type { AgeEvent, Conversation, Task } from "@/lib/types";

/** Com uma letra só, quase tudo casa. */
const MINIMO = 2;
const ESPERA_MS = 200;
const POR_GRUPO = 6;

export function useBusca(termo: string) {
  const [assentado, setAssentado] = useState("");
  const limpo = termo.trim().slice(0, 100);
  useEffect(() => {
    const t = setTimeout(() => setAssentado(limpo), ESPERA_MS);
    return () => clearTimeout(t);
  }, [limpo]);

  const procura = limpo.length >= MINIMO;
  const noServidor = procura && assentado.length >= MINIMO;

  const eventos = useQuery({
    queryKey: ["events", "busca", assentado],
    queryFn: () =>
      api.get<{ events: AgeEvent[] }>("/calendar/events/search", {
        q: assentado,
        limit: POR_GRUPO,
      }),
    enabled: noServidor,
  });
  const conversas = useQuery({
    queryKey: ["conversations", "busca", assentado],
    queryFn: () =>
      api.get<{ items: Conversation[] }>("/conversations", {
        q: assentado,
        limit: POR_GRUPO,
      }),
    enabled: noServidor,
  });
  const tarefas = useQuery({
    queryKey: ["tasks", "todas"],
    queryFn: () => api.get<Task[]>("/tasks", { status: "all" }),
    enabled: procura,
  });

  const fontes = [
    { nome: "seus compromissos", consulta: eventos },
    { nome: "suas tarefas", consulta: tarefas },
    { nome: "suas conversas", consulta: conversas },
  ];
  const falhas = fontes.filter((f) => f.consulta.isError);

  return {
    procura,
    acoes: limpo
      ? ACOES.filter((a) => casa(`${a.rotulo} ${a.termos ?? ""}`, limpo))
      : ACOES,
    eventos: procura ? (eventos.data?.events ?? []) : [],
    tarefas: procura
      ? (tarefas.data ?? [])
          .filter((t) => casa(t.title, limpo))
          // As abertas primeiro; dentro delas, a ordem do servidor.
          .sort((a, b) => Number(a.status === "done") - Number(b.status === "done"))
          .slice(0, POR_GRUPO)
      : [],
    conversas: procura ? (conversas.data?.items ?? []) : [],
    procurando:
      procura && (assentado !== limpo || fontes.some((f) => f.consulta.isFetching)),
    /** Onde a busca falhou, para dizer e tentar de novo. */
    falhou: procura ? falhas.map((f) => f.nome) : [],
    tentarDeNovo: () => falhas.forEach((f) => void f.consulta.refetch()),
  };
}
