# Plano: integração com o Google Agenda

Escrito em 24/12/2026 e implementado em 25/12/2026, etapas 1 a 4, com as três
opções recomendadas na seção 16. O que vale hoje está em `ARQUITETURA.md` §3.2.5.
**A etapa 0 não foi feita**: exige uma conta do Google. As seis dúvidas dela
continuam abertas, e o código foi testado contra um Google de mentira
(`services/core-api/tests/google_falso.py`), escrito a partir da documentação.

## 1. O que a pessoa vai ter

1. Conectar a conta do Google em Configurações e escolher quais agendas o Age lê.
2. Ver os compromissos do Google na agenda do Age. Eles contam como horário
   ocupado quando o Age procura espaço para estudo, tarefa ou rotina.
3. Ver no Google, dentro de uma agenda separada chamada **Age**, tudo o que está
   confirmado no Age. Aparece também no celular.
4. Mover ou apagar um bloco da agenda "Age" pelo Google e o Age acompanhar.
5. Desconectar quando quiser, com as credenciais e as cópias apagadas na hora.

Fica de fora: editar, aceitar ou recusar compromissos das agendas pessoais do
Google, convidar pessoas, Google Tasks, Meet e login com Google.

## 2. A decisão central

**O Age continua dono do que cria. O Google recebe uma cópia, numa agenda só dele.**

| | A. Gravar direto no Google | B. Espelhar na agenda "Age" (escolhida) |
|---|---|---|
| Dono dos blocos do Age | Google | Age (`local_events`) |
| Permissão de escrita | todas as agendas da pessoa | só agendas criadas pelo Age |
| Google fora do ar | não dá para aprovar proposta | aprova, e a cópia vai depois |
| Estudo, rotina, Pomodoro e desfazer | consultas a `local_events` precisam mudar | continuam como estão |
| Pior erro possível | estragar um compromisso pessoal | estragar a agenda "Age", que se refaz |

Hoje aprovação, desfazer, sessões de estudo, rotinas e Pomodoro dependem de
`local_events`. A opção A mexeria em todos e poria chamadas de rede dentro da
transação que aprova o plano.

Isto muda dois pontos da `ARQUITETURA.md`, que precisam ser atualizados junto:

- §3.2.1: o modo "só externo" sai. Ficam "só Age" e "Age + Google".
- §9.2: os escopos `calendar.events` e `calendar.readonly` dão lugar aos da seção 4.

## 3. Quem pode usar: o tipo do projeto no Google

| Tipo no Google Cloud | Quem conecta | Limites |
|---|---|---|
| **Pessoal** (recomendado para começar) | só a conta que criou o projeto | sem verificação, sem tela de aviso e sem prazo de 7 dias. A escolha é definitiva para aquele projeto |
| Externo, em teste | até 100 contas cadastradas à mão | a conexão cai a cada 7 dias |
| Externo, em produção, sem verificação | até 100 contas na vida do projeto | tela "app não verificado" |
| Externo, verificado | qualquer pessoa | domínio próprio, página inicial, política de privacidade, vídeo e justificativa. O Google fala em até 10 dias numa página e em vários meses em outra |

O código é o mesmo nos quatro casos. Abrir para outras pessoas depois é criar
outro projeto no Google e trocar o ID e o segredo no `.env`; quem já conectou
precisa conectar de novo.

**Custo:** zero no uso previsto. A camada padrão é gratuita e não pede cartão. A
cobrança de abril de 2027 vale só para quem optar pela camada paga. Limites: 600
pedidos por minuto por pessoa e 10.000 por projeto. Quatro agendas conferidas a
cada 5 minutos dão cerca de 1.150 pedidos por dia.

## 4. Permissões pedidas

| Escopo | Para quê | Quando |
|---|---|---|
| `calendar.calendarlist.readonly` | listar as agendas | ao conectar |
| `calendar.events.readonly` | ler os compromissos | ao conectar |
| `calendar.app.created` | criar a agenda "Age" e mexer só nela | ao ligar "Mostrar no Google" |

- A tela do Google deixa a pessoa desmarcar permissões. O Age confere o que veio
  de fato e desliga só a parte que faltou.
- Com `calendar.app.created`, o Age não consegue alterar as agendas pessoais, nem
  com defeito no código.
- As páginas públicas não dizem a classificação de cada escopo. O console do
  Google Cloud mostra; conferir na etapa 0. No tipo Pessoal isso não importa.

## 5. Conexão (OAuth)

```
Configurações -> core-api  POST .../connect/google/start
                 gera state (e PKCE), guarda no Redis por 10 min, preso à conta
navegador     -> Google    pessoa escolhe a conta e autoriza
Google        -> web       GET /oauth/callback/google?code&state
web           -> core-api  POST .../connect/google/complete
                 confere e queima o state, troca o code, cifra e grava
```

- `state` de uso único, conferido contra a conta logada. Impede ligar a conta do
  Google de outra pessoa.
- `access_type=offline` e `prompt=consent`, para receber o token de renovação.
- Token cifrado com `oauth_context`, que já existe e já entra na troca da
  `MASTER_KEY`. Nunca volta pela API nem aparece em log.
- Endereços do Google fixos no código, sem seguir redirecionamento.
- PKCE: o servidor do Google anuncia suporte, mas a documentação só o descreve
  para aplicativos instalados. Usar se a etapa 0 confirmar; `state` e o segredo
  do cliente são obrigatórios de qualquer jeito.
- `invalid_grant` ao renovar: a conexão vira `expired`, a tela pede para
  reconectar e os compromissos já lidos continuam ocupando o horário.

**Endereço de retorno.** O Google exige HTTPS e domínio público, com exceção para
`localhost`. A produção local usa `https://age.localhost`, que provavelmente é
recusado. Saída: registrar `http://localhost/oauth/callback/google` e fazer o
Caddy repassar esse único caminho para `https://age.localhost`. Num servidor com
domínio, registra-se o endereço real.

Variáveis novas: `GOOGLE_CLIENT_ID` e `GOOGLE_CLIENT_SECRET`, só no `core-api` e no
processo de sincronização. Vazias, o botão de conectar não aparece.

## 6. Ler do Google

**Onde roda.** Num processo novo, `core-worker`, com a imagem do `core-api`, fila
própria e as redes `banco`, `fila` e `saida_core`. Não pode ser o `ai-worker`: ele
não grava no schema `core`, e é ele que lê páginas da internet e arquivos. O token
do Google fica fora do alcance dele.

**Quando.** A cada 5 minutos (com variação aleatória), ao abrir a agenda se a
última leitura tem mais de 1 minuto, e no botão "Atualizar agora".

**Como.**

- Primeira leitura: de 90 dias atrás a 12 meses à frente, com `singleEvents=true`.
  O Google entrega as repetições já abertas, e o Age não interpreta regra nenhuma.
- Depois: só as mudanças, com o `syncToken`, guardado como cursor opaco.
- Toda semana, e quando o Google responder 410: leitura completa. Ela também faz a
  janela andar. O que sumiu só é apagado depois de a última página chegar.
- Fora da janela lida, a tela diz que o período não foi carregado. Nunca mostra
  como livre.
- Uma trava por agenda, para duas leituras não se cruzarem.
- 403 de limite, 429 e 5xx: espera crescente com teto. 401: renova uma vez.

**O que conta como ocupado.**

| No Google | No Age |
|---|---|
| Compromisso normal, tempo de foco, fora do escritório | ocupa |
| Convite sem resposta ou "talvez" | ocupa |
| Convite recusado, cancelado | não aparece |
| Marcado como "Disponível" | aparece, sem ocupar |
| Aniversário, local de trabalho | não ocupa |
| Dia inteiro | ocupa o dia só se estiver marcado como "Ocupado" |

**O que é guardado:** título, horário, local, se ocupa, tipo, se tem convidados, se
a pessoa é a organizadora, a resposta dela e o link. **Não** são pedidos ao Google:
descrição, e-mail de convidado, anexo e link de reunião.

## 7. Enviar para o Google

- Vai só o que está **confirmado**. Proposta nunca sai do Age.
- O primeiro envio cria a agenda "Age" e leva os compromissos de hoje em diante.
- Uma tabela nova, `calendar_mirrors`, liga cada `local_event` ao evento do Google e
  guarda a última versão enviada. Se a versão local é outra, falta enviar.
  `local_events.version` já sobe em todos os pontos que gravam, então aprovação,
  arrasto, edição e desfazer funcionam sem código novo em cada um.
- O envio roda depois de gravar no banco. A varredura periódica pega o que falhou.
- O id do evento no Google sai do id do Age (`age` + 32 dígitos hexadecimais, dentro
  das regras deles). Repetir o envio dá 409 em vez de criar um segundo. O Google não
  garante detectar toda colisão, então o 409 é seguido de uma leitura.
- Atualizar e apagar levam `If-Match`. Um 412 significa que alguém mexeu lá: o Age
  lê antes de decidir.
- Sem convidados e com `sendUpdates=none`: nenhum e-mail sai para ninguém.

## 8. Trazer de volta o que mudou na agenda "Age"

| O que aconteceu no Google | O que o Age faz |
|---|---|
| Bloco movido ou renomeado | aplica, e a sessão de estudo acompanha |
| Bloco apagado | apaga no Age, com desfazer |
| Mudou nos dois lados | vale a do Google; o Age avisa e guarda a anterior |
| Evento criado à mão ali | aparece como externo, só leitura |
| Agenda "Age" apagada inteira | **não** apaga nada: pausa e pergunta |
| Muitos blocos sumidos de uma vez | pausa e pergunta |

Aplicar sem proposta respeita a regra do produto: quem mexeu foi a pessoa. O
`etag` da última escrita evita o eco, em que o Age leria a própria mudança.

## 9. O assistente e os dados do Google

Um convite pode ser escrito por qualquer pessoa, e o título chega ao modelo.

- **Títulos desligados por padrão.** O assistente vê só "ocupado das 14h às 15h".
  A pessoa liga por agenda, numa tela que diz para qual provedor o texto vai.
- Motivo: a política do Google só permite repassar esses dados com consentimento, e
  proíbe usá-los para treinar modelos gerais. **Conferir os termos do provedor de
  LLM configurado antes de permitir ligar.** Isso ainda não foi verificado.
- Turno que recebeu título de compromisso **organizado por outra pessoa** é tratado
  como o que leu web ou PDF: só propõe, e o "pode" pela conversa não aplica.
- O assistente nunca propõe mover nem apagar compromisso externo.

## 10. O que já existe e o que precisa mudar

**Pronto:** porta `CalendarProvider`, cursor opaco, suíte de contrato, tabelas de
conexão, seleção, sincronização e sombra com RLS, leitura unificada e cifra.

**A corrigir antes de ligar.** As tabelas externas estão sempre vazias hoje, então
nada disso afeta alguém agora:

1. `events_shadow` é única por conexão + id do evento, mas o id do Google só é
   único **por agenda**. O mesmo compromisso em duas agendas se sobrescreveria.
2. Buscar, vincular e mudar flexibilidade usam o id do Google sozinho. Passar a usar
   o `id` da própria linha.
3. "Não enviar títulos" esconde o título também **da pessoa** na tela. Separar a
   leitura da tela da leitura do modelo.
4. A rota interna `resolve-events` devolve o título sem olhar essa opção.
5. `send_titles_to_llm` nasce ligado. Inverter.
6. `ai_worker` pode ler as credenciais cifradas. Tirar o acesso, como já foi feito
   com o token do Pomodoro, e o mesmo para sombra e estado de sincronização.
7. Faltam na sombra: se ocupa, tipo, resposta, se é organizadora e link.
8. Todo dia inteiro é ignorado no cálculo de ocupação. Seguir a tabela da seção 6.
9. Falta impedir a mesma conta do Google conectada duas vezes.
10. A ordem de varredura entre contas precisa de uma tabela sem conteúdo
    (conexão, conta, próxima execução) com política própria: o RLS, com razão, não
    deixa o processo listar as conexões de todos.

**Arquivos novos:** `adapters/calendar/google.py`, `services/conexoes.py`,
`services/sincronizacao.py`, `services/espelho.py`, `repositories/conexoes.py`,
`api/conexoes.py`, migração `0019`, rota `app/oauth/callback/google` e
`components/settings/agendas-externas.tsx`.

**Rotas** (todas entram em `test_autorizacao.py`):

```
POST   /api/v1/calendar/connect/google/start
POST   /api/v1/calendar/connect/google/complete
GET    /api/v1/calendar/connections
DELETE /api/v1/calendar/connections/{id}
PATCH  /api/v1/calendar/selections/{id}      ler, enviar títulos
POST   /api/v1/calendar/connections/{id}/sync
PUT    /api/v1/calendar/connections/{id}/mirror   liga e desliga a agenda "Age"
```

## 11. Telas

- **Configurações, "Google Agenda":** conta ligada, última leitura, lista de agendas
  com "Mostrar no Age" e "Deixar o assistente ver os títulos", "Mostrar o Age no
  Google", "Atualizar agora" e "Desconectar".
- **Antes de sair para o Google:** o que será lido, o que não será e para onde vai.
- **Agenda:** compromisso do Google usa as formas atuais. O balão diz "Do Google
  Agenda, pessoal", com link para abrir lá. Não arrasta. Nada de amarelo.
- **Primeira leitura:** parede fechada até terminar.
- **Erro:** faixa com o motivo e uma ação. "O Age perdeu o acesso ao Google. Os
  compromissos abaixo são de ontem às 18h. Reconectar."
- **Primeiros passos:** botão real no passo da agenda, que continua opcional.

## 12. Desconectar, exportar e excluir a conta

- Desconectar revoga o acesso no Google e apaga token, cópias e vínculos na mesma
  operação. Se o Google não responder, apaga aqui do mesmo jeito e diz onde revogar.
- A pessoa escolhe se a agenda "Age" fica ou sai do Google. O padrão é ficar.
- Revogar vale para o projeto inteiro no Google: derruba também um ambiente de
  desenvolvimento que use o mesmo projeto. Usar projetos separados.
- Encerrar a conta desconecta na hora, sem esperar os 30 dias.
- A exportação passa a incluir conexões (sem token) e compromissos lidos.

## 13. Etapas

Cada uma termina em algo que funciona, e dá para parar em qualquer uma.

| Etapa | Entrega | Pronta quando |
|---|---|---|
| **0. Prova rápida** | script descartável com uma conta de teste | as dúvidas abaixo têm resposta |
| **1. Preparar o terreno** | migração `0019`, correções da seção 10, `core-worker` | tudo passa e nada muda na tela |
| **2. Conectar e ler** | OAuth, sincronização, telas, desconectar | um compromisso criado no Google aparece no Age e bloqueia o horário |
| **3. Enviar** | agenda "Age" no Google | aprovar uma proposta faz o bloco aparecer no celular |
| **4. Trazer de volta** | mudanças feitas no Google | arrastar no Google move no Age, e a sessão de estudo junto |
| **5. Aviso instantâneo** (opcional) | webhook | só com servidor público; sem ele, a leitura periódica basta |

A etapa 2 já resolve o principal: o Age parar de marcar estudo em cima de
compromisso que está no Google.

**Dúvidas da etapa 0**, que a documentação não responde:

1. O tipo Pessoal aceita cliente web e estes três escopos?
2. `http://localhost/oauth/callback/google` é aceito? E `https://age.localhost`?
3. PKCE funciona junto com o segredo do cliente?
4. O `syncToken` respeita a janela da primeira leitura, e até onde vai uma
   repetição sem fim?
5. `calendar.app.created` cobre criar, editar, ler mudanças e apagar?
6. Reusar o id de um evento apagado dá 409? O desfazer depende disso.

**Etapa 5.** O Google exige HTTPS com certificado válido, então não funciona na
máquina local. O aviso vem sem conteúdo, vence em 7 dias por padrão, não se renova
sozinho e pode se perder. A leitura periódica continua mesmo com ele.

## 14. Testes

- `GoogleCalendar` passa na suíte de contrato que já existe, contra um Google falso.
- Google falso também no smoke. A CI nunca chama o verdadeiro nem usa conta real.
- **Leitura:** página que falha no meio não apaga nada; 410; duas leituras juntas;
  mesmo compromisso em duas agendas; horário de verão; dia inteiro.
- **Envio:** resposta perdida não duplica; 412; Google fora do ar não impede aprovar;
  desfazer.
- **Volta:** sem eco; agenda apagada não apaga o Age.
- **Segurança:** `state` de outra conta, repetido ou vencido; conta A não vê, não
  sincroniza e não desconecta a de B; token fora de log e resposta; `ai_worker` sem
  acesso; título escondido não chega ao modelo por nenhuma rota; convite com
  instrução maliciosa só gera proposta.
- `test_infra.py`: o `core-worker` só alcança banco, fila e internet.
- Antes de usar de verdade: backup, conta de teste do Google e só depois a pessoal.

## 15. Riscos

| Risco | Como fica contido |
|---|---|
| Apagar em massa por erro de leitura | só apaga com leitura completa; sumiço grande pausa e pergunta |
| Laço de cópias entre os dois lados | `etag` e versão enviada; teste próprio |
| Horário ocupado aparecendo como livre | aviso de leitura velha; período não lido fica fechado |
| Título de compromisso indo para o LLM | desligado por padrão, por agenda |
| O Google mudar regra ou preço | o Age funciona inteiro sem a conexão |

## 16. Decisões pendentes

1. **Quem vai usar:** só a pessoa dona do projeto (Pessoal) ou mais gente (Externo)?
   Recomendado: Pessoal.
2. **Escrita:** agenda "Age" separada ou direto na agenda principal? Recomendado:
   separada.
3. **Títulos para o assistente:** desligados ou ligados por padrão? Recomendado:
   desligados.

## Fontes

Consultadas em 24/12/2026.

- [Novidades da API](https://developers.google.com/workspace/calendar/release-notes),
  [cotas](https://developers.google.com/workspace/calendar/api/guides/quota) e
  [preços](https://developers.google.com/workspace/guides/quota-pricing)
- [Escopos](https://developers.google.com/workspace/calendar/api/auth)
- [Tipos de público, inclusive Pessoal](https://support.google.com/cloud/answer/15549945)
- [OAuth para servidor web](https://developers.google.com/identity/protocols/oauth2/web-server),
  [validade dos tokens](https://developers.google.com/identity/protocols/oauth2) e
  [permissões parciais](https://developers.google.com/identity/protocols/oauth2/resources/granular-permissions)
- [Verificação](https://developers.google.com/identity/protocols/oauth2/production-readiness/sensitive-scope-verification)
- [Sincronização](https://developers.google.com/workspace/calendar/api/guides/sync),
  [notificações](https://developers.google.com/workspace/calendar/api/guides/push),
  [erros](https://developers.google.com/workspace/calendar/api/guides/errors) e
  [ETag](https://developers.google.com/workspace/calendar/api/guides/version-resources)
- [Eventos](https://developers.google.com/workspace/calendar/api/v3/reference/events) e
  [repetições](https://developers.google.com/workspace/calendar/api/guides/recurringevents)
- [Política de dados do Workspace](https://developers.google.com/workspace/workspace-api-user-data-developer-policy)
