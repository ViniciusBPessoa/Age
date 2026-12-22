/** O que a paleta de busca executa, além de encontrar coisas. */

import {
  IconCalendar,
  IconChat,
  IconMonitor,
  IconMoon,
  IconPlus,
  IconReport,
  IconRoutine,
  IconSettings,
  IconStudy,
  IconSun,
  IconTasks,
} from "@/components/ui";
import { aplicarPreferencia } from "@/lib/tema";

export interface Acao {
  id: string;
  rotulo: string;
  /** Outras palavras que também a encontram. */
  termos?: string;
  Icone: typeof IconPlus;
  /** Um endereço, ou o que fazer sem sair da tela. */
  destino: string | (() => void);
}

export const ACOES: Acao[] = [
  {
    id: "novo-compromisso",
    rotulo: "Novo compromisso",
    termos: "criar marcar evento agenda",
    Icone: IconPlus,
    destino: "/calendar?novo=1",
  },
  {
    id: "nova-tarefa",
    rotulo: "Nova tarefa",
    termos: "criar adicionar",
    Icone: IconPlus,
    destino: "/tasks?nova=1",
  },
  {
    id: "nova-conversa",
    rotulo: "Nova conversa",
    termos: "criar chat perguntar",
    Icone: IconPlus,
    destino: "/chat",
  },
  {
    id: "planejar-semana",
    rotulo: "Planejar a semana",
    termos: "organizar roteiro próximos dias",
    Icone: IconChat,
    destino: "/chat?roteiro=semana",
  },
  {
    id: "agenda",
    rotulo: "Ir para Agenda",
    termos: "calendário semana",
    Icone: IconCalendar,
    destino: "/calendar",
  },
  { id: "tarefas", rotulo: "Ir para Tarefas", Icone: IconTasks, destino: "/tasks" },
  {
    id: "conversa",
    rotulo: "Ir para Conversa",
    termos: "chat",
    Icone: IconChat,
    destino: "/chat",
  },
  { id: "estudo", rotulo: "Ir para Estudo", Icone: IconStudy, destino: "/study" },
  {
    id: "rotinas",
    rotulo: "Ir para Rotinas",
    termos: "hábitos",
    Icone: IconRoutine,
    destino: "/routines",
  },
  {
    id: "relatorio",
    rotulo: "Ir para Relatório",
    Icone: IconReport,
    destino: "/report",
  },
  {
    id: "configuracoes",
    rotulo: "Abrir Configurações",
    termos: "ajustes preferências chave",
    Icone: IconSettings,
    destino: "/settings",
  },
  {
    id: "tema-claro",
    rotulo: "Usar tema claro",
    termos: "aparência",
    Icone: IconSun,
    destino: () => aplicarPreferencia("claro"),
  },
  {
    id: "tema-escuro",
    rotulo: "Usar tema escuro",
    termos: "aparência",
    Icone: IconMoon,
    destino: () => aplicarPreferencia("escuro"),
  },
  {
    id: "tema-sistema",
    rotulo: "Usar o tema do sistema",
    termos: "aparência automático",
    Icone: IconMonitor,
    destino: () => aplicarPreferencia("sistema"),
  },
];
