/**
 * Primitivas de UI.
 *
 * Existem para que a decisão de acessibilidade seja tomada uma vez.
 * §8.2 pede foco visível, ARIA nos cartões e navegação por teclado — se
 * cada tela montar o seu próprio botão, essa regra vira sorte. Aqui
 * `<Button>` já é `<button>` de verdade (foco e Enter de graça),
 * `<Field>` já liga `<label htmlFor>` ao id, e `<Dialog>` já prende o
 * Escape.
 *
 * Deliberadamente sem biblioteca de componentes: o que esta UI precisa
 * é pequeno e específico, e trazer Radix ou shadcn custaria mais em
 * dependência do que estas linhas.
 *
 * Os controles têm 40px ou mais de altura, que é o alvo confortável no
 * toque. O sistema visual está em /DESIGN.md.
 */

export * from "./avisos";
export * from "./botao";
export * from "./campos";
export * from "./conteudo";
export { cx } from "./cx";
export * from "./dialogos";
export * from "./icons";
export * from "./marca";
