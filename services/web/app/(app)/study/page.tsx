import { redirect } from "next/navigation";

import { StudyScreen } from "@/components/study/study-screen";
import { Unauthenticated, apiGet } from "@/lib/api-server";
import type { Me } from "@/lib/types";

export const dynamic = "force-dynamic";

export default async function StudyPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const { prova } = await searchParams;
  let me: Me;
  try {
    me = await apiGet<Me>("/auth/me");
  } catch (err) {
    if (err instanceof Unauthenticated) redirect("/login");
    throw err;
  }

  return (
    <StudyScreen
      timezone={me.timezone}
      pedido={prova === "nova" ? { prova } : undefined}
    />
  );
}
