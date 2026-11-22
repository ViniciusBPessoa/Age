import type { Metadata } from "next";
import type { ReactNode } from "react";

// A página leva um token na URL: buscador nenhum deve guardá-la.
export const metadata: Metadata = {
  title: "Criar senha nova · Age",
  robots: { index: false, follow: false },
  referrer: "no-referrer",
};

export default function Layout({ children }: { children: ReactNode }) {
  return children;
}
