import { RequestFailed } from "@/lib/api-client";

/** A frase da API quando há uma; senão, a da tela. */
export function mensagem(err: unknown, padrao: string): string {
  return err instanceof RequestFailed ? err.message : padrao;
}
