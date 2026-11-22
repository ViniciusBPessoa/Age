"use client";

/**
 * Criar a senha nova a partir do link do e-mail.
 *
 * O token chega na URL (`?token=...`) e sai dela no primeiro instante:
 * `history.replaceState` troca o endereço por `/redefinir-senha` sem
 * recarregar. Enquanto estiver na barra, ele vai parar no histórico do
 * navegador, numa captura de tela ou num "copiar link" distraído. E o
 * `Referrer-Policy: no-referrer` desta rota (next.config.ts) impede que
 * ele vaze para qualquer recurso de fora.
 *
 * Depois de trocar, a pessoa entra de novo com a senha nova: o reset
 * derruba todas as sessões, inclusive a deste navegador.
 */

import Link from "next/link";
import { useEffect, useState } from "react";

import { CampoSenha } from "@/components/auth/campo-senha";
import { Button, Field, IconAlert } from "@/components/ui";
import { RequestFailed, auth } from "@/lib/api-client";

const MINIMO = 10;

export default function RedefinirSenhaPage() {
  // `undefined` = ainda lendo a URL; `null` = não veio token.
  const [token, setToken] = useState<string | null | undefined>(undefined);
  const [senha, setSenha] = useState("");
  const [pronto, setPronto] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const lido = new URLSearchParams(window.location.search).get("token");
    setToken(lido);
    if (lido) window.history.replaceState(null, "", "/redefinir-senha");
  }, []);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!token) return;
    setError(null);
    setBusy(true);
    try {
      await auth.resetPassword(token, senha);
      setPronto(true);
    } catch (err) {
      setError(
        err instanceof RequestFailed
          ? err.message
          : "Não consegui trocar a senha. Tente de novo.",
      );
    } finally {
      setBusy(false);
    }
  }

  const linkEntrar = (
    <Link
      href="/login"
      className="font-semibold text-brand underline-offset-4 transition-opacity hover:underline"
    >
      Entrar
    </Link>
  );

  if (pronto) {
    return (
      <div className="animate-fade-up">
        <h1 className="text-3xl font-semibold tracking-[-0.025em]">Senha trocada</h1>
        <p className="mt-3 text-sm text-muted">
          Por segurança, todos os dispositivos conectados à sua conta saíram. Entre de
          novo com a senha nova.
        </p>
        <p className="mt-8 text-center text-sm text-muted">{linkEntrar}</p>
      </div>
    );
  }

  if (token === null) {
    return (
      <div className="animate-fade-up">
        <h1 className="text-3xl font-semibold tracking-[-0.025em]">Link incompleto</h1>
        <p className="mt-3 text-sm text-muted">
          Abra o link exatamente como chegou no e-mail, ou peça um novo.
        </p>
        <p className="mt-8 text-center text-sm text-muted">
          <Link
            href="/esqueci-senha"
            className="font-semibold text-brand underline-offset-4 transition-opacity hover:underline"
          >
            Pedir outro link
          </Link>
        </p>
      </div>
    );
  }

  return (
    <div className="animate-fade-up">
      <h1 className="text-3xl font-semibold tracking-[-0.025em]">Criar senha nova</h1>
      <p className="mt-1.5 text-sm text-muted">
        Pelo menos {MINIMO} caracteres. Ao trocar, todos os dispositivos saem da conta.
      </p>

      {error ? (
        <div
          role="alert"
          className="mt-6 flex items-start gap-2 rounded-xl bg-danger/10 px-3.5 py-2.5 text-sm text-danger ring-1 ring-inset ring-danger/25"
        >
          <IconAlert className="mt-0.5 h-4 w-4 shrink-0" />
          <span>
            {error}{" "}
            <Link href="/esqueci-senha" className="font-semibold underline">
              Pedir outro link
            </Link>
          </span>
        </div>
      ) : null}

      <form onSubmit={submit} noValidate className="mt-6 space-y-4">
        <Field label="Senha nova" htmlFor="new-password">
          <CampoSenha
            id="new-password"
            name="new-password"
            autoComplete="new-password"
            autoFocus
            required
            minLength={MINIMO}
            value={senha}
            onChange={(e) => setSenha(e.target.value)}
          />
        </Field>

        <Button
          type="submit"
          variant="primary"
          size="lg"
          loading={busy}
          full
          disabled={!token || senha.length < MINIMO}
        >
          Trocar senha
        </Button>
      </form>

      <p className="mt-8 text-center text-sm text-muted">Lembrou? {linkEntrar}</p>
    </div>
  );
}
