import { redirect } from "next/navigation";

import { TasksScreen } from "@/components/tasks/tasks-screen";
import { Unauthenticated, apiGet } from "@/lib/api-server";
import type { Me } from "@/lib/types";

export const dynamic = "force-dynamic";

export default async function TasksPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const { nova, tarefa } = await searchParams;
  let me: Me;
  try {
    me = await apiGet<Me>("/auth/me");
  } catch (err) {
    if (err instanceof Unauthenticated) redirect("/login");
    throw err;
  }

  const pedido =
    nova || tarefa
      ? { nova: nova === "1", tarefa: typeof tarefa === "string" ? tarefa : undefined }
      : undefined;
  return <TasksScreen timezone={me.timezone} pedido={pedido} />;
}
