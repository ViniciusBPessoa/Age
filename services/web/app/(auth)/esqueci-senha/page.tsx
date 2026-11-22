"use client";

/**
 * Pedir o link de reset de senha.
 *
 * A tela de "enviado" é a mesma exista a conta ou não, e diz isso com
 * todas as letras ("se existir uma conta..."). Mostrar "e-mail não
 * encontrado" ajudaria quem digitou errado e ajudaria igualmente quem
 * quer descobrir quem usa o Age.
 */

import Link from "next/link";
import { useState } from "react";

import { Button, Field, IconAlert, Input } from "@/components/ui";
import { RequestFailed, auth } from "@/lib/api-client";

export default function EsqueciSenhaPage() {
  const [email, setEmail] = useState("");
  const [enviado, setEnviado] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      await auth.forgotPassword(email.trim());
      setEnviado(true);
    } catch (err) {
      setError(
        err instanceof RequestFailed ? err.message : "Não consegui enviar. Tente de novo.",
      );
    } finally {
      setBusy(false);
    }
  }

  if (enviado) {
    return (
      <div className="animate-fade-up">
        <h1 className="text-3xl font-semibold tracking-[-0.025em]">Confira seu e-mail</h1>
        <p className="mt-3 text-sm text-muted">
          Se existir uma conta com <strong className="text-ink">{email.trim()}</strong>,
          mandamos um link para criar uma senha nova. Ele vale por 30 minutos e funciona
          uma vez só.
        </p>
        <p className="mt-3 text-sm text-muted">
          Não chegou em alguns minutos? Olhe a pasta de spam.
        </p>
        <p className="mt-8 text-center text-sm text-muted">
          <Link
            href="/login"
            className="font-semibold text-brand underline-offset-4 transition-opacity hover:underline"
          >
            Voltar para entrar
          </Link>
        </p>
      </div>
    );
  }

  return (
    <div className="animate-fade-up">
      <h1 className="text-3xl font-semibold tracking-[-0.025em]">Esqueci a senha</h1>
      <p className="mt-1.5 text-sm text-muted">
        Digite o e-mail da sua conta e mandamos um link para criar outra.
      </p>

      {error ? (
        <p
          role="alert"
          className="mt-6 flex items-start gap-2 rounded-xl bg-danger/10 px-3.5 py-2.5 text-sm text-danger ring-1 ring-inset ring-danger/25"
        >
          <IconAlert className="mt-0.5 h-4 w-4 shrink-0" />
          {error}
        </p>
      ) : null}

      <form onSubmit={submit} noValidate className="mt-6 space-y-4">
        <Field label="E-mail" htmlFor="email">
          <Input
            id="email"
            type="email"
            name="email"
            autoComplete="email"
            inputMode="email"
            autoFocus
            required
            placeholder="voce@exemplo.com"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
          />
        </Field>

        <Button
          type="submit"
          variant="primary"
          size="lg"
          loading={busy}
          full
          disabled={!email.trim()}
        >
          Enviar link
        </Button>
      </form>

      <p className="mt-8 text-center text-sm text-muted">
        Lembrou?{" "}
        <Link
          href="/login"
          className="font-semibold text-brand underline-offset-4 transition-opacity hover:underline"
        >
          Entrar
        </Link>
      </p>
    </div>
  );
}
