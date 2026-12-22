"use client";

import { useEffect, useState } from "react";

import { Section } from "@/components/settings/secao";
import { Button } from "@/components/ui";
import { useConvite } from "@/lib/instalar";

/** Some quando o Age já está aberto como aplicativo. */
export function InstalarSection() {
  const instalar = useConvite();
  const [instalado, setInstalado] = useState(false);
  useEffect(
    () =>
      setInstalado(
        globalThis.matchMedia?.("(display-mode: standalone)").matches ?? false,
      ),
    [],
  );
  if (instalado) return null;
  return (
    <Section title="Instalar no aparelho">
      <p className="max-w-[36rem] text-sm leading-relaxed text-muted">
        O Age abre pelo ícone, em tela cheia, como os outros aplicativos. Ele continua
        precisando de internet: sua agenda não fica guardada no aparelho.
      </p>
      {instalar ? (
        <Button className="mt-4" onClick={() => void instalar()}>
          Instalar o Age
        </Button>
      ) : (
        <ul className="mt-4 max-w-[36rem] space-y-1.5 text-sm leading-relaxed text-ink-2">
          <li>No iPhone ou iPad: Compartilhar, depois “Adicionar à Tela de Início”.</li>
          <li>No Android: menu do navegador, depois “Instalar aplicativo”.</li>
        </ul>
      )}
    </Section>
  );
}
