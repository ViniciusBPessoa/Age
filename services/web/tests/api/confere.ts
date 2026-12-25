/**
 * `lib/types.ts` conferido contra o OpenAPI, em compilação.
 *
 * `gerada.ts` vem de `openapi.json`, que vem do core-api
 * (`.\age.ps1 gen-types`). Os nomes gerados são fiéis e ilegíveis
 * (`components["schemas"]["TaskOut"]`), então a tela continua usando os de
 * `types.ts`, e este arquivo faz o `tsc` recusar os dois quando divergem:
 *
 * - campo que a API não manda, ou que ela exige e o tipo esqueceu;
 * - campo com tipo que não recebe o que a API manda.
 *
 * Só existe para o compilador: não exporta nada que rode.
 */

import type * as T from "@/lib/types";

import type { components } from "./gerada";

type Schemas = components["schemas"];

/**
 * Um texto da API pode ser declarado aqui como lista de literais
 * (`"CREATE" | "MOVE"`): o OpenAPI traz `string` solta nesses campos, e a
 * caixa deles é conferida em `tests/contract.test.ts`.
 */
type Alargado<X> = X extends string
  ? string
  : X extends readonly (infer I)[]
    ? Alargado<I>[]
    : X extends object
      ? { [K in keyof X]: Alargado<X[K]> }
      : X;

/** A resposta traz todos os campos, mesmo os que o schema dá como opcionais. */
type Cheio<X> = X extends readonly (infer I)[]
  ? Cheio<I>[]
  : X extends object
    ? { [K in keyof X]-?: Cheio<X[K]> }
    : X;

type Faltando<Tela, Api> = Exclude<keyof Api, keyof Tela>;
type Inventado<Tela, Api> = Exclude<keyof Tela, keyof Api>;
type Incompativel<Tela, Api> = {
  [K in keyof Tela & keyof Api]-?: Alargado<
    Cheio<Exclude<Api[K], undefined>>
  > extends Alargado<Tela[K]>
    ? never
    : K;
}[keyof Tela & keyof Api];

/** `true`, ou o nome dos campos errados na mensagem do compilador. */
type Confere<Tela, Api, SabidoFaltar = never> = [
  | Exclude<Faltando<Tela, Api>, SabidoFaltar>
  | Inventado<Tela, Api>
  | Incompativel<Tela, Api>,
] extends [never]
  ? true
  : {
      faltando: Exclude<Faltando<Tela, Api>, SabidoFaltar>;
      inventado: Inventado<Tela, Api>;
      incompativel: Incompativel<Tela, Api>;
    };

type Verdade<X extends true> = X;

export type Conferidos = [
  Verdade<Confere<T.Me, Schemas["MeResponse"]>>,
  Verdade<Confere<T.SessionInfo, Schemas["SessionInfo"]>>,
  Verdade<Confere<T.ProviderInfo, Schemas["ProviderInfo"]>>,
  Verdade<Confere<T.Credential, Schemas["CredentialOut"]>>,
  Verdade<Confere<T.KeySource, Schemas["KeySourceOut"]>>,
  Verdade<Confere<T.VerifyResult, Schemas["VerifyResult"]>>,
  Verdade<Confere<T.CalendarRef, Schemas["CalendarOut"]>>,
  Verdade<Confere<T.AgeEvent, Schemas["EventOut"]>>,
  Verdade<Confere<T.Workload, Schemas["WorkloadOut"]>>,
  Verdade<Confere<T.Slot, Schemas["SlotOut"]>>,
  Verdade<Confere<T.TaskListRef, Schemas["TaskListOut"]>>,
  Verdade<Confere<T.Reserved, Schemas["ReservedOut"]>>,
  Verdade<Confere<T.Task, Schemas["TaskOut"]>>,
  Verdade<Confere<T.TaskOverview, Schemas["OverviewOut"]>>,
  Verdade<Confere<T.Conflict, Schemas["app__api__plans__ConflictOut"]>>,
  Verdade<Confere<T.RoutineConflict, Schemas["app__api__routines__ConflictOut"]>>,
  Verdade<Confere<T.PlanItem, Schemas["PlanItemOut"]>>,
  Verdade<Confere<T.Plan, Schemas["PlanOut"]>>,
  Verdade<Confere<T.ApplyResult, Schemas["ApplyOut"]>>,
  Verdade<Confere<T.Conversation, Schemas["ConversationOut"]>>,
  Verdade<Confere<T.Message, Schemas["MessageOut"]>>,
  Verdade<Confere<T.MessagePage, Schemas["MessageList"]>>,
  Verdade<Confere<T.MessageAttachment, Schemas["AttachmentOut"]>>,
  Verdade<Confere<T.TurnAccepted, Schemas["TurnAccepted"]>>,
  Verdade<Confere<T.UsageBucket, Schemas["UsageBucketOut"]>>,
  Verdade<Confere<T.UsageByModel, Schemas["UsageByModelOut"]>>,
  Verdade<Confere<T.UsageSummary, Schemas["UsageReportOut"]>>,
  Verdade<Confere<T.Subject, Schemas["SubjectOut"]>>,
  Verdade<Confere<T.Exam, Schemas["ExamOut"]>>,
  Verdade<Confere<T.EventList, Schemas["EventList"]>>,
  Verdade<Confere<T.GoogleCalendar, Schemas["ExternalCalendar"]>>,
  Verdade<Confere<T.GoogleConnection, Schemas["ConnectionOut"]>>,
  Verdade<Confere<T.GoogleConnections, Schemas["ConnectionList"]>>,
  Verdade<Confere<T.ReminderDevice, Schemas["ReminderDevice"]>>,
  Verdade<Confere<T.Reminders, Schemas["ReminderSettings"]>>,
  Verdade<Confere<T.SubjectProgress, Schemas["ProgressOut"]>>,
  Verdade<Confere<T.Routine, Schemas["RoutineOut"]>>,
  Verdade<Confere<T.Occurrence, Schemas["OccurrenceOut"]>>,
  Verdade<Confere<T.Adherence, Schemas["AdherenceOut"]>>,
  Verdade<Confere<T.RoutinePreview, Schemas["PreviewOut"]>>,
  Verdade<Confere<T.Preferences, Schemas["PreferencesOut"]>>,
  Verdade<Confere<T.PomodoroConnection, Schemas["ConexaoOut"]>>,
  Verdade<Confere<T.PomodoroToken, Schemas["TokenOut"]>>,
  Verdade<Confere<T.PrivacyLimits, Schemas["LimitsOut"]>>,
  Verdade<Confere<T.ExportCounts, Schemas["ExportCounts"]>>,
  Verdade<Confere<T.DeletionPreview, Schemas["DeletionPreviewOut"]>>,
  Verdade<Confere<T.PeriodReport, Schemas["ReportOut"]>>,
  Verdade<Confere<T.ExternalChange, Schemas["ExternalChangeOut"]>>,
  Verdade<Confere<T.ExternalChanges, Schemas["ExternalChangesOut"]>>,
];
