/** Decisões da tela de conversa que dá para testar sem renderizá-la. */

import type { Message, Plan } from "@/lib/types";

/**
 * Quando a URL pode ser trocada para a conversa recém-criada (§8.1).
 *
 * Extraída do componente para poder ser testada sozinha: o defeito que
 * ela corrige é de SEQUÊNCIA, e sequência não se vê renderizando uma
 * vez. A regra tem de valer nos três momentos do primeiro turno, e o
 * caso perigoso é o do meio.
 *
 * `streaming` true significa turno em curso: navegar aí remonta a tela
 * (`/chat` e `/chat/[id]` são páginas diferentes), o estado do turno
 * zera e o EventSource é fechado pela limpeza do efeito.
 */
/**
 * O endereço das ações de um plano (§5.8).
 *
 * Existe como função nomeada por um motivo específico: o bug que ela
 * corrige foi usar o id ERRADO numa URL, e uma URL montada inline não
 * tem como ser testada sem subir a tela inteira e espionar a rede.
 *
 * O id do plano e o id do turno que o propôs são dois UUIDs
 * diferentes. Os dois estão no mesmo componente, a poucas linhas um do
 * outro, e um deles se chamava `planId` sem ser o id do plano. Oito
 * cliques do usuário viraram oito respostas 404.
 */
export function rotaDoPlano(plano: Plan, acao: "apply" | "reject") {
  return `/plans/${plano.id}/${acao}`;
}

/**
 * Insiste ate a proposta aparecer, com teto.
 *
 * A promocao de `ai.plan_drafts` para `core.plans` roda DENTRO do
 * `GET /plans`, e ja foi medida em 98 segundos na conta de verdade. O
 * que havia aqui era `retry: 2, retryDelay: 400`: cerca de 800 ms, e
 * foi por isso que o usuario descobriu a proposta dando F5.
 *
 * Teto, e nao laco infinito: se depois disto nao apareceu, algo
 * quebrou no worker, e girar para sempre esconderia o defeito. Nada se
 * perde, porque a consulta nao depende mais deste caminho e o cartao
 * aparece na proxima montagem da tela.
 *
 * `esperar` entra por parametro para o teste rodar instantaneo e sem
 * relogio falso.
 */
export async function insistirAteAparecer(
  buscar: () => Promise<Plan | null>,
  esperar: (ms: number) => Promise<void> = (ms) =>
    new Promise((ok) => setTimeout(ok, ms)),
  tentativas = 8,
  intervalo = 2000,
): Promise<Plan | null> {
  for (let i = 0; i < tentativas; i += 1) {
    const achado = await buscar();
    if (achado !== null) return achado;
    if (i < tentativas - 1) await esperar(intervalo);
  }
  return null;
}

/**
 * A lista de mensagens com o eco local no fim, quando houver.
 *
 * O eco e a mensagem que a pessoa acabou de enviar e que o servidor
 * ainda nao devolveu. Sem ele, apertar Enter fazia o texto digitado
 * sumir ate o turno terminar.
 *
 * Some sozinho: quando a lista do servidor ja contem uma mensagem do
 * usuario com o mesmo texto, o eco nao e adicionado, e nao ha o
 * piscar de ver a frase duas vezes.
 */
export function comEcoLocal(doServidor: Message[], eco: string | null): Message[] {
  if (eco === null) return doServidor;
  const jaChegou = doServidor.some((m) => m.role === "user" && m.content === eco);
  if (jaChegou) return doServidor;
  return [
    ...doServidor,
    {
      id: "eco-local",
      role: "user",
      content: eco,
      created_at: new Date().toISOString(),
    } as Message,
  ];
}

/**
 * A tela deve mostrar o estado vazio (os quatro exemplos)?
 *
 * Existe como funcao nomeada e exportada porque e um booleano de
 * quatro termos que decide se a SUPERFICIE DE APROVACAO e alcancavel:
 * o estado vazio renderiza NO LUGAR do `MessageList`, e o cartao de
 * proposta e filho do `MessageList`.
 *
 * O termo `temProposta` e o conserto. Numa montagem em que as
 * mensagens ainda nao chegaram (`messages.data` indefinido, logo
 * comprimento 0), a tela caia no estado vazio e o cartao ficava
 * inalcancavel mesmo com a proposta ja carregada. Era um segundo
 * caminho, independente da consulta, para o cartao nunca aparecer.
 */
export function mostraEstadoVazio(
  idAtivo: string | null,
  quantasMensagens: number,
  streaming: boolean,
  temTextoParcial: boolean,
  temProposta: boolean,
): boolean {
  if (temProposta) return false;
  if (streaming || temTextoParcial) return false;
  return idAtivo === null || quantasMensagens === 0;
}

/**
 * Qual plano proposto pertence a esta conversa.
 *
 * Mora fora do componente para poder ser testada: o cartão de
 * aprovação não apareceu numa conversa real mesmo com o plano correto
 * no banco, e a decisão de exibir ou não passava por aqui, inline,
 * onde nenhum teste alcançava.
 *
 * O filtro por conversa existe porque uma proposta pendente de OUTRA
 * conversa não é o que acabou de ser proposto aqui — mostrá-la
 * convidaria a aprovar, no meio de um assunto, algo pedido em outro.
 */
export function planoDaConversa(
  propostos: Plan[],
  idAtivo: string | null,
): Plan | null {
  if (idAtivo === null) return null;
  // A lista chega ordenada por `created_at DESC`, então o primeiro que
  // casar é o mais recente.
  return propostos.find((p) => p.conversation_id === idAtivo) ?? null;
}

export function podeNavegarParaNova(
  streaming: boolean,
  novaConversa: string | null,
  conversationId: string | null,
): boolean {
  if (streaming) return false;
  if (!novaConversa) return false;
  // Já estamos na página certa: navegar de novo seria um no-op que
  // ainda assim remonta a árvore.
  return conversationId === null;
}
