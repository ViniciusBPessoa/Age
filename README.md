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

Validado: **290 verificações de smoke** (22 + 35 + 27 + 30 + 38 + 56 +
82) contra containers reais, **1277 testes** no backend (872 no core-api,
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
.\age.ps1 env     # gera .env com segredos aleatórios
.\age.ps1 up      # sobe os serviços e aplica as migrations
.\age.ps1 smoke   # valida a infraestrutura (M0)

# valida o produto, marco por marco
bash infra/smoke-m1.sh   # chat multi-modelo
bash infra/smoke-m2.sh   # agenda
bash infra/smoke-m3.sh   # estudo
bash infra/smoke-m4.sh   # tarefas
bash infra/smoke-m5.sh   # rotinas e relatório
bash infra/smoke-ui.sh   # interface (fala com o web, não com a API)
```

**Linux / macOS:**

```bash
make env
make up
make smoke                 # infraestrutura
bash infra/smoke-m1.sh     # chat
bash infra/smoke-m2.sh     # agenda
bash infra/smoke-m3.sh     # estudo
bash infra/smoke-m4.sh     # tarefas
bash infra/smoke-m5.sh     # rotinas
bash infra/smoke-ui.sh     # interface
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

| O que faz | PowerShell | make |
|---|---|---|
| lista tudo | `.\age.ps1 help` | `make help` |
| produção com HTTPS | `.\age.ps1 prod` | — |
| confiar na CA local | `.\age.ps1 trust-cert` | — |
| backup cifrado | `.\age.ps1 backup` | — |
| restaurar backup | `.\age.ps1 restore <arquivo> [banco]` | — |
| planos de estudo antigos | `.\age.ps1 convert-study` | — |
| segue os logs | `.\age.ps1 logs` | `make logs` |
| suíte completa | `.\age.ps1 test` | `make test` |
| lint + typecheck | `.\age.ps1 lint` | `make lint` |
| migrations | `.\age.ps1 migrate` | `make migrate` |
| OpenAPI → tipos TS | `.\age.ps1 gen-types` | `make gen-types` |
| psql | `.\age.ps1 shell-db` | `make shell-db` |
| APAGA os volumes | `.\age.ps1 reset` | `make reset` |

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
infra/            composes, Dockerfiles, Caddy, init-db e smokes
age.ps1           comandos no Windows (no Linux e no Mac, Makefile)
```

As camadas dentro de cada serviço estão em [ARQUITETURA.md](ARQUITETURA.md) §2.5.
