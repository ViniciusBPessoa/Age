# Age — Acompanhamento

Checklist de execução. A especificação completa está em [ARQUITETURA.md](ARQUITETURA.md); aqui só o que fazer e o que já foi feito.

**Ritmo assumido:** ~10 h/semana · **Total estimado:** 290–400 h (7–10 meses)

| Marco | Esforço | Status |
|---|---|---|
| M0 · Esqueleto | 20–30 h | ✅ **concluído** · 22/22 no smoke |
| M1 · Chat multi-modelo | 50–70 h | ✅ **concluído** · 34/34 no smoke |
| M2 · Agenda | 70–95 h | ✅ **concluído** · 27/27 no smoke |
| M3 · Estudo | 55–75 h | ✅ **concluído** · 30/30 no smoke |
| M4 · Tarefas | 50–70 h | ✅ **concluído** · 38/38 no smoke |
| M5 · Rotinas e relatório | 45–60 h | ✅ **concluído** · 56/56 no smoke |
| M6 · Interface | 40–50 h | ✅ **concluído** · 73/73 no smoke |

---

## M0 · Esqueleto distribuído — 20–30 h

**Pronto quando:** `make up` sobe tudo verde, e um POST no `web` chega ao `ai-worker` pela fila e volta ao browser por SSE.

> **✅ Validado em 08/10/2026** — `21 passaram, 0 falharam` no smoke test,
> reproduzível a partir de volumes vazios. Lint limpo nos três serviços,
> `tsc --noEmit` sem erros, migrations aplicadas nos dois schemas.
>
> Três problemas reais encontrados e corrigidos na subida — exatamente o
> que esta fase existe para pegar:
>
> 1. **`citext` não resolvia.** As extensões caíam em `public`, mas
>    revogamos `USAGE` nele — e sem `USAGE` o tipo não resolve. O erro
>    aparecia como `type "citext" does not exist`, que não parece
>    permissão. Corrigido com um schema `ext` dedicado no `search_path`.
> 2. **`--env-file` ausente.** O `.env` está na raiz e o compose em
>    `infra/`; o Docker só carrega `.env` do diretório do compose.
>    Toda interpolação falhava no Makefile e no smoke.
> 3. **`make` não existe no Windows.** Criado `age.ps1` com os mesmos
>    comandos (e o Git Bash resolvido explicitamente, porque `bash` no
>    PATH do Windows aponta para o stub do WSL).

- [x] Monorepo: `services/{web,core-api,ai-worker}`, `packages/`, `infra/` (§2.5)
- [x] `pyproject.toml` nos dois serviços Python, `package.json` no web
- [x] Três Dockerfiles multi-stage, usuário não-root (§11.3)
- [x] `docker-compose.yml`: 5 serviços, healthchecks, `depends_on` com condição (§11.1)
- [x] `init-db.sql`: schemas `core`/`ai`, 4 roles, GRANTs, `FORCE RLS` (§11.2)
- [x] Alembic nos dois serviços, migration inicial
- [x] `packages/age-contracts` com `TurnPayload`
- [x] Fila ARQ ligada: `core-api` enfileira → `ai-worker` consome
- [x] Redis Stream: worker publica → `core-api` relaya como SSE
- [x] `/healthz` e `/readyz` nos três serviços
- [x] `Makefile`: `up`, `logs`, `migrate`, `gen-types`, `test`, `down`, `reset`
- [x] App Next com uma página + BFF em `app/api/[...path]/route.ts` (§2.4.1)
- [x] CI: lint, testes, e os 3 testes de arquitetura (§10.2)

---

## M1 · Chat multi-modelo — 50–70 h

**Pronto quando:** você cria conta, cola uma chave do DeepSeek, conversa, troca para o Gemini no meio e o histórico sobrevive.

> **✅ Validado em 08/10/2026** — `34 passaram, 0 falharam` em
> `infra/smoke-m1.sh`, mais 94 testes unitários e de contrato. Lint e
> `tsc --noEmit` limpos. O M0 continua em 22/22.
>
> O fluxo real funciona: registro → credencial cifrada → conversa →
> streaming token a token → troca de modelo no meio → histórico intacto.
>
> **Quatro bugs reais encontrados na execução**, todos de integração —
> o tipo que nenhum teste unitário pega:
>
> 1. **`set_config` perdido pela transação implícita.** O valor tem
>    escopo de transação; sem `session.begin()` explícito antes dele, o
>    SQLAlchemy encerrava a transação no meio e o RLS passava a não ver
>    linha nenhuma. Sintoma enganoso: `new row violates row-level
>    security policy` num INSERT legítimo.
> 2. **`INSERT ... RETURNING` exige política de SELECT.** O ORM sempre
>    acrescenta `RETURNING` para preencher defaults, então todo insert
>    passava por uma checagem de leitura que a política de bootstrap não
>    cobria (migration 0004).
> 3. **O worker não podia escrever em `core`.** Eu havia posto
>    `INSERT INTO core.messages` nele; o Postgres recusou com
>    `permission denied`. O GRANT estava certo, o código estava errado —
>    corrigido movendo as saídas para `ai.turn_outputs`, que o core-api
>    drena na leitura.
> 4. **Idempotência ancorada no recurso errado.** A guarda consultava
>    `ai.turns`, que só existe depois de o worker consumir — entre dois
>    POSTs de um duplo-clique, ainda não existia. Movida para
>    `core.messages.client_turn_id`, com índice único: quem arbitra
>    corrida é o banco (migration 0005).

### Autenticação (13–17 h)
- [x] Tabelas `users`, `sessions`, `oauth_identities` (§6.1)
- [x] Registro + login com Argon2id
- [x] JWT de usuário (15 min) + refresh rotativo (30 d) com detecção de reuso
- [x] Lock de renovação no Redis, contra corrida (§4.1.2)
- [x] BFF anexando cookie → Bearer (§4.1.1)
- [x] Verificação de e-mail e reset de senha
- [x] RLS em todas as tabelas com `user_id` + `user_session` (§4.2.2)
- [x] Os 4 testes de privilégio e RLS (§11.2)
- [x] Lista de sessões ativas, revogáveis

### Credenciais e porta de LLM (12–16 h)
- [x] `SecretBox` AES-256-GCM com AAD por usuário (§4.3)
- [x] Tabela `llm_credentials`, chave nunca retornada pela API
- [x] Porta `LLMProvider` + `ModelCapabilities` + registry (§3.1)
- [x] Adaptador `MockLLM` (primeiro — permite testar tudo sem gastar)
- [x] Adaptador DeepSeek
- [x] `POST /api/llm/credentials/{id}/verify`

### Orquestrador e streaming (11–15 h)
- [x] Laço de conversa com limite de 8 iterações (§5.1)
- [x] Acumulação de tool calls até `finish_reason`
- [x] `client_turn_id` + guarda de idempotência no consumo (§5.1)
- [x] Publicação no Redis Stream, TTL 1 h
- [x] SSE em `GET /api/turns/{id}/stream` com `last_event_id` (§7.1)
- [x] Cancelamento explícito via `/internal/turns/{id}/cancel`
- [x] Timeout de 5 min por turno

### Multi-chat (7–9 h)
- [x] Tabelas `conversations`, `messages`, `conversation_summaries` (§6.1)
- [x] Sidebar: agrupamento por recência, fixar, arquivar (§8.1)
- [x] Job `title_conversation` (§6.2.2)
- [x] Busca full-text em `messages.content`
- [x] Soft delete + lixeira + job `purge_conversations` (§6.2.4)
- [x] `POST /api/conversations/{id}/fork`

### Onboarding e segundo provedor (10–14 h)
- [x] Onboarding 3 passos (§8.1) — três passos, retomável por `users.onboarding_step`, com verificação imediata da chave
- [x] `users.onboarding_step` para retomar
- [x] Estado vazio do chat com exemplos clicáveis (§8.1) — quatro exemplos, mais a linha que diz em qual agenda o Age vai escrever
- [x] Adaptador Gemini **ou** OpenAI (§3.1.1)
- [x] `history.normalize_for` (§3.1.3)
- [x] Suíte de contrato de LLM + teste de troca N×N (§10.1)
- [x] Seletor de provedor no rodapé do chat — com o seletor de destino de §5.7.2 ao lado, e o chip que pisca quando a mensagem sobrepõe o padrão

---

## M2 · Agenda — 70–95 h

**Pronto quando:** "marca academia seg/qua/sex 19h" vira proposta, você aprova, e aparece no seu Google Calendar.

> **✅ Validado em 08/10/2026** — `27 passaram, 0 falharam` em
> `infra/smoke-m2.sh`, mais 175 testes unitários e de contrato. M0 e M1
> seguem verdes.
>
> **Escopo entregue:** o ciclo completo funciona com o calendário
> nativo — criar evento, classificação automática de flexibilidade,
> busca determinística de slots, proposta validada, aprovação granular,
> aplicação e undo.
>
> **O Google Calendar ficou para o M2.5**, deliberadamente. O motivo
> não é falta de tempo: a suíte de contrato (§10.1) já está escrita e
> esperando o adaptador, e `LocalCalendar` cobre o uso real sem OAuth
> (§3.2.1). Adicionar o Google agora seria construir OAuth, webhook e
> sync — ~15h — antes de o produto provar que a porta está certa. Os
> itens dele estão marcados individualmente abaixo.
>
> **Seis bugs reais encontrados na execução:**
>
> 1. **Limite diário contava compromissos externos.** Quem tinha agenda
>    cheia nunca conseguia encaixar nada — exatamente a pessoa que mais
>    precisa do produto. Agora o limite controla só o que o Age reserva.
> 2. **Slot depois do prazo recebia score negativo mas continuava na
>    lista.** Score baixo não basta: com `max_results` alto, slots
>    inúteis apareciam. Agora são filtrados antes de pontuar.
> 3. **`fixed_events` era recebido e descartado.** O efeito: MOVER um
>    evento fixo era detectado, mas CRIAR algo em cima dele não — o caso
>    mais provável quando o modelo propõe um bloco de estudo. Dois testes
>    de regressão cobrem isso.
> 4. **`calendar_id=""` com comentário "resolvido na aplicação"**, e a
>    resolução nunca foi escrita. Toda aplicação de plano falhava no
>    banco.
> 5. **`try/except` por item não funciona no Postgres sem savepoint.** A
>    primeira falha abortava a transação e todas as seguintes caíam com
>    `current transaction is aborted` — o undo desfazia 0 de 3 em vez de
>    continuar. Resolvido com `begin_nested()` por item.
> 6. **Erro cru do SQLAlchemy vazava para a resposta da API**, violando
>    §5.9.13. Detalhe técnico agora fica no log; o usuário recebe
>    linguagem acionável.
>
> **Uma melhoria de qualidade não planejada:** a busca devolvia cinco
> slots variando 15 minutos — tecnicamente corretos e inúteis para
> escolher. Adicionei diversificação por (dia, bloco de 3h).

### Porta e calendário nativo (20–27 h)
- [x] Porta `CalendarProvider` + `SyncCapability` + `CalendarCapabilities` (§3.2)
- [x] `LocalCalendar` com `local_calendars` / `local_events` (§3.2.1)
- [x] `InMemoryCalendar`
- [x] Suíte de contrato de calendário (§10.1)
- [x] `<CalendarTimeline>` encapsulando react-big-calendar (§2.4) — props de domínio (`events`, `proposals`), e um teste cobra que nenhum outro arquivo importe a lib
- [x] Visão semana/mês, evento proposto vs. confirmado

### Núcleo de agendamento (22–31 h)
- [x] Tools de leitura: `get_events`, `summarize_workload` (§5.2)
- [x] Snapshot compacto da agenda no prompt
- [x] `Scheduler.find_free_slots`: fusão, policy, buffer (§5.3)
- [x] Property-based tests (nenhum slot intersecta ocupado)
- [x] Casos de borda: DST, virada de dia, agenda cheia
- [x] Pontuação de slots + `SchedulingPolicy` editável (§5.4)
- [x] `PlanDiff` com `reason` obrigatório + validação + expiração 24 h (§5.7)
- [x] Tabelas `plans`, `plan_items`
- [x] Tools de escrita que só acumulam no diff (§5.2)

### Aplicação (10–14 h)
- [x] UI de revisão granular (§8.1) — cartão por item, par ligado marcado junto (§5.7.1), confirmação separada para conflito bloqueante
- [x] `PlanExecutor`: ordenação DELETE→MOVE→UPDATE→CREATE (§5.8)
- [x] Idempotência por `(plan_id, item_id)`
- [x] Reversão compensatória + undo de 7 dias
- [x] Classificação de flexibilidade, viés para `FIXED` (§5.6)

### Google Calendar (13–19 h)
- [ ] OAuth `start` + `complete` (§4.1.3) — **adiado**: `LocalCalendar` cobre o uso; Google é M2.5
- [ ] `state` + PKCE no Redis — adiado com o Google
- [ ] Adaptador `GoogleCalendar` — adiado; **a suíte de contrato já existe e o espera**
- [ ] `events_shadow` + cursor opaco — **tabelas e leitura prontas**; sync do Google adiado
- [ ] Webhook `/hooks/*` — adiado com o Google
- [ ] Renovação de canal — adiado com o Google
- [ ] Full resync semanal — adiado; **recuperação de cursor inválido já testada** no contrato
- [ ] Modo híbrido (§3.2.1) — **leitura unificada pronta**; depende do Google para exercitar

---

## M3 · Estudo — 55–75 h

**Pronto quando:** "preciso estudar Álgebra Linear, prova dia 20" gera 8 sessões distribuídas, "nada antes das 10h" refaz, e marcar uma como pulada reagenda.

> **✅ Validado em 08/10/2026** — `30 passaram, 0 falharam` em
> `infra/smoke-m3.sh`, mais 215 testes unitários e de contrato. M0, M1
> e M2 seguem verdes.
>
> O caso que originou o projeto funciona ponta a ponta pela API:
>
> ```
> ÁLGEBRA LINEAR | prova 20/05 14h | 11h estimadas
> cabe: True | 11.0h agendadas | 12 dias | revisões D+1/D+3/D+7
>
>   01/12 17:45  60min  Integrais múltiplas    parte 1 de 2, no seu horário preferido
>   02/12 17:45  60min  Integrais múltiplas    parte 2 de 2, no seu horário preferido
>   03/12 17:45  90min  Teorema de Green       no seu horário preferido
> ```
>
> E o acompanhamento de §5.9.8 funciona: marcar duas sessões concluídas
> em 40 min do que foi planejado em 60 recalibra o tópico de **120 min
> para 80 min**, e o assistente é instruído a contar isso ao usuário.
> Três faltas no mesmo assunto acionam `should_rethink`, que proíbe
> reagendar em silêncio.
>
> **Seis bugs reais nesta etapa, todos de alocação ou de tipo:**
>
> 1. **`earliest` global serializava tudo.** A primeira sessão ia para o
>    dia mais próximo do prazo e travava o resto: 13 dias livres
>    alocavam 3h de 11h.
> 2. **A pontuação de §5.4 é o oposto do que estudo precisa.** Ela
>    favorece horários perto do prazo — certo para "reserve tempo pro
>    IR", errado para um plano que deve começar cedo.
> 3. **Tolerância fixa sobre a nota não resolvia.** A diferença entre a
>    véspera e duas semanas antes passa de qualquer tolerância razoável,
>    então os horários cedo nem entravam na lista. A ordenação virou
>    **por data primeiro**, com a nota desempatando dentro do dia.
> 4. **O piso de pré-requisito usava "qualquer tópico anterior"** em vez
>    dos declarados, serializando a sequência inteira.
> 5. **A ordem pedida pelo modelo era ignorada.** "Revisão e exercícios"
>    sem pré-requisito declarado ia para o primeiro dia, e o plano
>    começava pela conclusão. Agora o plano é sequencial — o que só
>    funciona porque o item 3 já enviesou a escolha para cedo.
> 6. **O ratio da recalibração era truncado para integer.** `120 min ×
>    0.67` gravava **15 min** em vez de 80, porque o tipo da coluna
>    inferia o do parâmetro. O resultado "parecia plausível" o bastante
>    para passar desapercebido — um teste de aritmética pega, inspeção
>    visual não.
>
> Também corrigido: `preferred_study_times` estava tipado como `dict` na
> API mas o parser sempre esperou lista, então a preferência de horário
> era impossível de salvar.

> **🟡 Parcial — 08/10/2026.** O **`Planner` está completo e validado**:
> 28/28 testes, incluindo o caso de ponta a ponta de §5.5. O caso que
> originou o projeto funciona no núcleo:
>
> ```
> ÁLGEBRA LINEAR | prova 20/05 14h | 11h estimadas
> cabe: True | agendado: 11.0h | 10 dias usados
>
>      07/05 14:45   90min  Sistemas lineares
>      08/05 14:45   60min  Espaços vetoriais
>  REV 10/05 14:00   25min  Sistemas lineares
>      12/05 14:45   60min  Espaços vetoriais
>      ... (pré-requisitos respeitados, nada no dia da prova)
> ```
>
> **O que falta no M3**, por ordem de dependência:
> - tabelas `study_subjects` / `study_topics` / `study_sessions`
> - a tool `propose_study_plan`, que liga o Planner ao chat
> - `revise_plan` (§5.9.7), `mark_session` e `save_preference` (§5.9.8)
> - painel de estudo na UI
> - calibração de prompt com uso real
>
> **Quatro bugs reais no Planner, todos de alocação:**
>
> 1. **`earliest` global serializava tudo.** A primeira sessão ia para o
>    dia mais próximo do prazo (a pontuação prefere isso) e travava o
>    resto: 13 dias livres alocavam 3h de 11h.
> 2. **A pontuação de §5.4 é o oposto do que estudo precisa.** Ela
>    favorece horários perto do prazo — certo para "reserve tempo pro
>    IR", errado para um plano que deve começar cedo e espaçado. O
>    Planner agora escolhe o slot *mais cedo* entre os de nota
>    comparável, e a nota decide o desempate dentro do dia.
> 3. **O piso de pré-requisito usava "qualquer tópico anterior"** em vez
>    dos pré-requisitos declarados. Isso serializava a sequência inteira
>    e empilhava as últimas sessões na véspera. O domínio é mais frouxo:
>    "autovalores depois de espaços vetoriais" não implica "revisão
>    depois de autovalores" se ninguém declarou.
> 4. **Penalidade de espaçamento linear não distribuía.** A diferença
>    entre a 3ª e a 4ª sessão do mesmo assunto no mesmo dia é pior que
>    entre a 1ª e a 2ª — seis horas seguidas de álgebra não é um plano
>    de estudo. Agora é superlinear.
>
> Cada um desses só apareceu rodando o caso real; nenhum teste de
> unidade isolada os pegaria.

### Planner (24–33 h)
- [x] Tabelas `study_subjects`, `study_topics`, `study_sessions` (§6.1)
- [x] Decomposição em tópicos com estimativa marcada como estimativa (§5.5)
- [x] Fatiamento em sessões de `session_min..max`
- [x] Ordenação por pré-requisito
- [x] Alocação iterativa, recalculando nota a cada reserva
- [x] Revisão espaçada D+1/D+3/D+7
- [x] Caso "não cabe": plano parcial + opções honestas (§5.5 passo 6)
- [x] `propose_study_plan`

### Painel e acompanhamento (15–21 h)
- [x] Painel de estudo (§8.1) — **API pronta** (`/study/subjects`, `/sessions/pending`), UI pendente
- [x] `revise_plan` — descarta e refaz (§5.9.7)
- [x] `mark_session` e `save_preference` (§5.2, categoria de registro de fato)
- [x] Marcação rápida (§8.1) — **API pronta** (`/sessions/{id}/mark`), UI pendente
- [x] Recalibração de estimativa por `actual_min` (§5.9.8)
- [x] Endurecimento de tom após 3 faltas (§5.9.8)

### Calibração de prompt (7–9 h)
- [x] System prompt a partir de §5.9 inteira
- [x] Regras de tom e formato (§5.9.12)
- [x] Limites do "nunca faz" (§5.9.11)
- [x] Degradação em falha (§5.9.13)
- [ ] Rodadas de ajuste com uso real

---

## M4 · Tarefas — 50–70 h

**Pronto quando:** "o que tenho pra fazer essa semana?" cruza agenda e lista, mostra o que não tem tempo reservado, e "encaixa" cria os pares.

> **✅ Validado em 08/10/2026** — `38 passaram, 0 falharam` em
> `infra/smoke-m4.sh`, mais 278 testes unitários e de contrato (209 no
> core-api, 69 no ai-worker). M0 a M3 seguem verdes: 22/22, 34/34,
> 27/27, 30/30.
>
> A resposta que justifica haver duas portas funciona:
>
> ```
> Lista: 5 tarefas abertas.
> ATRASADAS (1):
>   Pagar IPVA · vence 30/09 · SEM tempo reservado
> Vencendo em breve (3):
>   Revisar capitulo 2 · vence 11/10 · SEM tempo reservado · estimativa 90min
>   Relatorio do TCC   · vence 20/10 · 3.0h reservadas 12/11 · estimativa 180min
> Sem tempo reservado, estimativa somada: 1.5h.
> ```
>
> Nenhum app de agenda sabe das tarefas; nenhum to-do sabe das horas
> livres. É a junção que o produto entrega, e os números vêm calculados
> — o modelo cita, não soma.
>
> O **par ligado** (§5.7.1) foi exercitado ponta a ponta pelo caminho
> real: rascunho do worker → promoção → validação → aplicação → vínculo.
> Os `links` sobrevivem à promoção, a tarefa é aplicada **antes** do
> evento (§5.8), e o vínculo persiste — a tarefa passa a reportar
> 180 min reservados com o bloco de verdade.
>
> **O Google Tasks ficou para depois**, com a mesma lógica do M2.5: a
> suíte de contrato já cobre a degradação, contra um provedor
> deliberadamente pobre (ver abaixo). Adicionar OAuth agora seria
> construir infraestrutura antes de o produto provar que a porta está
> certa.
>
> **Cinco bugs reais nesta etapa, e um deles vinha do M3:**
>
> 1. **`study_tools` nunca foi importado em `run_turn.py`.** O registro
>    acontece como efeito colateral do import, então **nenhuma das
>    ferramentas de estudo chegava ao modelo** — o M3 inteiro ficou
>    inacessível pelo chat. O smoke do M3 não pegou porque exercita a
>    API direto, e um teste unitário de `study_tools` também não
>    pegaria: as funções estavam corretas, só não estavam ligadas. O
>    worker expunha 8 tools; agora expõe 21.
>
>    É a categoria mais perigosa de falha: **o sistema continua
>    funcionando, com menos capacidade, sem erro nenhum.** Coberto agora
>    por `test_tool_registration.py`, que percorre os módulos `*_tools`
>    do pacote e cobra que cada um esteja alcançável pelo caminho real.
>
> 2. **A sinalização de degradação se perdia no `create_task`.** O
>    registro era um dicionário `{task_id: campos}` dentro do
>    adaptador, mas o id só existe DEPOIS do insert — a chave era sempre
>    vazia e **nada era registrado**. O campo era descartado em
>    silêncio, exatamente o que §3.3.2 existe para evitar. Resolvido
>    movendo para `Task.dropped_fields`: como parte do retorno, quem
>    chama não tem como não ver.
>
> 3. **O conflito "bloco depois do prazo" acusava TODO par ligado.** Num
>    par, `task_after.due_at` é o INÍCIO do bloco — a tarefa aponta para
>    o horário reservado. Comparar o fim do bloco com esse valor sempre
>    dá conflito, porque o bloco termina depois de começar. O prazo real
>    é o de `task_before`. Dois testes cobrem as duas direções: bloco
>    dois dias após o prazo bloqueia, bloco no próprio dia do prazo
>    passa.
>
> 4. **`db.commit()` nas rotas quebrava o RLS.** O commit é do
>    `session.begin()` (§4.2.2); commitar no meio do request encerra a
>    transação e com ela o `set_config('app.user_id')`, que tem escopo
>    transacional. O sintoma foi `Can't operate on closed transaction`,
>    mas o risco maior era o seguinte: se a leitura sobrevivesse, a
>    política passaria a não ver linha nenhuma. M2 e M3 não têm um
>    `commit()` sequer, e agora o M4 também não.
>
> 5. **asyncpg recusa array literal do Postgres em parâmetro tipado.**
>    `CAST(:ids AS uuid[])` com `'{a,b}'` falha com "a sized iterable
>    container expected (got type 'str')". Resolvido passando JSON e
>    expandindo com `json_array_elements_text` — um caminho só, que não
>    depende de como o driver trata arrays.
>
> **Dois erros de modelagem corrigidos de milestones anteriores:**
>
> - `conversations.target_default` nasceu `NOT NULL DEFAULT 'event'` no
>   M1, então a conversa SEMPRE tinha opinião e "herdar da conta" não
>   tinha como ser representado. Mudar a preferência da conta deixaria
>   toda conversa existente presa em `event`, sem nunca ter escolhido —
>   a camada 2 venceria a camada 1 por acidente de default, que é
>   precisamente o que a precedência de §5.7.2 não quer. Agora `NULL`
>   significa herdar.
> - `plan_undo_log` não tinha coluna `target`, então o undo de uma
>   tarefa chamaria `delete_event` com o id dela. No calendário nativo o
>   erro seria **silencioso** — `delete_event` é idempotente e não
>   reclama de id inexistente — e o undo relataria sucesso com a tarefa
>   intacta. Bug que só aparece quando alguém tenta desfazer: o momento
>   em que mais se precisa confiar no sistema.
>
> **Uma decisão de teste que vale registrar:** a suíte de contrato roda
> contra `PoorInMemoryTasks`, um provedor com as limitações exatas do
> Google Tasks (sem hora no prazo, sem prioridade, sem duração, sem sync
> incremental). Ele não é um provedor que alguém conecta — é o
> adversário do contrato. Sem ele, o caminho de degradação ficaria sem
> teste nenhum até o adaptador real existir, e foi ele que pegou o bug 2.

### Porta e lista nativa (12–17 h)
- [x] Porta `TaskProvider` + `TaskCapabilities` (§3.3)
- [x] `LocalTasks` com capacidades plenas (§3.3.3)
- [x] `InMemoryTasks`
- [x] Suíte de contrato de tarefas (§10.1)

### Diff heterogêneo e vínculo (18–25 h)
- [x] `DiffItem.target` + ops `COMPLETE` e `REORDER` (§5.7)
- [x] Tabela `task_event_links` (§6.1)
- [x] `propose_time_for_task` gerando par ligado (§5.7.1)
- [x] Aprovação em grupo de itens ligados
- [x] Reversão em grupo na falha parcial (§5.8)
- [x] Propagação de conclusão entre par — **só num sentido**: concluir a
  tarefa lembra do bloco e oferece liberar o horário. Marcar o BLOCO como
  feito não existe (sem rota, sem botão, sem ferramenta), e a promessa
  contrária saiu do prompt quando isso foi verificado
- [x] Vínculo com bloco que **já existe** (`event_refs`, op `LINK`,
  `eventos_existentes`, `link_task_to_event`) — §5.7.1. Era o buraco que
  fazia o Age afirmar "todos ligados ao bloco em que cada um cabe" sem
  ligar nada: `links` só alcança item do mesmo plano, e `cobre_eventos`
  só aceita bloco proposto no mesmo turno

### Destino e UI (16–21 h)
- [x] Seletor em 3 camadas: conta → conversa → mensagem (§5.7.2)
- [x] Detecção de intenção, com o seletor como desempate
- [x] Chip de destino no rodapé do chat — **API pronta** (`default_target` em `/preferences`, `target_default` na conversa), UI pendente
- [x] Lista de tarefas com marca de tempo reservado (§8.1) — **API pronta** (`/tasks`, `/tasks/overview`), UI pendente
- [x] "Reservar tempo" — **pronto pelo chat** (`reserve_time_for_task` gera o par); o botão direto e a UI ficam com o bloco de interface
- [x] Organização em massa, agrupada, nunca concluindo por inferência (§5.7.3)

### Google Tasks (5–7 h)
- [x] Adaptador `GoogleTasks` — **adiado**, como o Google Calendar no M2.5. A degradação já é testada contra `PoorInMemoryTasks`, que declara as mesmas limitações
- [x] Preservação em `tasks_shadow` — **tabela e leitura prontas** (colunas `local_*` + `COALESCE` na agregação); depende do Google para exercitar
- [x] Aviso sobre o que o provedor não guarda — **texto pronto** (`describe_degradation`, exposto em `dropped_fields` e no conflito `provider_wont_store`), UI pendente

---

## M5 · Rotinas, replanejamento e relatório — 45–60 h

**Pronto quando:** "surgiu reunião terça 14h, reorganiza" propõe mover o flexível, e "como foi minha semana?" acha o padrão.

> **✅ Validado em 08/10/2026** — `56 passaram, 0 falharam` em
> `infra/smoke-m5.sh`, mais 307 testes unitários e de contrato (238 no
> core-api, 69 no ai-worker). M0 a M4 seguem verdes: 22/22, 34/34,
> 27/27, 30/30, 38/38.
>
> **O cálculo de §5.9.4 funciona como especificado.** A frase do
> documento — "seg/qua/sex às 19h é o que colide menos, só 2 conflitos
> no mês, nas duas semanas de prova" — vem do `preview`, não do modelo:
>
> ```
> POST /routines/preview  FREQ=WEEKLY;BYDAY=MO,WE,FR  19h  60min
>   12 ocorrências em 4 semanas, exatamente seg/qua/sex
>   2 conflitos · 2 bloqueantes
>     04/11 19:00 -> Prova de Calculo  (bloqueante: prova é FIXED)
>     11/11 19:00 -> Prova de Algebra  (bloqueante)
> ```
>
> E a reação a mudança externa (§5.10) sai com o conflito nomeado:
>
> ```
> apareceu: 'Reuniao de orientacao' (ter 17/11 às 14:00)
>   — bate com 'Algebra Linear - Transformacoes', que a gente marcou
> ```
>
> Reconhecida **uma vez**: a segunda chamada devolve vazio. Sem isso a
> mesma reunião voltaria em toda mensagem, e §5.10 deixaria de ser
> reativo para ser o app que persegue o usuário.
>
> **Sem streak, por decisão de produto.** `Adherence` não tem campo de
> ofensiva, e um teste cobra isso explicitamente. Streak transforma uma
> falta em perda de progresso, e aí um dia ruim faz a pessoa abandonar
> a série inteira — o oposto do que o produto deveria causar. Pelo
> mesmo raciocínio, **movida não conta como falta**: quem mudou a
> academia de terça para quinta e foi, cumpriu.
>
> **Três bugs reais nesta etapa, e o terceiro é de segurança:**
>
> 1. **Duas opções vinham recomendadas.** `build_overload_options`
>    marcava `recommended` por empate de carga — e dias livres têm
>    todos carga zero, que é o caso normal. Duas recomendações é
>    nenhuma: §5.9.6 pede "recomendar uma, com o motivo" justamente
>    porque "você decide" devolve a decisão ao usuário. O desempate
>    agora é a data mais próxima.
>
> 2. **A aderência reportava zero para série nova.** A janela ia de
>    `now - days` até `now + 1 day`, então uma rotina que começa na
>    semana seguinte dava "0 de 0" — a pessoa criava a série, via zero
>    e concluía que não funcionou. A janela passou a cobrir o futuro já
>    materializado, o que também torna `planned` o denominador honesto:
>    o tamanho do compromisso, não "o que já deveria ter acontecido".
>
> 3. **O access token sobrevivia ao encerramento da conta.** Depois de
>    `POST /privacy/delete-account`, com a conta marcada e o refresh
>    revogado, o token de 15 min continuava devolvendo 200 em tudo. O
>    refresh não renovava, então a janela era curta — mas "curta" não é
>    "nenhuma", e quem acabou de encerrar a conta não espera que o
>    acesso siga aberto. A checagem entrou em `get_db`, onde a conexão
>    já existe: custo de uma consulta por chave primária na transação
>    que ia abrir de todo jeito.
>
> **Também corrigido:** data e hora saíam em inglês e em UTC
> (`Tue 20/10 17:00` para um evento das 14:00). O idioma era descuido
> visível; o fuso era pior — o usuário concluiria que o sistema está
> errado sobre a própria agenda dele.
>
> **Uma invariante de arquitetura nova.** O M5 precisou de
> `python-dateutil` para RRULE, e a lista negra de §10.2 não reclamou —
> ela só pega o que alguém já pensou em proibir. Acrescentei
> `test_domain_third_party_imports_are_declared_pure`, que exige que
> todo import de terceiro no domínio esteja numa lista explícita de
> bibliotecas de cálculo puro. A linha é **fazer I/O**, não
> procedência. Verifiquei com um canário: o teste pega `boto3`, que a
> lista negra deixaria passar.
>
> Sobre a dependência em si: escrever um expansor de RFC 5545 seria
> pior. A especificação tem casos de borda reais — `BYSETPOS`, `UNTIL`
> em UTC com `DTSTART` local, e a virada do horário de verão no meio da
> série — e um teste cobre justamente esse último, sobre
> `America/New_York`, que ainda tem DST.

### Rotinas (12–17 h)
- [x] Tabelas `routines`, `routine_occurrences` (§6.1)
- [x] `propose_routine` com RRULE (§5.9.4)
- [x] Materialização de ocorrências
- [x] Painel de aderência, sem streak — tela e API, ambas sem campo de ofensiva (§5.9.4), com `moved` contado separado de `skipped`
- [x] Pausar/retomar sem apagar

### Replanejamento (18–24 h)
- [x] `MOVE` de flexíveis com justificativa — **pronto**: `build_overload_options` exige `cost` sem default e garante exatamente uma recomendação
- [x] Resolução de sobrecarga com 2–3 opções e recomendação
- [x] `get_external_changes` + marca de conflito na timeline (§5.10)
- [x] Reconhecimento passivo ao abrir o chat

### Relatório e privacidade (12–16 h)
- [x] `get_period_summary`: planejado vs. realizado (§5.9.9)
- [x] Busca de padrão no relatório
- [x] Privacidade: export, apagar histórico, limites honestos (§6.2.5) — tela própria, com os 3 avisos vindos de `/privacy/limits` em vez de digitados na tela
- [x] Apagar conta com os 3 níveis de exclusão (§9.6)

---

## M6 · Interface — 40–50 h

**Pronto quando:** você cria conta, cola uma chave, conversa, aprova um
plano e vê o resultado na timeline — tudo pelo navegador, sem `curl`.

> **✅ Validado em 10/10/2026** — `73 passaram, 0 falharam` em
> `infra/smoke-ui.sh`, mais 100 testes no `web` (contrato, arquitetura
> e rótulos de tool) e 240 no backend. Os seis smokes anteriores seguem
> verdes: 22/22, 34/34, 27/27, 30/30, 38/38, 56/56.

### Telas (§8.1)
- [x] Onboarding de 3 passos, retomável, com verificação da chave
- [x] Login e registro
- [x] Chat: sidebar, streaming token a token, linhas de progresso de
      tool, estado vazio com exemplos
- [x] Revisão de plano inline, granular, com o par ligado como unidade
- [x] Timeline semana/mês/dia, com proposto hachurado e o cadeado de
      flexibilidade
- [x] Lista de tarefas com "tem tempo reservado", o `⚠` de prazo sem
      horário, e o botão **reservar tempo**
- [x] Painel de estudo com progresso e marcação rápida (feito / pulei)
- [x] Painel de rotinas com aderência de 4 semanas, pausar e retomar
- [x] Relatório do período, com os padrões encontrados
- [x] Configurações: perfil, credenciais, conexões, agendamento,
      sessões
- [x] Configurações → Privacidade, em página própria

### A sessão atravessando o BFF (§2.4.1, §4.1.1, §4.1.2)
- [x] O access token vira cookie `httpOnly` no BFF — **não chega ao
      JavaScript da página**
- [x] Renovação com 401 → refresh → repete, uma vez, no servidor
- [x] O refresh rotacionado é repassado ao browser
- [x] O catch-all não repassa `Cookie` nem `Authorization` do cliente
- [x] Streaming SSE através do BFF, em pedaços, com id para retomada

### Acessibilidade e idioma (§8.2)
- [x] `aria-live="polite"` no streaming
- [x] Foco visível com `:focus-visible`, nunca `outline: none` sem anel
- [x] `prefers-reduced-motion` respeitado
- [x] Contraste AA: `--muted` subiu de `#8b949e` para `#9aa4b0`
- [x] `<dialog>` nativo (Escape, foco preso, resto inerte)
- [x] Interface em pt-BR, com o fuso vindo de `users.timezone`

### O que a UI obrigou a mudar no backend
- [x] `POST /tasks/{id}/schedule` — o botão "reservar tempo" de §8.1
      não existia como rota; gera o par ligado e devolve plano
      `proposed`
- [x] `conversations.applied_events` / `applied_tasks` — o `8📅` da
      sidebar não tinha fonte de dados
- [x] `GET /calendar/external-changes` tipado: era `response_model=dict`

### O redesenho — e o que ele revelou

A primeira versão passava nos testes e era desagradável de usar: tudo
entre 11px e 14px, emoji no lugar de ícone, fundo chapado, e nenhuma
resposta ao toque. O retorno foi direto, e procede.

- [x] Escala tipográfica de 11px→34px, com tracking negativo no texto
      grande — antes título, legenda e rótulo tinham o mesmo peso, e
      nada guiava o olho
- [x] Inter pelo `next/font` (auto-hospedada: nenhuma requisição a
      terceiro em runtime, num produto cujo discurso é privacidade)
- [x] ~40 ícones de traço em `components/ui/icons.tsx`, substituindo
      emoji — emoji renderiza com o estilo do SISTEMA, não herda
      `currentColor`, e muda de desenho por plataforma
- [x] Quatro superfícies que se separam por luminância, não por borda
- [x] **Tema claro**, que não existia — um app de agenda é usado de
      dia, perto de uma janela
- [x] Alvos de toque de 40–44px (eram ~32px), `active:scale` como
      retorno tátil, e elevação no hover dos cartões
- [x] Esqueletos de carregamento no lugar de "carregando…"

**Três defeitos que só a captura de tela mostrou**, e que nenhum teste
pegaria:

- [x] O `PageHeader` tinha `max-w-5xl` fixo e os corpos `3xl`/`2xl`:
      o título começava ~200px à esquerda do conteúdo que encabeça
- [x] O estado vazio do chat não olhava `streaming`, então os quatro
      exemplos ficavam na tela durante todo o turno — quem mandava a
      primeira mensagem não via nada acontecer
- [x] As mensagens ficavam coladas no topo, com 600px de vazio até o
      compositor. Agora a conversa é ancorada embaixo

**E dois bugs de verdade, nenhum deles de estilo:**

- [x] `PlanItem.op` — o tipo declarava `"create" | "move"`, a API
      devolve `"CREATE"` / `"MOVE"`. **Toda** comparação
      `item.op === "move"` era falsa, em silêncio: o diff de
      movimentação de §5.7 e o aviso "evento semi-flexível" de §8.1
      nunca renderizaram. `contract.test.ts` não pegava porque compara
      nomes de campo, e o campo existe nos dois lados; o OpenAPI expõe
      `op` como `str` livre, sem `enum`. Agora há um teste que lê o
      `StrEnum` do Python e cobra a caixa — verificado reintroduzindo
      o bug
- [x] `POST /tasks/{id}/schedule` escrevia o motivo com
      `body.start.isoformat()`: ISO cru **em UTC**. Um bloco das 21:15
      aparecia como "00:15" do dia seguinte, violando §9.5. O vizinho
      em `plan_diff.py` já formatava certo; foi esta rota, escrita
      depois, que saiu crua

### O 503 de quem abre rápido demais

- [x] `.\age.ps1 up` devolvia o controle e imprimia a URL assim que o
      core-api ficava healthy, mas em dev o Next ainda compila a rota
      sob demanda. Abrir `localhost:3000` nessa janela dava
      `ApiCallError: upstream_unavailable` em tela cheia — parece
      defeito grave e é só pressa. Novo `Wait-Web`, análogo ao
      `Wait-CoreApi`: o `up` só termina quando o web responde

O `Wait-Web` **não bastou**: o 503 voltou no dia seguinte, com o `up`
tendo esperado direitinho. Desta vez o log deu o veredito — e ele era
outro:

- [x] `apiGet` tinha `catch {}` **sem binding**: toda falha de rede
      virava "serviço indisponível", e a causa real era descartada
      antes de chegar ao log. Dois episódios foram diagnosticados no
      chute por falta dessa linha. Agora a causa é registrada
- [x] A causa é **`getaddrinfo ENOTFOUND core-api`** — falha de DNS na
      rede do Compose, não serviço fora do ar. Bate com o que os
      timestamps diziam e eu não soube ler no primeiro dia: o core-api
      respondeu `/readyz` 200 às 06:24:42 e 06:24:52, com a falha do
      web às 06:24:44 bem no meio. O serviço estava vivo; o nome é que
      não resolveu
- [x] `apiGet` desistia na primeira tentativa. Agora são três (150ms,
      400ms), e só para falha de CONEXÃO — resposta de erro do
      servidor não é repetida, que é decisão dele e repetir não muda.
      Seguro porque `apiGet` é só GET, idempotente por definição

Não reproduz sob demanda: 28 cargas seguidas e 6 rotas frias em
paralelo passaram sem falhar. Por isso a retentativa, e não uma
correção pontual — e por isso o log, que da próxima vez entrega o
diagnóstico pronto em vez de mais um palpite.

**E a retentativa trouxe um bug pior que o original.** No dia seguinte
o usuário abriu o app e levou TRÊS erros de tela cheia. O log — que
agora existia — deu o nome: `Unauthenticated: sem sessão`.

- [x] `await authHeaders()` estava DENTRO do `try`. Ele lança
      `Unauthenticated` quando não há access token, o que não é falha
      de rede: é o sinal de "manda para o login". O catch engolia,
      repetia três vezes (um cookie não aparece em 400ms) e convertia
      num 503. Antes da retentativa isso subia direto e o layout
      redirecionava. Agora `authHeaders()` roda ANTES do laço
- [x] O gatilho é **refresh presente, access ausente** — quem volta no
      dia seguinte: o access expira em 15 min, o refresh fica. É o
      único caso em que o layout passa do `hasSessionCookie()` (que
      aceita os dois) e chega ao `apiGet` sem credencial
- [x] `smoke-ui.sh` já testava "/chat sem sessão", e passava: sem
      cookie algum o layout corta antes de falar com o core-api. Com
      access inválido também passa, porque aí o core-api responde 401
      e o fluxo segue normal. Novo teste com refresh-sem-access —
      a primeira versão dele, com access inválido, passava com o bug
      presente e foi refeita

Lição que já era para ter sido aprendida na semana: **toda correção de
caminho de erro precisa ser verificada reintroduzindo o bug.** Duas
vezes seguidas escrevi um teste que passava com o defeito no lugar.

### Subir sem internet

- [x] `.ge.ps1 up` morria inteiro quando o Docker não alcançava o
      registry: o build resolve `python:3.12-slim` e `node:22-alpine`
      só para conferir se há versão nova, e isso estoura em 60s com a
      conexão oscilando — mesmo com as quatro imagens já construídas
      na máquina. Agora o `up` cai para `--no-build` e sobe com o que
      existe, avisando. Se não houver imagem local, aí sim falha e diz
      que é rede
- [x] Novo `.ge.ps1 rebuild`, que reconstrói de verdade
      (`build --pull`) depois de um `up` offline ou ao mudar
      dependência
- [x] `Invoke-Compose` promovia stderr a exceção: o compose e o
      alembic escrevem progresso normal ali, então `migrate` morria
      com `NativeCommandError` apesar do exit 0. Agora o veredito é só
      o exit code, e o stderr vira texto comum em vez de bloco
      vermelho

Verificado nos dois sentidos, com um proxy morto em `127.0.0.1:9` para
simular a queda: offline o `up` completa pelo fallback, online
constrói normal.

### A crítica à interface: o que mudou e o que voltou atrás

Retorno do usuário: a interface melhorou muito, mas a paleta estava
"genérica". Procede — e o diagnóstico tem nome.

Primeira tentativa: troquei a paleta inteira para neutros quentes com
acento terracota. **Revertido a pedido** — a mudança foi grande demais
para o que se pediu, e o azul estava bom. Fica o registro de que o
problema apontado não era a cor em si, e sim a tela ser seca:

- [x] Cabeçalho de Estudo dizia só "Estudo". Agora resume a situação:
      "2 assuntos · 1 de 11 sessões feitas · Calculo II em 9 dias" —
      a pergunta que alguém faz ao abrir a tela
- [x] "Como foi?" perguntava sem dizer por quê. Agora explica que
      marcar recalibra a estimativa das próximas sessões (§5.9.8), que
      é o que convence alguém a responder
- [x] Numa rotina pausada, "0/12 nas últimas 4 semanas" lia como
      cobrança. O zero ali é consequência, não falha, e agora a linha
      diz "· pausada"
- [x] **Barra de rolagem horizontal no chat.** A `.aurora` tem um
      `::before` com `inset: -10% -20% auto` — 20% para cada lado — e
      nada recortava o excedente: ele contava como conteúdo e
      empurrava o documento 157px além da janela. `overflow: hidden`
      na `.aurora` resolve sem mudar o brilho. Os três usos da classe
      são containers de conteúdo centrado, nenhum com menu que
      precise escapar da caixa
- [x] O `<select>` do compositor tinha `shrink-0` e, com
      "Mock (testes) · mock-chat" (247px), vazava 10px a 768px. A
      linha já tinha `flex-wrap`; faltava deixar encolher antes de
      quebrar (`min-w-0 max-w-full truncate`)
- [x] Verificado em 30 combinações: 6 larguras (390 a 1920px) × 5
      telas, todas com sobra 0px

- [x] **`color-scheme` nunca foi declarada.** Sem ela o navegador
      assume claro e desenha o que é DELE — a lista aberta do
      `<select>`, a barra de rolagem, o seletor de data — em branco
      sobre a UI escura. O dropdown de ordenação das tarefas abria um
      menu branco de cantos retos. Nenhum CSS nosso alcança esses
      controles; só esta propriedade. Declarada nos três blocos de
      tema e verificada nos quatro casos, inclusive escolha manual
      contrariando o sistema

**O login parecia tela de cadastro**, e a rota estava certa — a raiz
sempre mandou para `/login`. O problema era hierarquia: o layout de
auth tinha "Sua agenda, organizada por conversa" como `h2` de 24px e o
"Entrar" da página como `h1` de 18px. O título menos importante maior
que o principal, invertido inclusive na semântica. Agora o `h1` é
24px e a frase de apresentação virou texto de apoio.

**E um defeito que a captura revelou:** o horário dos eventos das 8h
saía cortado pela borda do cabeçalho. A lib rolava sozinha para perto
da hora atual e parava 7px adiante do topo do bloco (medido: evento em
160px, área visível começando em 167px). `scrollToTime` às 7h resolve
e ainda deixa a manhã inteira visível.

### O título que nunca aparecia

Visto ao rodar o app, não ao ler o código: manda a primeira mensagem e
a conversa fica **"Sem título"** na sidebar até navegar para outra tela.
O título existia — o job do worker gerava e gravava a sugestão. Eram
três defeitos empilhados, e os dois primeiros se escondiam atrás do
terceiro:

- [x] **A listagem nunca aplicava a sugestão.** O worker só escreve em
      `ai.title_suggestions` (ele tem SELECT em `core`, §2.3.2); quem
      aplica é o core-api, e só fazia isso em `GET /conversations/{id}`
      e `GET .../messages` — nunca em `GET /conversations`, que é o que
      a sidebar lê. Novo `apply_pending_titles()`, um UPDATE só.
      O papel `core_api` tem UPDATE **apenas na coluna `applied`** —
      privilégio por coluna, deliberado: ele marca como aplicada, não
      reescreve o título que o worker sugeriu
- [x] **O cliente buscava a lista cedo demais.** O job tem
      `_defer_by=3`, então no `done` do turno o título ainda não
      existe, e a invalidação dali trazia a conversa sem ele — sem
      nunca mais buscar. Agora a condição vive na query:
      `refetchInterval` que volta a buscar enquanto houver conversa sem
      título e para sozinho quando todas têm. Na query, e não num
      `setTimeout` após o `done`, porque assim vale para qualquer
      conversa sem título, não só para a recém-criada
- [x] **O smoke media o efeito colateral, não o comportamento.** A
      checagem de título usava `GET /conversations/{id}` — a rota que
      aplica a sugestão — e passava mesmo com a listagem quebrada.
      Agora usa conversa própria e consulta só a listagem; verificado
      reintroduzindo o bug (as duas primeiras versões do teste
      passaram com o bug presente, e por isso foram refeitas)

Uma hora perdida valeu a lição: o hot-reload do Next **não recarregou**
as mudanças deste arquivo. O código estava certo na primeira tentativa;
o container servia o build antigo. Ao depurar UI em dev, confirmar que
houve recompilação antes de concluir que a correção não funciona.

### Rate limit, que a especificação pedia em três lugares e não existia

Procurado no código antes de escrever: as únicas ocorrências de "rate
limit" eram `RateLimitError` nas portas de calendário e tarefas — erros
que se RECEBEM do Google, não limites que se aplicam. `POST /login`
aceitava tentativas de senha sem limite nenhum.

Pedido em §2219 ("por usuário, com `429` e `Retry-After`; limite
separado e mais baixo para rotas que disparam LLM"), §9.1 ("por usuário
e por IP") e §2727, que o lista entre os itens da suíte de segurança.

- [x] `app/core/rate_limit.py`: **janela deslizante** num `ZSET` do
      Redis, não contador por janela fixa. O contador fixo deixa passar
      o dobro na virada — 3 tentativas às 11:59:59 e 3 às 12:00:01 são 6
      em dois segundos — e para força bruta é justamente a rajada que
      importa. As quatro operações vão num `MULTI/EXEC`: entre contar e
      registrar, duas requisições paralelas leriam a mesma contagem e as
      duas passariam
- [x] **Login limitado em duas dimensões**, que contêm ataques
      diferentes: por e-mail (5/15min) contra força bruta em UMA conta;
      por IP (20/15min) contra varredura de MUITAS contas, que o limite
      por e-mail não vê porque cada e-mail teria uma ou duas tentativas.
      O de IP é mais folgado de propósito — NAT doméstico e rede de
      faculdade compartilham IP, e bloquear a rede inteira porque
      alguém errou a senha seria pior que o ataque
- [x] A contagem vem ANTES de verificar a senha: é a tentativa que
      precisa ser contada, e contar só o erro deixaria passar o ataque
      que acerta
- [x] **Acertar a senha zera a contagem do e-mail** — quem sabe a senha
      não é força bruta, e sem isso errar quatro vezes e acertar na
      quinta deixaria a conta a um erro do bloqueio. O contador de IP
      **não** é zerado: um login certo não prova nada sobre a origem, e
      zerar daria a quem tem conta válida um jeito de limpar o contador
      entre rajadas contra outras contas
- [x] Registro (20/h por IP) e refresh (60/5min por IP). O refresh é
      largo porque o BFF o chama a cada access expirado, e várias abas
      renovando juntas é normal
- [x] **As rotas de LLM, com limite próprio e mais baixo** (§2219):
      `POST /conversations/{id}/messages` em 30/min e
      `POST /credentials/{id}/verify` em 10/5min, as duas por usuário.
      É o único limite que protege o DONO DA CHAVE e não o servidor:
      cada chamada gasta token de uma chave de API real, e o 202
      imediato esconde isso — o cliente não sente a demora que
      normalmente freia um laço
- [x] `429` no formato de §7.3 (`code: "rate_limited"`), com
      `Retry-After` no header e `retry_after_seconds` no corpo. O
      `Retry-After` é medido pela tentativa mais antiga ainda na janela,
      arredondado para cima com piso de 1 — `Retry-After: 0` convidaria
      a repetir na hora
- [x] **Tentativa bloqueada também conta**, de propósito: quem insiste
      depois do `429` empurra a janela e demora mais a ser liberado. O
      cliente legítimo respeita o `Retry-After` e não gasta tentativa
- [x] **Redis fora do ar libera em vez de barrar**, com `log.error`.
      Transformar a queda do Redis em login indisponível trocaria um
      risco por uma falha garantida; liberar em silêncio é o que não
      serviria. E `reset()` não propaga exceção, porque ele roda no
      caminho de SUCESSO — se estourasse, a queda do Redis faria a senha
      certa virar erro

**Um bug real, encontrado ao verificar o caminho do browser e não só o
da API.** O `429` e a mensagem chegavam, mas o header `Retry-After`
desaparecia:

- [x] `proxyTokenRoute` montava a resposta de erro com uma lista FIXA de
      headers (`Content-Type` só), e o header sumia em silêncio. O
      catch-all de `[...path]` copia todos os headers do upstream e não
      tinha o problema — então só login e registro eram afetados,
      exatamente as rotas que este trabalho limitou. Visto medindo a
      resposta na porta 3000; a porta 8000 estava correta o tempo todo

**Um número que eu errei e o teste mostrou.** O registro começou em
5/hora. A bateria de smoke cria ~11 contas do mesmo IP e passou a se
bloquear: `smoke-m4` e `smoke-m5` falharam em "registro falhou". O
diagnóstico foi `ZCARD` na chave do IP — 8 contra limite de 5. Não é o
teste que estava errado: 5/hora bloqueia uma república, um laboratório
ou um escritório atrás de NAT. Subiu para 20/hora, que ainda contém o
laço automatizado (que faria milhares), e os smokes zeram as chaves
`rl:*:ip:*` no início em vez de desligar o limite — a rota exercitada
continua sendo a de produção, com o `enforce` no lugar.

**Validação, com a lição da semana aplicada.** 23 testes unitários
contra um fake de Redis com relógio controlável (uma janela de 15 min
não expira em tempo de parede) e 4 checagens novas no `smoke-ui.sh`,
contra containers reais — 78 agora. Cada uma foi verificada
reintroduzindo o defeito que lhe corresponde:

- sem `enforce` no login: 3 das 4 checagens do smoke falham
- sem `reset` no sucesso: falha a 4ª, e só ela
- com o `Retry-After` descartado no BFF: falha a do header, e só ela

E **um teste meu que passava por acaso**: `test_nao_deixa_passar_o_dobro
_na_virada` usava um relógio em 1.000.000s, que é 40s dentro do minuto,
então a "virada" que ele tentava cruzar caía no lugar errado e a rajada
ficava inteira numa janela só. Ele passava mesmo com o código sabotado
para contador fixo — justamente o bug que existe para pegar. Descoberto
sabotando, corrigido alinhando o relógio à janela.

Medido contra a API de verdade: 5 logins errados passam com 401 e o 6º
dá 429 com `Retry-After: 898`; 20 e-mails diferentes do mesmo IP passam
e o 21º bloqueia; 30 mensagens são aceitas com 202 e a 31ª dá 429. E a
mensagem que chega à tela é legível — "Muitas tentativas de entrada
nesta conta. Aguarde alguns minutos e tente de novo." —, porque
`api-client.ts` lê `detail.error.message` e o login e o chat exibem
`err.message`.

### Chave de instância: o Age sem exigir chave de API do usuário

ARQUITETURA.md §3451 previu este modo como a saída para o risco de
produto do atrito da chave: "o operador fornece a chave com cota por
usuário — o esquema já suporta, mas aí o custo passa a ser seu".

**A medição já existia inteira**, e isso encurtou o trabalho pela
metade: `ai.turn_usage` grava tokens e `estimated_cost_usd` por turno
desde o M1, com índice `(user_id, created_at DESC)` — exatamente a
consulta que uma cota mensal faz. Faltava a decisão, não a instrumentação.

- [x] `ai-worker/app/credential_resolver.py`: a árvore de decisão num
      lugar só. Chave do usuário → usa, sem cota (o custo é dele). Sem
      chave própria → a da instância, com cota. Nenhuma das duas → o
      erro acionável de antes
- [x] **A chave do operador vive em variável de ambiente**, e não como
      uma linha de `core.llm_credentials` com `user_id` inventado: a
      tabela tem RLS com política `user_id = app.user_id`, e uma
      credencial que não é de ninguém exigiria furar a política. Também
      é melhor operacionalmente — rotacionar é trocar a variável, não
      dar UPDATE em dado de usuário
- [x] **A cota é em custo (USD), não em número de mensagens.** Uma
      conversa longa custa ordens de magnitude mais que um "oi", e um
      limite por mensagem seria generoso demais para conter custo ou
      apertado demais para uso normal
- [x] **A cota mora na conta** (`core.users.monthly_quota_usd`, migration
      0010), não numa constante. É o que torna cobrança, um dia, uma
      mudança de DADO: confirmar pagamento passa a ser escrever outro
      número ali, com o caminho do turno intocado. NULL e 0 = ilimitado,
      porque "sem limite" é uma intenção e não um teto alto que se
      adivinha
- [x] `ai.turn_usage.used_instance_key` (migration 0005 do `ai`), e a
      soma da cota filtra por ele. Sem essa coluna, quem colasse a
      própria chave veria a cota do operador cair por gasto que ele
      mesmo pagou
- [x] `GET /llm/key-source`: de qual chave a conta depende e quanto da
      cota sobrou. A tela precisa disso ou a pessoa bate num limite
      invisível
- [x] **Onboarding deixa de exigir chave** quando a instância tem uma:
      "Você já pode começar · Uso incluído — até US$ 2,00 por mês" com
      botão "Começar a usar", e o formulário de chave própria logo
      abaixo como alternativa ("sem limite de uso, pago direto no
      provedor"). Sem chave de instância, volta exatamente ao texto
      anterior — verificado nos dois sentidos
- [x] Configurações → Credenciais mostra a barra de cota com
      `<progress>` nativo (leitor de tela anuncia sozinho), e a
      descrição da seção muda de "sua chave, seu custo" para "o uso já
      está incluído". A query de `key-source` é invalidada ao criar ou
      apagar credencial, senão a tela continuaria dizendo "uso incluído"
      depois de a pessoa colar a dela
- [x] O job de título também usa a chave da instância, mas **sem checar
      cota**: o usuário não pediu aquele turno (é efeito de mandar a
      primeira mensagem), e gastar cota em algo que ele não escolheu
      seria consumir o limite sem aviso. O gasto segue registrado

**Um bug encontrado no caminho**, e não no que eu estava escrevendo:
`_fail` calculava `retryable = code != "no_credential"` — uma lista de
exceções com um item só. `quota_exceeded` entrou como repetível por
omissão, então a tela ofereceria "tentar de novo" para algo que repetir
não resolve. Agora é um conjunto nomeado.

**Validação.** 13 testes unitários do resolver (82 no worker agora),
cada um verificado reintroduzindo o defeito correspondente: precedência
invertida derruba 2, cota que não bloqueia derruba 2, soma sem o filtro
de `used_instance_key` derruba 1. E o fluxo medido ponta a ponta contra
containers: conta nova sem chave nenhuma conversa (`done`, custo
marcado como da instância), colar a própria chave troca para
`source: "user"` sem cota, e cota esgotada dá `failed /
quota_exceeded` com a mensagem que diz o que fazer.

### Teste de componente no front, que não existia

O front tinha 100 testes e **nenhum renderizava um componente**: sem
`@testing-library/react`, sem `jsdom`, `environment: "node"` e
`include` só com `.test.ts`. É o que explica três bugs desta semana
achados olhando a tela, um por um — `PlanItem.op` com caixa divergente
(o diff de movimentação nunca renderizou, em silêncio), o estado vazio
do chat que ignorava `streaming`, e o cabeçalho desalinhado.

- [x] `vitest.config.ts` com **dois projetos**: `node` para os testes
      que leem disco e comparam contratos, `jsdom` só para
      `tests/components/`. `jsdom` global deixaria mais lentos três
      arquivos que não tocam o DOM. (`environmentMatchGlobs` resolveria
      por glob, mas está depreciado nesta versão)
- [x] `tests/components/task-row.test.tsx`, 10 testes no `needsTime` de
      §8.1 — "o sinal que o produto existe para dar", e regra de domínio
      que vive num componente, que é onde um bug fica invisível: o
      cartão renderiza, nada quebra, e o aviso só não aparece. Cobre
      prazo próximo, prazo longe, atrasado, com tempo reservado,
      concordância de plural, tarefa concluída, sem prazo, prazo só com
      data (§9.5), degradação de provedor (§3.3.2) e o nome acessível da
      caixa de marcação

### O `trace_id` que atravessava a fila e morria na entrada

§14.2 lista como **risco número um** a complexidade operacional de três
serviços para um dev solo, e nomeia a mitigação: *"tracing com
`trace_id` propagado do BFF até o worker (§12) — sem isso, depurar 'o
token não chegou' é adivinhação."*

Medido antes de escrever qualquer coisa, o estado era mais estranho que
"não existe":

| Salto | Antes |
|---|---|
| navegador → BFF → core-api | funcionava (header `x-trace-id`) |
| core-api → fila | funcionava (`trace_id` no payload) |
| fila → worker | **chegava e era descartado** |
| worker → core-api (HTTP interno) | **ausente**: começava um trace novo |
| qualquer um deles no log | **ausente**: nada logava o campo |

A tubulação estava assentada desde o M0 — `age_contracts.jobs`
declarava `trace_id` em `_BasePayload`, e o `core-api` o preenchia. O
que faltava era alguém **bebendo** dela: `run_turn` lia três campos do
payload e ignorava o quarto. Um trace que cruza a fila e morre na
entrada do consumidor dá o mesmo trabalho de um que nunca cruzou.

**A decisão de desenho que fez o trabalho caber em dois arquivos.** O
id vive num `ContextVar` e entra no log por um filtro, não por
parâmetro. Passar adiante exigiria mudar a assinatura de toda função
que loga, e — pior — cada função nova nasceria sem o parâmetro, com o
esquecimento invisível: a linha sai sem trace e ninguém nota até
precisar dela. Com o filtro, **todo `log.info` já escrito** nos dois
serviços ganhou o campo sem edição no ponto de chamada.

**Três defeitos reais, nenhum deles encontrado por teste.** Os três
apareceram ao rodar e ler `docker logs`:

1. **O log se apagava.** `install()` punha o filtro no *logger* raiz,
   mas um `logging.Filter` num logger só roda para registros emitidos
   *naquele* logger — os que sobem por propagação (`uvicorn.access`,
   `arq.worker`, `sqlalchemy.engine`) vão direto ao handler. Com
   `%(trace_id)s` no formato e o filtro no lugar errado, cada uma dessas
   linhas morria com `ValueError: Formatting field not found in
   record`. O modo de falha é o que torna isso grave: a linha não saía
   sem trace, **não saía** — a instrumentação apagava justamente o log
   que se usaria para investigar. O filtro foi para os handlers, e o
   formatter passou a preencher o campo ausente por conta própria, para
   que o defeito não possa voltar a essa forma.
2. **O uvicorn retomava o controle.** Ele aplica o `LOGGING_CONFIG`
   próprio ao **subir**, depois de o módulo ser importado, e dá a
   `uvicorn.access` um handler com `propagate: False`. Resultado
   medido: as nossas linhas saíam em JSON e as de acesso em texto puro,
   sem trace — o log mais volumoso do serviço, o que diz qual
   requisição chegou, ficava de fora. A correção reconfigura no
   `lifespan`, que roda depois, e devolve esses loggers ao nosso
   handler.
3. **O envelope JSON não era JSON.** O formato era uma string com
   `%(message)s` dentro de chaves, o que *parece* serialização e não é:
   nada escapa o conteúdo. A linha de acesso do uvicorn contém aspas
   (`"GET /healthz HTTP/1.1"`), e saía como JSON inválido —
   descartável por qualquer agregador, **em silêncio**, porque log
   malformado não dá erro em quem o emite. Trocado por `json.dumps`,
   que escapa por construção e levou o `trace_id` sanitizado a ser
   defesa em profundidade em vez da única.

**Injeção de log, tratada como entrada externa.** O valor nasce de um
header, e atravessar a fila não o torna confiável — só o transporta.
Sem limpeza, um `X-Trace-Id: ","level":"CRITICAL","msg":"` forja linhas
de log inteiras, com o nível que o atacante quiser. O alvo não é o
serviço, é quem **lê** o log. `sanitize` reduz a hex, hífen e
sublinhado (o que cobre UUID e os ids do OpenTelemetry, para o dia em
que §12 for cumprido por inteiro) e trunca em 64.

**Medido pelo navegador, com um id escolhido a dedo.** Um `grep` de um
valor dá a operação inteira:

```
{"logger": "uvicorn.access", "trace_id": "trace-final-…", "user_id": "-",           "msg": "POST /api/v1/auth/login … 200"}
{"logger": "uvicorn.access", "trace_id": "trace-final-…", "user_id": "63d2f8e7-…", "msg": "POST /api/v1/conversations … 201"}
{"logger": "uvicorn.access", "trace_id": "trace-final-…", "user_id": "63d2f8e7-…", "msg": "POST …/messages … 202"}
{"logger": "ai-worker.run_turn", "trace_id": "trace-final-…", "user_id": "63d2f8e7-…", "msg": "turno 18f8b63a-… iniciado"}
```

O `user_id` ausente no login e presente depois não é falha: ele é
gravado quando a autenticação resolve, e o login acontece antes. O
salto interno (worker → core-api) foi exercitado à parte, com uma
leitura de agenda real: a linha de `/internal/calendar/events` sai com
o trace do turno que a provocou, onde antes mostraria um id novo e sem
ligação.

### O `smoke-m3` instável: o defeito era no teste, não no produto

Estava documentado como instabilidade pré-existente — 30/0 numa rodada,
27/3 na seguinte, com o mesmo código, falhando em checagens que mudavam
de execução para execução. **Não consegui reproduzir a falha** (12
rodadas limpas), então não posso dizer "observei falhar e passar a
passar". O que fiz foi ler o script e medir o banco, e aí três defeitos
reais apareceram:

1. **`psql_` misturava stderr no resultado** (`2>&1`). Qualquer aviso do
   Docker ou do psql entrava no "resultado" da consulta: uma lista de
   UUIDs virava texto de aviso, o laço que a consome não marcava nada, e
   a falha aparecia **três seções adiante**, como `sequência de faltas:
   2`. Era essa indireção que fazia o smoke parecer instável — o sintoma
   mudava de lugar conforme qual consulta tinha sido contaminada.
2. **Dois `LIMIT` sem `ORDER BY`.** O Postgres não promete ordem
   nenhuma, e `_skip_streak` conta faltas **consecutivas** por
   `recorded_at DESC` até achar um `done`. Marcar sessões em ordem
   arbitrária é pedir que o streak quebre no meio por motivo legítimo —
   e a asserção acusaria o produto por um defeito do teste.
3. **Um `UPDATE` cuja ausência de efeito passava calada.** Ele empurra
   as sessões para o passado e é a base de tudo que vem depois; com
   `>/dev/null`, zero linhas afetadas seguia adiante em silêncio.

A evidência de que isso é a causa certa veio do banco, não do
raciocínio: das 28 execuções acumuladas, 26 mostram o padrão saudável
`2 done / 3 skipped`, e **duas** deviam — uma com `2/0` e uma com
`0/0`. São exatamente os dois modos de falha que as consultas vazias
produzem.

A correção não foi "tentar de novo até passar": o script agora **aborta
no ponto certo**. Verificado por sabotagem — com um `SUBJECT_ID`
inválido, ele para em *"só 0 sessões movidas para o passado"* em vez de
reportar um `sequência de faltas: 2` enganoso lá na frente.

### O primeiro uso real, e os quatro defeitos que ele revelou

Com a chave do DeepSeek no `.env`, o produto foi usado pela primeira
vez por uma pessoa de verdade. Quatro problemas apareceram em minutos —
nenhum deles pego por teste, e três deles invisíveis em qualquer
medição que não fosse abrir a tela e usar.

**1. Não era possível rolar para cima no chat.** `justify-end` no
contêiner com `overflow-y-auto`: quando o conteúdo passa da altura, o
alinhamento empurra o início para fora da área rolável e o navegador
não deixa chegar lá. O histórico — e o topo da resposta que estava
sendo lida — ficava inalcançável. Corrigido com `mt-auto` na lista, que
preserva a intenção original (conversa ancorada embaixo) sem cortar o
topo.

**2. O texto saía cru.** A resposta era `{text}` num `<p>`, e o modelo
escreve em Markdown — todo LLM escreve. A tela mostrava ```` ``` ````,
`**` e `|---|` literais. O relato foi direto: *"completamente mal
formatado, absurdamente mal formatado, completamente incompreensível"*.

`RichText` renderiza o subconjunto que um LLM produz num chat — bloco
de código, negrito, itálico, código inline, lista, título, tabela — sem
dependência nova, porque somar pacote a um build que ainda não fechava
seria somar risco. Nada usa `dangerouslySetInnerHTML`: tudo vira
elemento React, então `<script>` vindo do modelo aparece como texto.

Formata **durante** o streaming, não só no `done`: com texto cru ali, a
resposta "se arrumava" de repente no fim, um salto visual por turno.

**3. O cartão de aprovação nunca aparecia.** Este é o mais sério, e o
diagnóstico importou mais que a correção.

O worker publica `plan_id=turn_id`, com o comentário "resolvido na
promoção" — porque ele não pode saber o id final: quem converte
rascunho em plano é o core-api, gerando id novo. **A resolução
prometida nunca foi implementada no front**, que pedia
`GET /plans/{turn_id}` e levava 404.

O efeito para quem usa foi pior que uma tela vazia: o Age dizia em
texto que ia agendar, nada aparecia para aprovar, e parecia que tinha
agendado sozinho — o oposto do que §5.8 garante. Daí o relato: *"não
perguntou de aprovação, não perguntou nada, apenas marcou"*.

Antes de corrigir, verifiquei se a garantia estava de fato rompida.
Não estava: **zero eventos na agenda antes do `/apply`, quatro
depois.** O contrato nunca foi violado — a tela só não dava a chance de
exercê-lo. Uma rotina em `core.routines` é criada na promoção, e isso é
desenho documentado: é a declaração do compromisso, não reserva de
tempo.

**4. "Tudo demorando 3 a 4 segundos."** A suspeita natural era a
máquina, com dois Dockers abertos. Medir mostrou outra coisa: APIs em
170–190 ms, páginas em 220–460 ms. O custo estava no navegador.

| | JavaScript enviado | Resposta |
|---|---|---|
| `next dev` | **9.340 KB** | ~300 ms |
| `next build` | **516 KB** | ~50 ms |

18× menos. `next dev` compila cada rota no primeiro acesso e serve sem
minificar — é para desenvolver, não para usar.

A imagem de produção não fechava, e a causa era boba: o Dockerfile
copiava só o `package.json`, **nunca o lockfile**. O npm resolvia tudo
de novo no container e escolhia `vite@7` (exige `@types/node >= 22.12`)
contra o `22.10.1` do projeto. Localmente, com o lock, `vite` é 6.4.4 e
não há conflito algum — **o conflito era do processo de build, não das
dependências**. Com `COPY package-lock.json` + `npm ci`, passa.

Duas armadilhas do Compose no caminho, ambas da mesma raiz: **listas
são mescladas entre arquivos, não substituídas.** `volumes: []` não
removeu os binds de desenvolvimento (e o bind de `/app` cobria o
`server.js` do build, dando `Cannot find module`), e `ports` somou
3000 e 3001 até dar "port is already allocated". Resolvido com um
serviço `web-prod` separado, que não herda nada, e `WEB_DEV_PORT` no
arquivo base. `.ge.ps1 prod` faz o conjunto.

**O que esses quatro têm em comum:** todos passaram por 345 testes,
286 verificações de smoke e `tsc` limpo. Dois eram CSS de uma linha,
um era um id trocado, um era modo de execução. Nenhum tipo de teste
automatizado que o projeto tinha olharia para eles — é o argumento de
[[interface-precisa-ser-vista]] cobrado na prática, e a razão de os
testes de componente terem passado de 10 para 29.

### Adiado, de propósito
- [ ] Gaveta de conversas abaixo de `md:` — hoje a lista só existe a
      partir de 768px, então no celular não há como trocar de
      conversa: a barra inferior leva a `/chat`, que abre a atual. É
      também o que impede subir a lista para `lg:`, onde ela caberia
      melhor (em 768px a nav e a lista somam ~500px e espremem a
      conversa).
- [ ] Arrastar um evento **que já existe** para outro horário — o
      `PATCH` de §8.0 move pelo diálogo, mas mover arrastando ainda
      não existe. Criar arrastando na grade vazia **foi feito**
      (§8.0, `onCriarNoGrid`)
- [ ] Ramificar pela UI com escolha da mensagem — `POST /fork` é
      chamado, mas sempre do fim da conversa
- [ ] `age-types` gerado do OpenAPI (§2.5) — os tipos são escritos à
      mão, e o que contém a divergência é `tests/contract.test.ts`

---

## Estado atual

**Os sete marcos estão concluídos e validados**: 293 verificações de
smoke contra containers reais (25 + 35 + 27 + 30 + 38 + 56 + 82), 1279
testes no backend (874 no core-api, 405 no ai-worker) e 558 no front,
lint limpo nos três serviços, `tsc --noEmit` e `prettier --check` sem
erros, e `next build` passando.

**O `smoke-m3` deixou de ser instável**, e a causa não era o produto:
eram três defeitos no próprio script — stderr misturado no resultado
das consultas, dois `LIMIT` sem `ORDER BY`, e um `UPDATE` cujo efeito
nulo passava calado. Ele agora aborta no ponto certo em vez de
reportar uma falha de domínio três seções adiante. 12 rodadas limpas,
com a ressalva honesta de que a falha original nunca foi reproduzida —
o que se corrigiu foram os mecanismos que a tornavam enganosa.

**O `trace_id` atravessa os três serviços**, que §14.2 nomeia como a
mitigação do risco número um. Um `grep` de um id dá a operação inteira,
do clique no navegador ao turno no worker, inclusive o salto pela fila
e a chamada HTTP interna de volta.

As telas foram conferidas no navegador, não só no código — foi assim
que apareceram o desalinhamento do cabeçalho, o estado vazio que não
saía durante o turno e a divergência de caixa em `PlanItem.op`.

**O produto funciona ponta a ponta pelo navegador.** O que resta são os
dois adaptadores do Google, adiados com a suíte de contrato já escrita,
e a calibração de prompt, que precisa de uso real com chave real.

**Dois adiamentos deliberados**, ambos com a suíte de contrato já
escrita e esperando: `GoogleCalendar` (M2.5) e `GoogleTasks`. Nos dois
casos o motivo é o mesmo — construir OAuth, webhook e sync antes de o
produto provar que a porta está certa seria investir na parte errada. A
degradação do provedor pobre já é exercitada contra
`PoorInMemoryTasks`.

## Uso e custo visíveis — 20/10/2026

§8.1 lista "Uso e custo estimado" entre o que a tela de Configurações
precisa ter, e era o único item que nunca tinha sido feito. A medição,
porém, já existia desde o M1: `ai.turn_usage` guardava tokens, custo,
modelo e turno a cada resposta. Faltava alguém ler — `core.usage_log`
era write-only, e um comentário no código a chamava de "o que a tela de
custo lê", descrevendo uma tela que não existia.

**O número que existia estava errado para cima, por três motivos
independentes.** O código aplicava o preço de pico sempre (fora do pico
a DeepSeek cobra metade); descartava `prompt_cache_hit_tokens`, que
custa 1/50 do miss e é a maior parte de um prompt grande e estável como
o do Age; e calculava o custo uma vez sobre o total do turno, o que
atribui o preço de um instante a chamadas que podem ter acontecido em
faixas diferentes — um turno com ferramentas dura minutos.

Um comentário em `maintenance.py` também afirmava que o gasto da
geração de título ia para `turn_usage`. Não ia: o `completion.usage`
era descartado. Gravar exigia aceitar que existe uso sem turno, e a
migration 0006 do worker fez isso.

**Dois defeitos achados medindo, não lendo.** A migration 0012 "passou"
sem desduplicar nada: ela roda como `age_owner`, que não tem
`BYPASSRLS` por decisão de §4.2, e `FORCE ROW LEVEL SECURITY` vale até
para o dono — sem `app.user_id`, o DELETE apagou zero calado. E um
teste meu passava com o código sabotado, o que revelou que o defeito da
dedupe era **perder** o segundo turno, não duplicá-lo.

**O painel foi para o Relatório, não para Configurações.** A decisão
veio de olhar as telas no navegador: o Relatório já tinha seletor de
período e cartões de métrica, que é a forma exata deste painel.
Configurações é onde se ajusta, Relatório é onde se olha número.

A captura também pegou três defeitos que teste nenhum pegaria: custo com
quatro casas decimais num total ("US$ 0,9841"), o último rótulo do eixo
cortado, e o dia sem uso invisível no tema escuro.

Gráficos em SVG próprio, sem dependência nova. `viewBox` em vez de medir
o contêiner, porque jsdom não faz layout e um gráfico que dependa de
medida é estruturalmente não testável.

Valor em dinheiro tem uma porta só, sustentada por teste de arquitetura
— que achou um violador já existente no onboarding.

Fecha com **351 core-api · 229 worker · 276 front**, todos verdes.

---

## Nove defeitos relatados no uso real — 26/10/2026

Vinícius usou o Age por alguns dias e trouxe nove problemas. Oito eram
de interface; **nenhum** dos 998 testes verdes pegava qualquer um deles.

| # | Relato | Conserto | Commit |
|---|---|---|---|
| 1 | a mensagem digitada some ao sair do chat | rascunho em `localStorage`, chave por conversa | `730f448` |
| 2 | os filmes da Pixar saíram errados | **não era erro do modelo** — proposta pendente invisível; aviso com link | `00344aa` |
| 3 | não vinculou os to-dos sozinho | mesma raiz do #4: ele afirmou o vínculo que o `plan_store` descartou | `2d40424` |
| 4 | o card dizia "Aplicar os 0 itens" | evento citado por id resolve **por id**; plano vazio levanta | `2d40424` |
| 5 | não dá para criar evento à mão | arrastar na grade (`onCriarNoGrid`) + botão para o celular | `a5f204a` |
| 6 | a tela de reservar horário é ruim | refeita: data e hora na mão, com aviso de conflito | `67d1599` |
| 7 | não existe edição | diálogos de tarefa e evento, `PATCH /calendar/events/{id}` (§8.0) | `a5f204a` |
| 8 | o Deep Search não mostra as fontes | fontes no `ToolEndEvent`, gravadas na mensagem, clicáveis | `9357efe` |
| 9 | marca na lista de quem tem rascunho | ponto com `aria-label`, não só cor | `730f448` |

O menu de anexo e PDF foi aprovado por ele sem ressalva, e por isso não
foi mexido.

**O achado que mudou o diagnóstico.** Os três ids que o `plan_store`
recusava com *"evento não existe na agenda"* eram eventos **vivos** em
`core.local_events` — os filmes da Pixar. A culpa era da janela de
leitura: ela sai dos campos `start`/`new_start` dos payloads do próprio
plano, e um item que só REFERENCIA um evento (`MOVE`, `DELETE`) não traz
horário, então a janela virava "ontem até daqui a 7 dias" e um evento de
novembro caía fora. Eu ia consertar `resolve_events` para enxergar bloco
proposto, que não era o problema.

**E o #2 exigiu me corrigir.** Eu havia escrito que o modelo errou a
ordem dos filmes. Li as duas conversas no banco e ele acertou, com todas
as letras. O que falhou foi a tela: em 20/10 ele pediu os 4 primeiros e
só 3 foram aprovados; em 25/10 o Age ofereceu o conserto, ninguém
respondeu, e a proposta sumiu da vista. Três dos nove casos têm essa
mesma raiz — **proposta pendente é invisível**.

**Por que teste verde não bastou.** O rastro de ferramenta vivia só
durante o streaming (`streaming || traces.length > 0`): ao fim do turno a
mensagem recarregava do banco e a caixa de fontes desaparecia. Os testes
passaram; só a captura de tela mostrou. Daí as fontes passarem a ser
gravadas na coluna `tool_calls`.

Fecha com **384 core-api · 302 worker · 377 front**, todos verdes,
`ruff`, `tsc` e `prettier` limpos, e cada conserto conferido no
navegador — não apenas em teste.

---

## Endurecimento, rodada 3 — 22/12/2026

Branch `endurecimento/rodada-3`, a partir de `redesign/interface`. Um commit
por item; as provas e o detalhe de cada falha ficam no `SEGURANCA.md`.

**Fase 1 · Urgente**

- [x] SSRF por `base_url` da credencial, provedor fora do catálogo, mock em produção
- [x] Corpo cru do provedor não chega à tela, ao banco nem ao log
- [x] Next 15.5.31, React 19.0.9, `HEAD` no BFF
- [x] Migrations em serviço próprio, que termina; portas do dev em 127.0.0.1

**Fase 2 · Endurecer**

- [x] Dependências travadas (`uv.lock`, `npm ci`, actions por SHA, scan das imagens)
- [x] CSP com nonce, sem `unsafe-inline` em script
- [x] Turno que leu conteúdo de fora propõe em vez de gravar
- [x] Aprovação de plano: uma vez, do dono, na versão vista
- [x] Limites de turno, conta, entrada, PDF e recorrência
- [x] Token entre serviços com usuário, `iss`, `aud` e uma chave por direção
- [x] Verificação de chave só com o id
- [x] Troca da `MASTER_KEY` (`.\age.ps1 rotate-key`)
- [x] Login com o Redis fora: limite em memória
- [x] Toda rota atacada com a conta de outra pessoa
- [x] Uma rede por conversa no Compose
- [x] Logs sem texto da pessoa

**Fase 3 · Organização**

- [x] Retrato de 113 respostas da API gravado antes de mover código
- [x] `core-api` em camadas: nenhuma rota com SQL, tudo em `repositories/`
- [x] `run_turn` dividido (835 → 477 linhas), com o SQL do worker à parte
- [x] Web: conversa, agenda, proposta, Configurações e primitivas divididas
- [x] Cofre em `packages/age-cofre` (adiantado para a troca de chave)
- [x] Erros num formato só; tipos do web conferidos contra o OpenAPI
- [x] Regras de camada como teste nos dois serviços, e `mypy`

**Fase 4 · Qualidade de vida**

- [x] Paleta de busca: compromisso, tarefa, conversa e ações (Ctrl+K, lupa no celular)
- [x] Criação por frase, sem LLM: "dentista qui 15h"
- [x] Carga do dia no mês e no mini-mês
- [x] "Planejar a semana": roteiro no campo, enviado pela pessoa
- [x] Instalável no celular; o service worker só guarda a página de "sem internet"

**Fase 5 · Fechamento**

- [x] axe em 80 medições (20 telas, dois temas, duas larguras), na CI
- [x] Imagens de produção sem falha alta ou crítica com correção disponível
- [x] `SEGURANCA.md` e `ARQUITETURA.md` em dia; `.\age.ps1 check` verifica tudo

Defeitos antigos achados no caminho e corrigidos, cada um no seu commit:
reuso de refresh token detectado e não punido, PDF que não contava no
tamanho do histórico, proposta remarcada duas vezes que andava três horas,
a busca repetida por proposta nova, e o formulário que abria com o
foco no botão de fechar.

## Integração com o Pomodoro

Branches `integracao/pomodoro`, `integracao/pomodoro-ajustes` e `integracao/contrato-pomodoro`. O contrato e as regras estão em
[ARQUITETURA.md §7.4](ARQUITETURA.md).

- [x] Token do Pomodoro em Configurações > Conexões: criar, ver o último uso, revogar
- [x] As três rotas do contrato, no core-api e numa porta própria do BFF
- [x] Sessão de estudo e o evento dela como um item só
- [x] Tempo de foco em tabela própria, usado na recalibração sem contar em dobro
- [x] Tempo focado na sessão, na tarefa e no Relatório
- [x] Focos na exportação e na exclusão da conta
- [x] Plano de estudo aprovado pela conversa cria assunto, tópicos e sessões
      ligadas aos eventos, e o desfazer leva junto o que não aconteceu
- [x] O tempo real corrige o próximo plano do assunto (`calibrated_min` era
      gravado e ninguém lia)
- [x] `.\age.ps1 convert-study`: planos antigos que podem virar sessão
- [x] Tarefa atrasada vem junto quando o período tem o dia de hoje
- [x] Conexões com o endereço para colar, três passos e o estado à vista
- [x] `infra/e2e-pomodoro.sh`: da conversa ao Relatório, por HTTPS
- [x] Mover pela conversa para mais de um dia de distância não apaga mais
      descrição, local e cor do evento
- [x] `conta_id`, dia inteiro, prazo sem hora e `DELETE /focos/{uuid}`
- [x] O foco conta no dia em que começou, com o primeiro dia do Relatório inteiro
- [x] `docs/pomodoro-contrato-v1.json`, comparado com o código pelos testes
- [x] `infra/e2e-pomodoro.sh ligar`: ambiente fictício para o aplicativo real
- [x] `0017` e `0018` ensaiadas numa cópia restaurada do backup de 22/12/2026:
      as 38 tabelas de dados com as mesmas linhas e o mesmo conteúdo
- [x] `pending_sessions` recebe o instante do service: com o `now()` do Postgres,
      `test_a_api_responde_como_antes` falhava desde 23/12/2026
- [x] O mesmo teste venceria em 12/01/2027 por três módulos fora do relógio parado
- [ ] A acessibilidade acusa, às vezes, papéis de tabela no mês e na semana: a
      grade os tira quando nós a redesenhamos, e a biblioteca parece se redesenhar
      depois. Muda de tela a cada rodada; apareceu com a máquina lenta
- [x] Desenvolvimento no projeto `age-dev` e testes no `age-smoke`: antes, os dois
      gravavam no banco da produção
- [x] Sair da conversa no meio da resposta e voltar: a tela religa no turno, com
      os passos e o texto. Antes mostrava só a pergunta (`pending_turn_id`)

- [x] Compromisso que se repete aparece em todas as datas (§5.5.1): a regra era
      guardada e a aula só aparecia na primeira semana
- [x] Grade da faculdade por foto ou PDF, numa proposta só
- [x] Provas: matéria, data, peso, e qual estudar primeiro (§5.11)
- [x] Lembrete antes do compromisso, por aparelho, desligado por padrão (§5.12)
- [x] `core-worker`: o `core-api` sem HTTP, para lembrete e Google
- [x] Google Agenda: conectar, ler, espelhar numa agenda "Age", desconectar (§3.2.5)
- [ ] Google Agenda com uma conta de verdade: criar o projeto no Google Cloud e
      responder às dúvidas da etapa 0 (`docs/plano-google-agenda.md`)

As migrations `0017` a `0021` são aplicadas pelo `.\age.ps1 prod` ao subir. Faça
um `.\age.ps1 backup` antes.

---

## Pontos de parada seguros

- **Após M2** (~mês 4): agenda por conversa, Google conectado. Já se usa todo dia.
- **Após M3** (~mês 6): + planejamento de estudo. Onde eu pararia para uso pessoal.
- **Após M4** (~mês 8): + tarefas. O escopo completo do que foi descrito.
- **Após M5** (~mês 10): + rotinas, relatório e privacidade. Backend completo.
- **Após M6** (~mês 11): + interface. O produto inteiro, pelo navegador.
