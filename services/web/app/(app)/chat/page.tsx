/**
 * Chat sem conversa escolhida: o estado vazio (§8.1).
 *
 * A conversa só é criada quando a primeira mensagem é enviada, e não ao
 * abrir a tela. A diferença aparece na sidebar: criar na abertura
 * encheria o histórico de conversas vazias de toda vez que alguém
 * clicou em "nova" e mudou de ideia.
 */

import { ChatScreen } from "@/components/chat/chat-screen";
import { Unauthenticated, apiGet, apiGetOptional } from "@/lib/api-server";
import { lerRoteiro } from "@/lib/roteiro";
import type {
  CalendarRef,
  Credential,
  KeySource,
  Me,
  Preferences,
  ProviderInfo,
} from "@/lib/types";
import { redirect } from "next/navigation";

export const dynamic = "force-dynamic";

export default async function ChatPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const roteiro = lerRoteiro((await searchParams).roteiro);
  let me: Me;
  try {
    me = await apiGet<Me>("/auth/me");
  } catch (err) {
    if (err instanceof Unauthenticated) redirect("/login");
    throw err;
  }

  const [providers, credentials, calendars, preferences, keySource] = await Promise.all(
    [
      apiGetOptional<ProviderInfo[]>("/llm/providers"),
      apiGetOptional<Credential[]>("/llm/credentials"),
      apiGetOptional<CalendarRef[]>("/calendar/calendars"),
      apiGetOptional<Preferences>("/preferences"),
      apiGetOptional<KeySource>("/llm/key-source"),
    ],
  );

  return (
    <ChatScreen
      me={me}
      conversationId={null}
      providers={providers ?? []}
      credentials={credentials ?? []}
      keySource={keySource ?? null}
      calendars={calendars ?? []}
      accountTarget={preferences?.default_target ?? "ask"}
      pedido={roteiro ? { roteiro } : undefined}
    />
  );
}
