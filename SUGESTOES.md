# Sugestões para o Age

Escritas depois de ler a especificação inteira (`ARQUITETURA.md`), o
`PROGRESSO.md` e o código, e de usar o sistema com uma semana de
exemplo. A ideia central do Age, como a entendo:

> Um assistente que **lê a agenda real**, transforma "preciso estudar X
> até dia 20" em sessões concretas nos horários livres, e **nunca
> escreve sem aprovação**. O público é quem estuda e tem a semana
> fragmentada entre aulas, trabalho e vida.

As sugestões abaixo reforçam essa ideia e respeitam os não-objetivos de
§1.2: sem mensagem por conta própria, sem colaboração e sem app nativo.
Quando uma sugestão esbarra num deles, ela está marcada como
**decisão sua**.

Esforço: **P** (até 1 dia), **M** (2 a 5 dias), **G** (1 a 2 semanas).

## Prioridade alta

| # | Sugestão | Por quê | Esforço |
|---|---|---|---|
| 2 | **Importar a grade da faculdade por foto ou PDF** | O primeiro uso de quem chega é cadastrar as aulas, e isso é chato. O chat já lê imagem e PDF: falta uma intenção dedicada que devolva eventos **fixos e recorrentes** como proposta. É o momento "uau" do onboarding. | M |
| 3 | **Importar e exportar `.ics`** (iCalendar) | Importar o calendário acadêmico ou o de outro app sem esperar os adaptadores do Google. Exportar um link somente leitura deixa a agenda do Age aparecer no celular, no app de calendário nativo. Resolve "não há app nativo" sem fazer um. | M |
| 4 | **Adaptadores Google Calendar e Google Tasks** | Já planejados, com a suíte de contrato escrita e esperando (`README`, "O que ainda não tem"). Quem usa o Google não vai largar o Google; o Age precisa ler de lá. | G |

## Prioridade média

| # | Sugestão | Por quê | Esforço |
|---|---|---|---|
| 9 | **Provas como entidade** | Hoje a prova é só a data-limite de um plano. Tratá-la como coisa própria (matéria, data, peso) dá uma contagem regressiva na agenda e deixa o Age priorizar entre duas provas na mesma semana. | M |

## Já feito

Os números são os da lista original.

- **5. Modo foco:** o Pomodoro registra o tempo real pela integração (§7.4).
- **6. Paleta de comandos**, **7. criação rápida em português sem LLM**,
  **8. carga no mês**, **10. planejar a semana** e **11. instalar no
  celular:** rodada 3.
- **1. Criptografia em repouso:** conversas e anexos.

## Fora, por decisão

- **1.** Cifrar títulos e descrições: o planejador consulta os dois no SQL.
- **12.** Segundo fator no login.

## Pedem decisão sua

| # | Sugestão | O conflito |
|---|---|---|
| 13 | **Lembrete opcional antes de um compromisso** (notificação do navegador, só se a pessoa ligar) | §1.2 diz "sem notificação push". Um lembrete pedido pela própria pessoa, só para eventos, é diferente de cobrança ("você pulou a academia"). Vale reabrir? |
| 14 | **Link público de horários livres** (só livre/ocupado, sem títulos) | §1.2 exclui colaboração. Isto não compartilha a agenda; serve para marcar reunião de grupo de TCC sem trocar dez mensagens. |

## Qualidade e operação

- **Backup automático do Postgres.** O `.\age.ps1 backup` existe e a
  restauração foi testada, mas depende de alguém lembrar de rodar.
- **Rastreamento de erros no front** (Sentry ou OpenTelemetry). O
  `trace_id` já atravessa os três serviços; falta o navegador.

## Velocidade das rotas

Medida antes da CSP com *nonce* da rodada 3; o custo dela está em
[SEGURANCA.md](SEGURANCA.md).

Build de produção, servidor local, mediana de 3 cargas a frio por rota,
navegador real (Chromium):

| Rota | Primeiro byte | Primeira pintura | JS da página | Chamadas de API |
|---|---:|---:|---:|---|
| `/login` | 10 ms | 112 ms | 127 KB | nenhuma |
| `/chat` | 88 ms | 228 ms | 155 KB | 3, até 65 ms |
| `/calendar` | 21 ms | 100 ms | 226 KB | 5, até 58 ms |
| `/tasks` | 19 ms | 112 ms | 148 KB | 3, até 36 ms |
| `/study` | 19 ms | 88 ms | 139 KB | 2, até 15 ms |
| `/routines` | 18 ms | 108 ms | 139 KB | 1, 11 ms |
| `/report` | 18 ms | 88 ms | 139 KB | 3, até 15 ms |
| `/settings` | 20 ms | 116 ms | 143 KB | 7, até 82 ms |
| `/settings/privacy` | 19 ms | 92 ms | 139 KB | 3, até 14 ms |

Todas abrem bem abaixo do limite de 1 s em que a espera começa a ser
notada. O `/chat` é o mais lento no primeiro byte porque busca dados no
servidor antes de responder; ainda assim, 88 ms. A agenda carrega mais
JavaScript (a biblioteca da grade com o arrastar). Se isso pesar no
celular, a barra lateral e os balões podem ser carregados sob demanda.

**Ponto de atenção:** essas medidas são do modo de produção
(`.\age.ps1 prod`). O modo de desenvolvimento (`up`) recompila cada tela
na primeira visita e leva segundos; não é a velocidade real do app.
