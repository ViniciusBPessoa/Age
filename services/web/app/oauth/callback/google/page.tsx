/** Para onde o Google devolve a pessoa depois do consentimento (§4.1.3). */

import type { Metadata } from "next";

import { VoltaDoGoogle } from "@/components/settings/volta-do-google";

export const metadata: Metadata = {
  title: "Google Agenda, Age",
  // O endereço traz o código de acesso: não vai para lugar nenhum.
  referrer: "no-referrer",
};

export default function Page() {
  return <VoltaDoGoogle />;
}
