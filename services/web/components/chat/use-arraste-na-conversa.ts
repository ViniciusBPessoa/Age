/**
 * Soltar arquivo em qualquer ponto da conversa: o que entra e o que se recusa.
 */

"use client";

import { useEffect, useState } from "react";

import { useArrastarImagem } from "./arrastar-imagem";

export function useArrasteNaConversa(
  modeloVeImagem: boolean,
  adicionar: (arquivos: File[]) => Promise<unknown>,
) {
  const [avisoDeArraste, setAvisoDeArraste] = useState<string | null>(null);

  const arraste = useArrastarImagem({
    // Sempre ligado: PDF vira texto extraído e funciona em qualquer
    // modelo. É o `onSoltar` que recusa a IMAGEM quando o modelo não
    // a vê — recusar o arraste inteiro tiraria o PDF junto.
    ativo: true,
    onSoltar: (arquivos, ignorados) => {
      // Imagem exige modelo com visão; PDF, não.
      const aceitos = modeloVeImagem
        ? arquivos
        : arquivos.filter((f) => f.type === "application/pdf");
      const imagensRecusadas = arquivos.length - aceitos.length;

      if (aceitos.length > 0) void adicionar(aceitos);

      if (imagensRecusadas > 0) {
        setAvisoDeArraste(
          "Este modelo não lê imagens. Escolha outro para mandar foto — PDF funciona em qualquer um.",
        );
        return;
      }
      /*
       * Soltar um PDF e nao acontecer NADA parece defeito. O aviso diz
       * o que foi ignorado e por que -- e e temporario porque uma
       * mensagem de erro permanente vira mobilia.
       */
      if (ignorados > 0) {
        setAvisoDeArraste(
          aceitos.length > 0
            ? `${ignorados} ${ignorados === 1 ? "arquivo foi ignorado" : "arquivos foram ignorados"}: aceito imagem e PDF.`
            : "Por enquanto só dá para anexar imagem (JPEG, PNG, GIF, WebP) e PDF.",
        );
      }
    },
  });

  // O aviso some sozinho. `avisoDeArraste` na dependencia e nao um
  // timer no handler: soltar duas vezes seguidas reinicia a contagem
  // em vez de o primeiro timer apagar o segundo aviso.
  useEffect(() => {
    if (!avisoDeArraste) return;
    const t = setTimeout(() => setAvisoDeArraste(null), 6000);
    return () => clearTimeout(t);
  }, [avisoDeArraste]);

  return { arraste, avisoDeArraste };
}
