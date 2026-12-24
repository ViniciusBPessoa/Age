# Age

Assistente de agenda conversacional. Você conversa em linguagem natural e
ele lê, propõe e escreve na sua agenda real — quebrando um assunto de
estudo em sessões, encaixando nos horários livres e reorganizando o que
for flexível quando necessário.

Nada é escrito sem você aprovar.

- **Como subir, encerrar e levar para outro computador:** [COMO-RODAR.md](COMO-RODAR.md)
- **Regras visuais:** [DESIGN.md](DESIGN.md)
- **Especificação completa:** [ARQUITETURA.md](ARQUITETURA.md)
- **Acompanhamento:** [PROGRESSO.md](PROGRESSO.md)
- **Auditoria de segurança:** [SEGURANCA.md](SEGURANCA.md)
- **Sugestões, priorizadas:** [SUGESTOES.md](SUGESTOES.md)

**Estado atual: os sete marcos estão concluídos** (M0 a M6).

O que funciona, ponta a ponta, contra containers reais:

- **Conta multi-usuário** com RLS imposto pelo Postgres, credencial de
  LLM cifrada e sessões revogáveis.
- **Chat com múltiplos modelos**, streaming token a token, troca de
  provedor no meio da conversa sem perder o histórico.
- **Agenda** com busca determinística de horário, proposta validada,
  aprovação granular e desfazer.
- **Estudo**: decompõe um assunto em sessões, respeita pré-requisitos,
  distribui com revisão espaçada e recalibra as estimativas pelo tempo
  real.
- **Tarefas**, ligadas à agenda: responde "o que vence e não tem tempo
  reservado", e "encaixa" cria o par bloco + tarefa.
- **Rotinas** com hora marcada, aderência sem streak, relatório que
  procura padrão no que foi pulado, e reação passiva a mudança externa.
- **Privacidade**: export completo, três níveis de exclusão e os
  limites ditos na cara — o que o provedor de LLM retém não volta.
- **Busca na web**, com um botão de pesquisa aprofundada: ele entra nos
  sites, filtra o resultado ruim por score de relevância e mostra as
  fontes que usou, clicáveis e guardadas junto da mensagem.
- **Anexos**: imagem e PDF arrastados para o chat, lidos pelo modelo.
- **Edição direta** (§8.0): criação rápida ao clicar na grade, arrastar
  para mover, puxar a borda para mudar a duração (com desfazer), cor por
  categoria, e tarefas arrastadas da barra lateral viram proposta de
  reserva. O que *você* faz é decisão tomada, não proposta a aprovar.
- **Uso e custo** por dia e por mensagem, com preço fora de pico e
  acerto de cache contabilizados.
- **Pomodoro**: um aplicativo de fora lê o dia e registra o tempo de foco
  com um token próprio, que não abre mais nada (§7.4).
- **Interface**: onboarding que não deixa ninguém num chat morto,
  revisão de plano item por item, proposto e confirmado distintos de
  relance em todas as telas, busca com Ctrl+K, temas claro e escuro e
  instalação no celular.

Validado: **293 verificações de smoke** (25 + 35 + 27 + 30 + 38 + 56 +
82) contra containers reais, **1279 testes** no backend (874 no core-api,
405 no ai-worker) e **558** no front. Lint limpo nos três serviços, `tsc --noEmit` e
`prettier --check` sem erros, `next build` passando.

Abra <http://localhost:3000> (desenvolvimento, `.\age.ps1 up`) ou
<https://age.localhost> (produção com HTTPS, `.\age.ps1 prod`). As APIs
ficam em <http://localhost:8000/docs>, só no modo de desenvolvimento.

### O que ainda não tem

**Os adaptadores do Google**, adiados de propósito, com a suíte de
contrato já escrita e esperando: `GoogleCalendar` e `GoogleTasks`.
Construir OAuth, webhook e sync antes de o produto provar que a porta
está certa seria investir na parte errada — e a degradação do provedor
pobre já é testada contra um adaptador que declara as mesmas limitações
do Google Tasks.

**Criptografia dos títulos e descrições em repouso** (eventos, tarefas,
rotinas). As conversas e os anexos já são cifrados; os títulos ficam em
claro porque o planejador e o detector de conflito os consultam no SQL
(ver [SEGURANCA.md](SEGURANCA.md)). Ver [SUGESTOES.md](SUGESTOES.md)
para o restante, priorizado.

---

## Rodar

Requisitos: Docker e Docker Compose. Mais nada — Python e Node vivem nos
containers.

**Windows (PowerShell)** — `make` não vem no Windows, então use o script:

```powershell
.\age.ps1 env           # gera .env com segredos aleatórios
.\age.ps1 up            # sobe os serviços e aplica as migrations
.\age.ps1 smoke         # valida a infraestrutura (M0)
.\age.ps1 smoke m1      # um marco: m1 chat, m2 agenda, m3 estudo,
                        # m4 tarefas, m5 rotinas, ui interface
.\age.ps1 smoke todos   # os sete, com uma subida só
```

**Linux / macOS:**

```bash
make env
make up
make smoke                 # infraestrutura
bash infra/em-smoke.sh todos   # os sete smokes, com uma subida só
bash infra/e2e-pomodoro.sh # da conversa ao Pomodoro, com HTTPS (`ligar` deixa no ar)
```

Os dois expõem os mesmos comandos; `.\age.ps1 help` ou `make help` lista
todos.

Depois: <http://localhost:3000> (o app; `/diagnostics` testa o encanamento
sem gastar token) e <http://localhost:8000/docs> (API).

> `make env` gera uma `MASTER_KEY` aleatória. **Perdê-la significa perder
> todas as credenciais salvas** — elas são cifradas com uma chave
> derivada dela. Guarde o `.env` fora do repositório.

## Comandos

Três projetos do Docker, cada um com o seu banco. Podem ficar no ar ao mesmo
tempo, e cada comando diz na tela em qual está agindo.

| Projeto | O que é | Dados |
|---|---|---|
| `age` | produção | os de uso, no volume `age_pgdata` |
| `age-dev` | desenvolvimento | próprios; começa vazio |
| `age-smoke` | testes | criado e apagado a cada bateria, mesmo se falhar |

| O que faz | PowerShell | make | Projeto |
|---|---|---|---|
| lista tudo | `.\age.ps1 help` | `make help` | — |
| produção com HTTPS | `.\age.ps1 prod` | — | `age` |
| confiar na CA local | `.\age.ps1 trust-cert` | — | `age` |
| backup cifrado | `.\age.ps1 backup` | — | `age` |
| restaurar backup | `.\age.ps1 restore <arquivo> [banco]` | — | `age` |
| trocar a MASTER_KEY | `.\age.ps1 rotate-key` | — | `age` |
| planos de estudo antigos | `.\age.ps1 convert-study` | — | `age` |
| subir o desenvolvimento | `.\age.ps1 up`, `rebuild` | `make up` | `age-dev` |
| parar, estado, logs | `.\age.ps1 down`, `ps`, `logs` | `make down`, `ps`, `logs` | `age-dev` ¹ |
| migrations | `.\age.ps1 migrate` | `make migrate` | `age-dev` ¹ |
| psql, redis-cli | `.\age.ps1 shell-db`, `shell-redis` | `make shell-db`, `shell-redis` | `age-dev` ¹ |
| criar migration | `.\age.ps1 migration "…"` | `make migration m="…"` | `age-dev` |
| lint, formatação | `.\age.ps1 lint`, `fmt` | `make lint`, `fmt` | `age-dev` |
| OpenAPI → tipos TS | `.\age.ps1 gen-types` | `make gen-types` | `age-dev` |
| APAGA o banco do desenvolvimento | `.\age.ps1 reset` | `make reset` | `age-dev`, nunca `age` |
| suíte do backend | `.\age.ps1 test` | `make test` | `age-smoke` |
| lint, tipos e testes dos três | `.\age.ps1 check` | `make check` | `age-smoke` |
| smokes | `.\age.ps1 smoke [m1…m5, ui, todos]` | `make smoke` | `age-smoke` |
| acessibilidade | `.\age.ps1 acessibilidade` | `make acessibilidade` | `age-smoke` |

¹ Na produção com `-Prod` no fim (`make … PROD=1`).

## Arquitetura em uma tela

Três serviços, separados por **perfil de execução** — não por entidade:

```
browser ──▶ web (Next.js)  ──▶ core-api (FastAPI)  ──fila──▶ ai-worker
            BFF, páginas        auth, planos,                LLM, sync
                                agenda, tarefas              (jobs longos)
                                      ▲                          │
                                      └────── Redis Stream ◀─────┘
                                              (eventos do turno)
```

- **`web`** — UI e um BFF que só repassa. Zero regra de negócio ([§2.4.1](ARQUITETURA.md)).
- **`core-api`** — requests de milissegundos. Única superfície pública.
- **`ai-worker`** — jobs de segundos a minutos. Não é exposto; recebe por fila.

Por que separados: uma chamada a LLM pode levar 40 s ou pendurar; um
`GET /api/plans` leva 15 ms. No mesmo processo, um turno travado consome
worker HTTP e degrada a UI inteira.

O navegador **nunca** fala com o `ai-worker`. O worker publica eventos num
Redis Stream e o `core-api` repassa como SSE — por isso reiniciar ou
escalar o worker não derruba conexão de usuário, e perder o Wi-Fi no meio
de um turno não perde o turno.

### Três portas substituíveis

| Porta | Default | Outros |
|---|---|---|
| `LLMProvider` | DeepSeek | OpenAI, Gemini, Anthropic, Ollama |
| `CalendarProvider` | **LocalCalendar** | Google, CalDAV, Outlook |
| `TaskProvider` | **LocalTasks** | Google Tasks, Todoist |

Os defaults são os nativos de propósito: dá para usar o produto sem
conectar conta externa nenhuma, e uma porta com só uma implementação
apodrece sem ninguém notar.

### Segurança, em poucas linhas

Row-Level Security no Postgres, com as roles de runtime marcadas
`NOBYPASSRLS` e separadas de quem é dono das tabelas — sem isso a
política seria decorativa ([§4.2.1](ARQUITETURA.md)). Credenciais de API,
conversas e anexos cifrados com AES-256-GCM. Em produção: HTTPS pelo
Caddy, só as portas 80/443 abertas, cookies `Secure`/`HttpOnly`, checagem
de `Origin` contra CSRF, reset de senha por link de uso único e backup
cifrado. O histórico das três auditorias está em
[SEGURANCA.md](SEGURANCA.md).

## Estrutura

```
services/
  web/            Next.js 15: UI e BFF
  core-api/       FastAPI: auth, planos, agenda, tarefas
  ai-worker/      FastAPI + ARQ: LLM e jobs longos
packages/
  age-contracts/  payloads de fila, eventos e token de serviço
  age-cofre/      a cifra em repouso
docs/             o contrato da integração com o Pomodoro
infra/            composes, Dockerfiles, Caddy, init-db e smokes
age.ps1           comandos no Windows (no Linux e no Mac, Makefile)
```

As camadas dentro de cada serviço estão em [ARQUITETURA.md](ARQUITETURA.md) §2.5.
