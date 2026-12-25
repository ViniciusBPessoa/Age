/**
 * Os tipos da fronteira TS↔Python, com nome de gente.
 *
 * Escritos à mão e conferidos pelo compilador: `tests/api/gerada.ts` vem do
 * OpenAPI do core-api, e `tests/api/confere.ts` faz o `tsc` falhar se um
 * campo daqui não existir lá, faltar ou tiver outro tipo. Mudou a API?
 * Rode `.\age.ps1 gen-types` e corrija o que o `tsc` apontar.
 *
 * Os nomes gerados (`components["schemas"]["TaskOut"]`) não entram na tela,
 * e os comentários abaixo guardam o porquê de cada campo.
 *
 * Nenhum tipo aqui inventa campo: cada um corresponde a um `*Out` de
 * `core-api/app/api/*.py`. Datas chegam como string ISO 8601 — o front
 * só formata, porque todo cálculo de tempo acontece no backend (§9.5).
 */

import type { Fonte } from "@/lib/sse";

export type { Fonte };

// ---------------------------------------------------------------
// Vocabulário do domínio
// ---------------------------------------------------------------

/** §5.6: o que pode ser mexido num replanejamento. */
export type Flexibility = "fixed" | "semi_flexible" | "flexible";

/** §5.7.2: para onde vai o que o assistente propõe. */
export type Target = "event" | "task" | "both" | "ask";

export type TaskStatus = "open" | "done" | "cancelled";
export type Priority = "low" | "normal" | "high" | "urgent";
export type OccurrenceStatus = "planned" | "done" | "skipped" | "moved";
export type PlanStatus =
  | "proposed"
  | "applied"
  | "partially_applied"
  | "rejected"
  | "expired";

/**
 * §5.7: as operações que um item de plano pode carregar.
 *
 * **Em MAIÚSCULAS**, que é como a API devolve (`"CREATE"`, `"MOVE"`).
 * A primeira versão deste tipo declarava minúsculas, e o custo foi
 * invisível: `item.op === "move"` nunca era verdade, então o diff de
 * movimentação e o aviso de evento semi-flexível jamais renderizaram.
 * O TypeScript não reclamava — o tipo é que estava errado.
 */
export type PlanOp =
  | "CREATE"
  | "MOVE"
  | "RESIZE"
  | "DELETE"
  | "COMPLETE"
  | "REORDER"
  | "UPDATE"
  // Liga uma tarefa que já existe a um bloco que já existe (§5.7.1).
  // Não escreve campo em nenhum dos dois: muda só a relação.
  | "LINK";

export interface ApiError {
  error: { code: string; message: string; retryable?: boolean };
}

// ---------------------------------------------------------------
// Conta
// ---------------------------------------------------------------
export interface Me {
  id: string;
  email: string;
  name: string | null;
  timezone: string;
  locale: string;
  role: string;
  email_verified: boolean;
  /** §8.1: 0..3, persistido para o onboarding poder ser retomado. */
  onboarding_step: number;
}

export interface SessionInfo {
  id: string;
  device_label: string | null;
  ip: string | null;
  created_at: string;
  last_used_at: string | null;
  is_current: boolean;
}

// ---------------------------------------------------------------
// LLM (§3.1)
// ---------------------------------------------------------------
export interface ProviderInfo {
  key: string;
  name: string;
  models: string[];
  default_model: string;
  /**
   * Modelos deste provedor que aceitam imagem.
   *
   * Opcional porque um backend anterior a este campo nao o manda, e
   * ausente significa "nenhum" — esconder o botao de anexo e melhor
   * que oferecer um anexo que o worker vai descartar.
   */
  vision_models?: string[];
  /**
   * Se este provedor tem busca na web pela propria API (§5.1.3).
   *
   * Opcional pelo mesmo motivo do `vision_models`: backend anterior a
   * este campo nao o manda, e ausente significa "nao tem" -- esconder
   * o botao e melhor que oferecer uma pesquisa que nao acontece.
   */
  web_search?: boolean;
}

/** Note a ausência de `api_key`: é deliberada no backend (§4.3). */
export interface Credential {
  id: string;
  provider_key: string;
  key_last4: string;
  default_model: string | null;
  label: string | null;
  is_active: boolean;
  last_verified_at: string | null;
  last_error: string | null;
  created_at: string;
}

/**
 * De qual chave as mensagens deste usuário dependem (§3451).
 *
 * `"instance"` é o modo em que o operador fornece a chave: a pessoa não
 * precisa criar conta em provedor nenhum para mandar a primeira
 * mensagem, e o uso é limitado por cota. `"user"` é quem colou a
 * própria chave — sem cota, porque paga. `"none"` é quando não há
 * nenhuma das duas, e aí o chat não responde.
 */
export interface KeySource {
  source: "user" | "instance" | "none";
  provider_key: string | null;
  model: string | null;
  /** Gasto do mês corrente pago pela instância, em USD. */
  used_usd: number | null;
  /** `null` = ilimitado, o que vale para `"user"` e para contas liberadas. */
  limit_usd: number | null;
}

export interface VerifyResult {
  ok: boolean;
  error_code: string | null;
  message: string | null;
  capabilities: Record<string, unknown> | null;
}

// ---------------------------------------------------------------
// Agenda (§3.2)
// ---------------------------------------------------------------
export interface CalendarRef {
  id: string;
  name: string;
  timezone: string;
  is_primary: boolean;
  writable: boolean;
  color: string | null;
}

export interface AgeEvent {
  id: string;
  calendar_id: string;
  title: string;
  start: string;
  end: string;
  all_day: boolean;
  description: string | null;
  location: string | null;
  recurrence: string | null;
  flexibility: Flexibility;
  created_by_age: boolean;
  etag: string | null;
  /** Cor de categoria (migration 0015). `null` usa a cor do tipo. */
  color: EventColor | null;
  /** A série a que pertence, quando se repete (§5.5.1). */
  series_id: string | null;
  /** De onde veio. Preenchido, o compromisso só se muda no app de origem. */
  external: {
    provider: string;
    calendar: string;
    busy: boolean;
    link: string | null;
  } | null;
}

export interface EventList {
  events: AgeEvent[];
  count: number;
  /** `false`: parte do período ainda não foi lida do Google. */
  external_ready: boolean;
}

/** Até onde apagar um compromisso que se repete. */
export type AlcanceDaSerie = "este" | "seguintes" | "todos";

/** As onze cores de evento. Espelho de `EVENT_COLORS` no core-api. */
export type EventColor =
  | "tomate"
  | "tangerina"
  | "banana"
  | "salvia"
  | "manjericao"
  | "pavao"
  | "mirtilo"
  | "lavanda"
  | "uva"
  | "flamingo"
  | "grafite";

export interface Slot {
  start: string;
  end: string;
  score: number;
  reasons: string[];
}

// ---------------------------------------------------------------
// Tarefas (§3.3)
// ---------------------------------------------------------------
export interface TaskListRef {
  id: string;
  name: string;
  is_default: boolean;
  writable: boolean;
  color: string | null;
}

/** §5.7.1: o bloco de tempo que reserva uma tarefa. */
export interface Reserved {
  event_ref_kind: string;
  event_ref_id: string;
  title: string;
  start: string;
  end: string;
  minutes: number;
}

export interface Task {
  id: string;
  ref_kind: string;
  list_id: string;
  title: string;
  notes: string | null;
  due_date: string | null;
  due_at: string | null;
  status: TaskStatus;
  completed_at: string | null;
  priority: Priority | null;
  labels: string[];
  estimated_min: number | null;
  position: number | null;
  is_overdue: boolean;
  reserved: Reserved[];
  reserved_minutes: number;
  /** Medido pelo Pomodoro (§7.4). */
  focused_minutes: number;
  provider_name: string | null;
  /** §3.3.2: campos que o provedor não guardou. A UI mostra no item. */
  dropped_fields: string[];
}

export interface TaskOverview {
  total_open: number;
  overdue: Task[];
  due_soon: Task[];
  without_due_count: number;
  unscheduled_due_soon: Task[];
  estimated_minutes_unscheduled: number;
  summary_text: string;
}

// ---------------------------------------------------------------
// Planos (§5.7)
// ---------------------------------------------------------------
export interface Conflict {
  kind: string;
  message: string;
  severity: string;
}

export interface PlanItem {
  id: string;
  /** `record`: um registro (sessão feita, preferência) que espera
   *  aprovação porque a conversa leu conteúdo de fora. */
  target: "event" | "task" | "record";
  op: PlanOp;
  reason: string;
  before: Record<string, unknown> | null;
  after: Record<string, unknown> | null;
  conflicts: Conflict[];
  /** §5.7.1: o par tarefa+evento se aprova e se desfaz junto. */
  links: string[];
  /** Blocos que já estavam na agenda e que esta tarefa passa a cobrir,
   *  como `[tipo, id]`. Fora de `links` porque não esperam aprovação. */
  event_refs?: string[][];
  status: string;
  is_blocking: boolean;
  /** O que está na tela. Volta no `apply` (ver `versoesVistas`). */
  versao?: string;
}

export interface Plan {
  id: string;
  conversation_id: string | null;
  origin_note: string | null;
  status: PlanStatus;
  summary: string;
  items: PlanItem[];
  created_at: string;
  expires_at: string;
  is_expired: boolean;
}

export interface ApplyResult {
  status: string;
  applied_count: number;
  /*
   * O backend manda `error`, nunca `reason`: `ApplyOut.failed` e
   * montado com {"item_id": ..., "error": ...}. Com as duas chaves
   * opcionais, ler `failed[0].reason` devolvia `undefined` sem um
   * unico erro de tipo. Nao-opcional agora, para o compilador cobrar.
   */
  failed: { item_id: string; error: string }[];
  manual_fix_needed: string[];
  message: string;
}

// ---------------------------------------------------------------
// Conversas (§6.2)
// ---------------------------------------------------------------
/** Carga por dia: `GET /calendar/workload`. */
export interface Workload {
  days: {
    /** `YYYY-MM-DD`, no fuso da conta. */
    day: string;
    busy_hours: number;
    event_count: number;
    over_limit: boolean;
  }[];
  max_hours_per_day: number;
}

export interface Conversation {
  id: string;
  title: string | null;
  title_is_auto: boolean;
  provider_key: string | null;
  model: string | null;
  target_default: Target;
  pinned_at: string | null;
  archived_at: string | null;
  last_message_at: string | null;
  message_count: number;
  created_at: string;
  /**
   * §8.1: quantos eventos e tarefas esta conversa colocou na vida da
   * pessoa — o `8📅` / `6📋` da sidebar.
   *
   * Conta item com `status = 'applied'`, não plano aplicado: aprovação
   * é granular (§5.8), então um plano parcialmente aplicado tem itens
   * dentro e itens fora, e só os primeiros entraram na agenda.
   */
  applied_events: number;
  applied_tasks: number;
}

export interface MessageAttachment {
  id: string;
  filename: string;
  /** `image/*` ou `application/pdf`. */
  media_type: string;
  size_bytes: number;
  /** Só em PDF: quantas páginas o documento tem. */
  page_count?: number | null;
  /** Só em PDF, na resposta do upload: quantas foram lidas. */
  pages_read?: number | null;
}

export interface Message {
  id: string;
  role: "user" | "assistant" | "system" | "tool";
  content: string | null;
  provider_key: string | null;
  model: string | null;
  /** Do PAR (pergunta + resposta), guardado na resposta: o provedor
   * cobra o prompt inteiro, que já inclui a pergunta. `null` na
   * mensagem do usuário e no histórico anterior à migration 0012. */
  prompt_tokens: number | null;
  completion_tokens: number | null;
  estimated_cost_usd: number | null;
  /** Imagens anexadas. Vazio na esmagadora maioria das mensagens. */
  attachments?: MessageAttachment[];
  /**
   * As páginas que a busca na web usou (§5.1.3).
   *
   * Gravadas na mensagem para sobreviverem ao F5: o rastro das
   * ferramentas vive só no estado do turno, e recarregar a página o
   * apagava — a pessoa voltava a não saber de onde veio a resposta.
   */
  fontes?: Fonte[];
  created_at: string;
}

/** Uma página de `GET /conversations/{id}/messages`. */
export interface MessagePage {
  items: Message[];
  next_cursor: string | null;
  /** O turno que ainda não respondeu a última mensagem. */
  pending_turn_id: string | null;
}

// ---------------------------------------------------------------
// Uso e custo (§12)
// ---------------------------------------------------------------
export interface UsageBucket {
  /** "2026-10-20", já no fuso da conta. */
  day: string;
  prompt_tokens: number;
  completion_tokens: number;
  cached_prompt_tokens: number | null;
  /** `null` = custo desconhecido, que é diferente de zero. */
  estimated_cost_usd: number | null;
}

export interface UsageByModel {
  provider_key: string;
  model: string;
  prompt_tokens: number;
  completion_tokens: number;
  cached_prompt_tokens: number | null;
  estimated_cost_usd: number | null;
  turns: number;
}

export interface UsageSummary {
  period_start: string;
  period_end: string;
  bucket: "day" | "week" | "month";
  timezone: string;
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  cached_prompt_tokens: number | null;
  estimated_cost_usd: number | null;
  turns: number;
  show_cost: boolean;
  buckets: UsageBucket[];
  by_model: UsageByModel[];
}

export interface TurnAccepted {
  turn_id: string;
  message_id: string;
  stream_url: string;
}

// ---------------------------------------------------------------
// Estudo (§5.9.3)
// ---------------------------------------------------------------
export interface Subject {
  id: string;
  name: string;
  deadline: string | null;
  status: string;
  total_estimated_min: number | null;
  sessions_planned: number;
  sessions_done: number;
}

/** Google Agenda (§3.2.5). */
export interface GoogleCalendar {
  id: string;
  name: string;
  color: string | null;
  read: boolean;
  /** O assistente vê os títulos; desligado, só o horário ocupado. */
  titles: boolean;
  shared: boolean;
}

export interface GoogleConnection {
  id: string;
  provider: string;
  account: string | null;
  status: "active" | "expired" | "error";
  last_synced_at: string | null;
  calendars: GoogleCalendar[];
  mirror: {
    enabled: boolean;
    needs_consent: boolean;
    paused: "calendar_gone" | "many_deleted" | null;
  };
}

export interface GoogleConnections {
  available: boolean;
  connections: GoogleConnection[];
}

/** Lembrete antes do compromisso (§5.12). `minutes: null` é desligado. */
export interface ReminderDevice {
  id: string;
  label: string | null;
  created_at: string;
  endpoint_hash: string;
}

export interface Reminders {
  minutes: number | null;
  public_key: string;
  devices: ReminderDevice[];
}

/** Prova (§5.11). A lista já vem na ordem em que pedem estudo. */
export interface Exam {
  id: string;
  event_id: string;
  subject: string;
  title: string;
  start: string;
  end: string;
  all_day: boolean;
  weight: number | null;
  location: string | null;
  days_left: number;
  estimated_min: number;
  done_min: number;
  reason: string;
}

export interface SubjectProgress {
  subject_id: string;
  name: string;
  deadline: string | null;
  total_estimated_min: number;
  total_done_min: number;
  sessions_planned: number;
  sessions_done: number;
  sessions_skipped: number;
  topics_total: number;
  topics_completed: number;
  completion: number;
  focused_min: number;
}

/** §8.1 "marcação rápida": sessão que passou e não foi marcada. */
export interface PendingSession {
  id: string;
  topic: string;
  subject: string;
  scheduled_start: string;
  scheduled_end: string;
  kind: string;
  part: number | null;
  of_parts: number | null;
  /** Medido pelo Pomodoro nesta sessão (§7.4). */
  focused_min: number;
}

// ---------------------------------------------------------------
// Rotinas (§5.9.4)
// ---------------------------------------------------------------
export interface Routine {
  id: string;
  title: string;
  rrule: string;
  duration_min: number;
  flexibility: Flexibility;
  target_per_week: number | null;
  category: string | null;
  started_at: string;
  paused_at: string | null;
  ended_at: string | null;
  is_active: boolean;
  next_occurrence: string | null;
}

export interface Occurrence {
  routine_id: string;
  routine_title: string;
  start: string;
  end: string;
  status: OccurrenceStatus;
  actual_min: number | null;
  moved_to: string | null;
}

/**
 * §5.9.4: aderência **sem streak**, e a ausência é o ponto.
 *
 * Não existe campo de ofensiva aqui porque não existe no backend, e não
 * existe no backend por decisão de produto: streak transforma uma falta
 * em perda de progresso, e aí um dia ruim faz a pessoa abandonar a
 * série inteira. Um teste no core-api cobra essa ausência.
 *
 * `moved` é contado separado de `skipped` pelo mesmo raciocínio: quem
 * mudou a academia de terça para quinta e foi, cumpriu.
 */
export interface Adherence {
  routine_id: string | null;
  routine_title: string;
  planned: number;
  done: number;
  skipped: number;
  moved: number;
  total_minutes_done: number;
  target_per_week: number | null;
  per_week: number;
  completion: number;
  meets_target: boolean | null;
}

export interface RoutineConflict {
  start: string;
  end: string;
  with_title: string;
  blocking: boolean;
}

export interface RoutinePreview {
  occurrences: Occurrence[];
  conflicts: RoutineConflict[];
  blocking_count: number;
}

// ---------------------------------------------------------------
// Preferências (§5.4)
// ---------------------------------------------------------------
export type AutonomyLevel = "propose" | "auto_create" | "auto_all";

export interface Preferences {
  working_hours: Record<string, unknown> | null;
  blocked_windows: Record<string, unknown> | null;
  /** Lista de faixas, não mapa por dia: a preferência de horário de
   * estudo é a mesma em qualquer dia, ao contrário de `working_hours`. */
  preferred_study_times: unknown[] | null;
  session_min: number;
  session_max: number;
  break_min: number;
  max_hours_per_day: number;
  buffer_min: number;
  autonomy_level: AutonomyLevel;
  spaced_repetition_enabled: boolean;
  default_target: Target;
  private_mode: boolean;
  /** Já com o teto da instância aplicado pelo servidor: é a resposta
   * final de "mostro dinheiro?", não o valor cru da coluna. */
  show_cost_usd: boolean;
}

// ---------------------------------------------------------------
// Pomodoro (§7.4)
// ---------------------------------------------------------------
export interface PomodoroConnection {
  connected: boolean;
  created_at: string | null;
  last_used_at: string | null;
}

/** A única vez em que o token chega ao navegador. */
export interface PomodoroToken {
  token: string;
  created_at: string;
}

// ---------------------------------------------------------------
// Privacidade (§6.2.5, §9.6)
// ---------------------------------------------------------------
/**
 * Os três limites honestos de §6.2.5, vindos da API.
 *
 * O texto NÃO é duplicado na tela: vem daqui. O backend os mantém em
 * constantes de módulo justamente para que tela e resposta não
 * divirjam, e repetir as frases no componente desfaria isso.
 */
export interface PrivacyLimits {
  llm: string;
  backup: string;
  external_events: string;
  undo_window_days: number;
}

export interface ExportCounts {
  conversations: number;
  messages: number;
  events: number;
  tasks: number;
  routines: number;
  study_subjects: number;
  plans: number;
  focus_sessions: number;
}

export interface DeletionPreview {
  scope: string;
  will_delete: ExportCounts;
  will_preserve: string[];
  limits: PrivacyLimits;
  undo_until: string;
  external_events_created: number;
}

// ---------------------------------------------------------------
// Relatório (§5.9.9)
// ---------------------------------------------------------------
/**
 * Planejado vs. realizado, com `summary_text` pronto do backend.
 *
 * A UI mostra `summary_text` em vez de montar a frase: §5.9.9 proíbe
 * elogio vazio ("parabéns" com 2 de 6 sessões feitas destrói a
 * confiança em todo o resto), e essa regra é do domínio. Remontar o
 * texto no componente seria reabrir a decisão onde ela não é testada.
 */
export interface PeriodReport {
  period_start: string;
  period_end: string;
  study_planned: number;
  study_done: number;
  study_skipped: number;
  study_planned_minutes: number;
  study_done_minutes: number;
  study_completion: number;
  routines: Adherence[];
  events_total: number;
  focus_minutes: number;
  patterns: string[];
  summary_text: string;
}

// ---------------------------------------------------------------
// Mudança externa (§5.10)
// ---------------------------------------------------------------
export interface ExternalChange {
  id: string;
  change_kind: string;
  title: string | null;
  starts_at: string | null;
  ends_at: string | null;
  conflicts_with_title: string | null;
  detected_at: string;
  is_conflict: boolean;
}

/**
 * §5.10: reativo, nunca notificação.
 *
 * O front chama ao abrir o chat e mostra `summary_text` uma vez. O
 * `acknowledge=true` é o que impede a mesma reunião de ser anunciada em
 * toda mensagem — sem ele o produto deixaria de ser reativo e passaria
 * a perseguir o usuário.
 */
export interface ExternalChanges {
  changes: ExternalChange[];
  conflict_count: number;
  summary_text: string;
}
