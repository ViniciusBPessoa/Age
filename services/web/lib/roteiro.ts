/**
 * Roteiros: a primeira mensagem de uma conversa nova, escrita no campo e
 * NÃO enviada. A pessoa completa, apaga o que não serve e manda quando quiser.
 */

export const ROTEIRO_DA_SEMANA = `Quero planejar meus próximos 7 dias, por partes:
1. Olhe minha agenda e minhas tarefas e diga o que está cheio, o que vence e o que ainda não tem horário.
2. Pergunte o que é prioridade e o que pode esperar.
3. Depois da minha resposta, proponha os horários que faltam, com folga entre eles.`;

export const ROTEIRO_DA_GRADE = `Cadastre as aulas da minha grade como compromissos fixos que se repetem toda semana.
A grade está na foto ou no PDF que anexei.
As aulas vão até: `;

export const ROTEIROS = { semana: ROTEIRO_DA_SEMANA, grade: ROTEIRO_DA_GRADE };
export type Roteiro = keyof typeof ROTEIROS;

/** O que veio no endereço, se for um roteiro que existe. */
export function lerRoteiro(valor: unknown): Roteiro | undefined {
  return typeof valor === "string" && Object.hasOwn(ROTEIROS, valor)
    ? (valor as Roteiro)
    : undefined;
}

/** O que já estava escrito no campo continua lá, acima do roteiro. */
export function comRoteiro(atual: string, roteiro: string): string {
  if (atual.includes(roteiro)) return atual;
  return atual.trim() ? `${atual.trimEnd()}\n\n${roteiro}` : roteiro;
}
