# Design do Age

## A ideia

A agenda é uma **parede**. O tempo livre são as **janelas** dela. O que o Age propõe é uma **janela acesa**; aprovar apaga a luz e o bloco vira parte da parede.

O produto tem um momento que é só dele: a passagem do **proposto** para o **confirmado**. A ousadia fica toda aí. O resto é quieto, para quem chega afogado.

## Proposto e confirmado

Os quatro estados têm a mesma aparência na conversa, na grade e nas tarefas. Cada um tem forma própria, então nenhum depende só de cor.

| Estado | Classe | Forma | Cor |
|---|---|---|---|
| Fixo | `age-fixo` | bloco cheio, de ponta a ponta, com cadeado | `fixed` |
| Semi-flexível | `age-semi` | a própria parede, de ponta a ponta | `semi` |
| Flexível | `age-flex` | painel solto, com contorno | `flexible` + `flexible-line` |
| Proposto | `age-luz age-hatch` | janela acesa, hachura e contorno tracejado | `proposed` + `proposed-line` |

- Fora da grade, use `<Estado tipo="…" />`: é a mesma forma em miniatura.
- A proposta mostra **onde** cada sessão cai, com os vizinhos: parede em telas largas, lista de dias em telas estreitas.
- Aprovar anima o bloco do amarelo até o estado confirmado (`age-confirma`, 0,6 s). É a única animação que chama atenção.
- A carga do dia são horas escritas (mês) ou uma barra sob o número (mini-mês). Passar do limite dobra o traço, além da cor `warn`.
- Enquanto a agenda carrega, a parede fica fechada. Nunca mostre como livre um horário que ainda não foi lido.
- A cor de categoria (as 11 do banco) é uma faixa na borda do bloco. Nunca preenche: o fundo é do estado.

## Cores

Os tokens ficam em `services/web/app/globals.css`, em canais RGB, e viram classes no `tailwind.config.ts`.

| Token | Claro | Escuro | Função |
|---|---|---|---|
| `canvas` | `#eff0f1` | `#1d1e1f` | fundo da página |
| `surface` | `#fdfeff` | `#141416` | janela: tempo livre, painel, campo |
| `surface-2`, `surface-3` | `#e5e6e7` `#d9dadb` | `#2c2d2e` `#3a3b3d` | realce ao passar o mouse; item selecionado |
| `wall` | `#d2d3d4` | `#343536` | parede: tempo ocupado, trilhos |
| `ink`, `ink-2` | `#262627` `#424243` | `#ebecee` `#d4d6d8` | texto |
| `muted`, `faint` | `#525254` `#59595b` | `#b7b9ba` `#adafb0` | texto de apoio; os dois passam de 4,5:1 |
| `line`, `line-strong` | `#cdcecf` `#7b7b7c` | `#414243` `#828385` | divisória; contorno de controle (3:1) |
| `brand` | `#1f2023` | `#eceded` | ação: botão principal, marcado |
| `proposed` | `#ffd23f` | `#ffd550` | **só** proposta e o botão que a aprova |
| `warn`, `danger`, `ok` | `#83420c` `#9c2b2e` `#1a5f3e` | `#f2ad78` `#ff9d95` `#86d3a8` | atenção, erro, sucesso, em texto e ícone |

- Grafite: a base é cinza neutro e o botão principal é quase preto (quase branco no escuro). Só têm cor a proposta, a faixa de categoria e os avisos.
- `brand` não é `flexible`, e `warn` não é `semi`: ação e aviso não se confundem com evento.
- Sobre `fixed`, só `ink` e `ink-2`. Sobre `proposed`, só `proposed-ink`.
- `proposed` não serve para texto: não tem contraste no claro.

## Tipografia

- **Literata** (`font-voz`): títulos e o que o Age diz na conversa.
- **Hanken Grotesk** (`font-sans`): todo o resto. Horas com `tnum`.
- Escala: 12, 13, 14, 15, 16, 18, 20, 24, 28 e 34 px. Nada abaixo de 12.
- Pesos: 500 em Literata; 400, 500 e 600 em Hanken. Linhas de texto com até 70 caracteres.

## Espaço, raio e sombra

- Passo de 4 px. Entre seções, 32 a 40; dentro delas, 8 a 16.
- Conteúdo alinhado à esquerda, junto da navegação (`.pagina`). Não centralize telas.
- Raios: 8 na janela, 10 no controle, 12 no painel, 16 na parede e no diálogo.
- As superfícies se separam por luminância. Sombra só no que flutua (`shadow-float` em diálogo e menu, `shadow-raised` no que é arrastado), com valores próprios em cada tema.

## Movimento

De 150 a 220 ms, em resposta a uma ação. Nada se move sozinho, fora o cursor do streaming e a espera de carregamento. `prefers-reduced-motion` desliga tudo.

## Componentes

Todos em `components/ui`. Não crie uma segunda versão.

- `Button`: `primary`, `aprovar` (só para aprovar proposta), `secondary`, `ghost`, `quiet`, `danger`.
- `Alerta`: erro, aviso, sucesso e informação. `Segmented`: poucas opções à vista. `Numero`: valor com rótulo na linha do texto. `Checkbox`: com `luz` para o que está proposto. `Badge`: texto, não pílula.
- `Dialog` e `Gaveta`: `<dialog>` nativo. `Marca` e `NomeDoAge`: a única marca do produto.
- `components/busca`: a paleta de busca (Ctrl+K, ou a lupa no celular). Tela nova entra como ação em `acoes.ts`.
- `components/parede`: a parede com janelas, na proposta e na conversa vazia.

Alvo de toque de 40 px ou mais. Nenhuma ação existe só no hover.

## Não faça

- Avatar, rosto, mascote, ✦, gradiente, vidro desfocado, brilho de fundo.
- Título de seção em caixa alta, fileira de cards de KPI, pílula colorida para status, card que sobe no hover.
- Amarelo em qualquer coisa que não esteja esperando aprovação.
- `text-[var(--x)]`, `/8` ou `/12` de opacidade: geram CSS inválido ou nenhum.
- Fonte manuscrita ou textura de papel.
- Mudar a frase "nada entra na sua agenda sem você aprovar".
