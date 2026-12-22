/**
 * Navegação principal.
 *
 * Coluna à esquerda a partir de 768px, barra embaixo no celular. São só
 * palavras: as seis áreas cabem inteiras e legíveis em 360px sem ícone,
 * e nenhuma fica escondida atrás de um "Mais". A busca e os Ajustes, que
 * não são áreas, ficam no topo de cada tela no celular.
 *
 * A área atual tem peso E sublinhado, não só cor.
 */

"use client";

import { BotaoDeTema } from "@/components/seletor-de-tema";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import {
  IconCalendar,
  IconChat,
  IconLogout,
  IconReport,
  IconRoutine,
  IconSearch,
  IconSettings,
  IconStudy,
  IconTasks,
  NomeDoAge,
  cx,
} from "@/components/ui";
import { auth } from "@/lib/api-client";
import { abrirBusca } from "@/lib/busca";
import { lerUltimaConversa } from "@/lib/ultimo-lugar";
import type { Me } from "@/lib/types";

const AREAS = [
  { href: "/chat", label: "Conversa", Icon: IconChat },
  { href: "/calendar", label: "Agenda", Icon: IconCalendar },
  { href: "/tasks", label: "Tarefas", Icon: IconTasks },
  { href: "/study", label: "Estudo", Icon: IconStudy },
  { href: "/routines", label: "Rotinas", Icon: IconRoutine },
  { href: "/report", label: "Relatório", Icon: IconReport },
] as const;

const ITEM_DE_CONTA =
  "flex h-9 w-full items-center gap-3 rounded-lg px-3 text-sm text-muted transition-colors hover:bg-surface-2 hover:text-ink";

export function AppNav({ me }: { me: Me }) {
  const pathname = usePathname();
  const router = useRouter();

  const isActive = (href: string) =>
    pathname === href || pathname.startsWith(`${href}/`);

  /*
   * "Conversa" volta para a conversa que estava aberta (§8.1).
   *
   * Antes o `href` era `/chat` fixo, então sair para a agenda e voltar
   * sempre caía na tela vazia: a conversa continuava existindo na
   * lista, mas era preciso achá-la e clicar de novo.
   *
   * Lido num efeito e guardado em estado porque `localStorage` não
   * existe no servidor, e usá-lo direto no `href` durante a
   * renderização daria divergência de hidratação.
   */
  const [ultimaConversa, setUltimaConversa] = useState<string | null>(null);

  useEffect(() => {
    setUltimaConversa(lerUltimaConversa());
    // Reage à navegação: ao voltar da agenda o valor guardado pode ter
    // mudado, e um array de dependências vazio congelaria o primeiro.
  }, [pathname]);

  const destino = (href: string) =>
    href === "/chat" && ultimaConversa ? `/chat/${ultimaConversa}` : href;

  async function logout() {
    await auth.logout().catch(() => undefined);
    router.replace("/login");
  }

  return (
    <>
      <nav
        aria-label="Áreas do Age"
        className="sticky top-0 hidden h-dvh w-48 shrink-0 flex-col overflow-y-auto px-3 pb-4 pt-7 md:flex lg:w-52"
      >
        <Link href="/chat" className="mb-7 w-fit rounded-lg px-3">
          <NomeDoAge />
        </Link>

        <button
          type="button"
          onClick={abrirBusca}
          aria-keyshortcuts="Control+K Meta+K"
          className="mb-3 flex h-10 items-center gap-3 rounded-lg border border-line-strong bg-surface px-3 text-base text-ink-2 transition-colors hover:bg-surface-2 hover:text-ink"
        >
          <IconSearch className="h-[18px] w-[18px]" />
          Buscar
          <kbd aria-hidden className="ml-auto font-sans text-xs text-muted">
            Ctrl K
          </kbd>
        </button>

        <ul className="flex-1 space-y-0.5">
          {AREAS.map(({ href, label, Icon }) => {
            const active = isActive(href);
            return (
              <li key={href}>
                <Link
                  href={destino(href)}
                  aria-current={active ? "page" : undefined}
                  className={cx(
                    "flex h-10 items-center gap-3 rounded-lg px-3 text-base transition-colors",
                    active
                      ? "bg-surface-3 font-semibold text-ink"
                      : "text-ink-2 hover:bg-surface-2 hover:text-ink",
                  )}
                >
                  <Icon className="h-[18px] w-[18px]" />
                  {label}
                </Link>
              </li>
            );
          })}
        </ul>

        <div className="mt-6">
          <p className="truncate px-3 pb-1 text-sm text-muted">
            {me.name ?? me.email.split("@")[0]}
          </p>
          <Link
            href="/settings"
            aria-current={isActive("/settings") ? "page" : undefined}
            className={cx(
              ITEM_DE_CONTA,
              isActive("/settings") && "bg-surface-3 font-semibold text-ink",
            )}
          >
            <IconSettings className="h-[18px] w-[18px]" />
            Configurações
          </Link>
          <BotaoDeTema comTexto />
          <button type="button" onClick={logout} className={ITEM_DE_CONTA}>
            <IconLogout className="h-[18px] w-[18px]" />
            Sair
          </button>
        </div>
      </nav>

      {/* `env(safe-area-inset-bottom)`: fora da barra de gestos do iOS. */}
      <nav
        aria-label="Áreas do Age"
        className="fixed inset-x-0 bottom-0 z-40 flex border-t border-line bg-canvas px-1 pb-[env(safe-area-inset-bottom)] md:hidden"
      >
        {AREAS.map(({ href, label }) => {
          const active = isActive(href);
          return (
            <Link
              key={href}
              href={destino(href)}
              aria-current={active ? "page" : undefined}
              className={cx(
                "flex h-[3.25rem] flex-auto items-center justify-center text-xs min-[400px]:text-sm",
                active ? "font-semibold text-ink" : "text-muted",
              )}
            >
              <span
                className={cx("py-1", active && "shadow-[0_2px_0_rgb(var(--ink))]")}
              >
                {label}
              </span>
            </Link>
          );
        })}
      </nav>
    </>
  );
}
