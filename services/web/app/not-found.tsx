/** Endereço que não existe. Diz isso e oferece a saída. */

import type { Metadata } from "next";
import Link from "next/link";

import { PaginaDeAviso } from "@/components/pagina-de-aviso";

export const metadata: Metadata = { title: "Página não encontrada, Age" };

export default function NotFound() {
  return (
    <PaginaDeAviso titulo="Esta página não existe.">
      <p>
        O endereço pode ter mudado, ou veio incompleto. Sua agenda continua no lugar.
      </p>
      <p className="mt-5">
        <Link href="/" className="elo">
          Voltar para o Age
        </Link>
      </p>
    </PaginaDeAviso>
  );
}
