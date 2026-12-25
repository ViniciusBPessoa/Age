# Como subir e encerrar o Age

Tutorial de terminal, do zero ao app aberto e de volta ao desligado.
Tudo roda em Docker: você não precisa de Python nem de Node instalados.

Abra o **PowerShell** na raiz do projeto:

```powershell
cd caminho\para\Age
```

Todos os comandos abaixo partem daí. O `.\` na frente é obrigatório no
PowerShell — sem ele o Windows não executa script da pasta atual.

---

## Subir

### Para usar e testar (recomendado)

```powershell
.\age.ps1 prod
```

Abre em **https://age.localhost**. Esse é o modo que você quer no dia a
dia:

- serve o front já compilado, com 516 KB de JavaScript em vez dos 9,3 MB
  do modo de desenvolvimento (foi o que resolveu a demora de 3 a 4
  segundos para abrir cada tela);
- passa por HTTPS (Caddy), com cookies `Secure`;
- não abre o banco, o Redis nem a API para a máquina: só as portas 80 e
  443 do Caddy.

O `prod` aplica as migrations pendentes. Para subir a versão nova sem
tocar no banco, use `.\age.ps1 prod -SemMigrar` (só serve se não houver
migration pendente).

O primeiro `prod` depois de mexer no código leva ~1 minuto, porque
recompila o front. Depois é rápido.

**Da primeira vez**, o navegador avisa que o certificado não é
confiável: ele vem de uma autoridade criada pelo próprio Caddy na sua
máquina. Para confiar nela uma vez só:

```powershell
.\age.ps1 trust-cert
```

O Windows pergunta se você quer instalar o certificado; responda sim.
Feche e reabra o navegador. (O Firefox usa uma lista própria: importe o
certificado nas configurações dele.)

> `age.localhost` funciona no Chrome, no Edge e no Firefox sem mexer em
> nada. Ferramentas de linha de comando (Python, PowerShell) não resolvem
> `*.localhost` no Windows; o `curl` resolve.

**Num servidor com domínio**, coloque no `.env`:

```
AGE_DOMAIN=age.seudominio.com
AGE_TLS=voce@seudominio.com
```

O Caddy tira o certificado do Let's Encrypt sozinho. O DNS precisa
apontar para a máquina e as portas 80 e 443 precisam estar abertas.
Para o "esqueci a senha" mandar e-mail de verdade, preencha também as
variáveis `SMTP_*` (ver `.env.example`).

### Conectar o Pomodoro

1. `.\age.ps1 trust-cert`, se ainda não rodou: o aplicativo confere o
   certificado pela lista do Windows.
2. No Age, em **Configurações**, seção **Conexões**, siga os três passos da
   tela: colar o endereço (`https://age.localhost`, sem mais nada), criar o
   token e colar o token. Ele aparece uma vez só.

O aplicativo acha `age.localhost` sozinho. Outro programa do Windows pode
não achar; nesse caso, num PowerShell **como administrador**, uma vez:

```powershell
Add-Content "$env:SystemRoot\System32\drivers\etc\hosts" "`r`n127.0.0.1 age.localhost"
```

Para desligar, **Revogar acesso** no mesmo lugar: vale na hora. Encerrar a
conta ou trocar a senha pelo link do e-mail também revoga.

### Google Agenda

O Age lê os compromissos do Google e, se você quiser, mostra lá o que está
aqui, numa agenda separada chamada "Age". Precisa de um projeto seu no Google
Cloud, gratuito, feito uma vez só:

1. Entre em <https://console.cloud.google.com> com a conta do Google que vai
   usar, e crie um projeto. O nome aparece na tela de permissão.
2. **APIs e serviços > Biblioteca**: ative a **Google Calendar API**.
3. **Tela de permissão OAuth** (Google Auth Platform): preencha nome e e-mail.
   Em **Público-alvo**, escolha **Pessoal**, se aparecer: só a sua conta
   conecta, sem verificação. Com **Externo** em teste, cadastre os e-mails de
   quem vai usar; a conexão cai a cada 7 dias e o Age pede para reconectar.
4. **Clientes > Criar cliente > Aplicativo da Web**. Em **URIs de
   redirecionamento autorizados**, ponha o endereço pelo qual você abre o Age,
   seguido de `/oauth/callback/google`:
   - pelo túnel: `https://<seu-endereço>.ngrok-free.dev/oauth/callback/google`
   - no desenvolvimento: `http://localhost:3000/oauth/callback/google`

   O Google não deve aceitar `https://age.localhost`: conecte pelo endereço
   público. Depois de conectado, o Age funciona nos dois.
5. No `.env`, preencha `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` e
   `GOOGLE_REDIRECT_URI` (igual ao do passo 4, letra por letra) e suba de novo.
6. No Age, **Configurações > Google Agenda > Conectar o Google**. Marque as
   duas permissões na tela do Google.

A leitura roda a cada 5 minutos, com o Age no ar. O assistente não vê o título
dos compromissos do Google até você marcar, agenda por agenda. **Desconectar**
apaga daqui a credencial e o que foi lido.

### Lembretes

**Configurações > Lembretes > Ligar neste aparelho**, em cada aparelho que deve
avisar. Só funciona por https (ou `localhost`). No iPhone, antes adicione o Age
à Tela de Início e abra por lá. O computador que roda o Age precisa estar ligado.

### Planos de estudo antigos

Plano aprovado pela conversa antes desta versão entrou só como evento. Para
ver quais podem virar sessão de estudo, sem gravar nada:

```powershell
.\age.ps1 convert-study
```

Para converter um deles, com backup antes:
`.\age.ps1 convert-study gravar <id do plano>`. O que ficou em dúvida
continua como evento.

### Para mexer no código

```powershell
.\age.ps1 up
```

Abre em **http://localhost:3000** com hot-reload: salvar um arquivo
recarrega a tela. Mais lento para navegar, mas é o modo em que uma
alteração aparece sem rebuild.

Aqui os e-mails (o link de "esqueci a senha") não saem para a internet:
caem no Mailpit, em **http://localhost:8025**.

> **O banco daqui não é o de uso.** O desenvolvimento (projeto `age-dev`)
> começa vazio: crie uma conta nele. Os seus dados estão na produção
> (projeto `age`), e nada do `up` os alcança. Os dois podem ficar no ar ao
> mesmo tempo.

### Da primeira vez numa máquina nova

Só uma vez, antes do primeiro `up`:

```powershell
.\age.ps1 env
```

Gera o `.env` com segredos aleatórios. **Se você já tem `.env`, não rode
isto** — ele avisa e para, mas o aviso existe por um motivo: perder a
`MASTER_KEY` significa perder as credenciais salvas (sua chave da
DeepSeek, entre elas).

### Em outro computador

```powershell
git clone https://github.com/ViniciusBPessoa/Age.git
cd Age
```

Se o repositório virar privado, o jeito mais simples é o **GitHub
Desktop** (`File → Clone repository`), que cuida do login.

O `.env` **não vem no clone**, porque é segredo. Rode `.\age.ps1 env`
(`make env` no Linux e no Mac) e depois decida:

- **Banco novo:** não precisa mexer em mais nada.
- **Levar os seus dados:** faça `.\age.ps1 backup` aqui, leve o arquivo e
  copie do `.env` antigo a `MASTER_KEY` e a `BACKUP_PASSPHRASE` antes de
  restaurar. Com outra `MASTER_KEY` o Age sobe, mas não lê as chaves de
  API nem as conversas.

Antes de trocar de máquina, `Push origin`; ao chegar na outra,
`Pull origin`. Commit que não subiu não existe no outro computador.

---

## Conferir se está no ar

```powershell
.\age.ps1 ps -Prod    # produção
.\age.ps1 ps          # desenvolvimento
```

Com tudo de pé você vê estes serviços em `running`:

| serviço | o que é | `up` (dev) | `prod` |
|---|---|---|---|
| `caddy` | HTTPS na frente de tudo | não sobe | portas 80 e 443 |
| `web` | a interface | porta 3000 | só por dentro |
| `core-api` | a API | porta 8000 (docs em /docs) | só por dentro, sem /docs |
| `ai-worker` | quem conversa com o modelo | — | — |
| `ai-worker-api` | as rotas internas do worker | — | — |
| `migrate-core`, `migrate-ai` | aplicam as migrations e terminam | só no `migrate` | só no `migrate` |
| `postgres` | o banco | porta 5432 | só por dentro |
| `redis` | fila e cache | — | — |
| `mailpit` | caixa de e-mail falsa | porta 8025 | não sobe |

No modo `up`, as portas só respondem nesta máquina (`127.0.0.1`): outro
aparelho da mesma rede não alcança o banco nem a API.

Algo estranho na tela? Veja o que os serviços estão dizendo:

```powershell
.\age.ps1 logs -Prod  # sem -Prod, os do desenvolvimento
```

Sai com `Ctrl+C` — isso para de **acompanhar** os logs, não para os
serviços.

---

## Encerrar

```powershell
.\age.ps1 down -Prod  # a produção
.\age.ps1 down        # o desenvolvimento
```

Para os containers e **mantém seus dados**: tarefas, eventos, conversas e a
chave da DeepSeek continuam lá. No próximo `prod` (ou `up`) tudo volta como
estava.

É este o comando para o fim do dia.

### Encerrar também o Docker

`down` libera a RAM dos containers, mas o Docker Desktop continua
rodando. Para fechar ele junto: ícone da baleia na bandeja do Windows →
*Quit Docker Desktop*.

---

## Backup

```powershell
.\age.ps1 backup
```

Grava o banco da produção inteiro em `backups\age-<data>.dump.enc`, cifrado com a
`BACKUP_PASSPHRASE` do `.env`. Para conferir que um backup abre, sem
mexer nos dados de verdade, restaure num banco separado:

```powershell
.\age.ps1 restore backups\age-20261122-200912.dump.enc age_teste
```

Sem o nome do banco, ele restaura por cima do `age` (e pede
confirmação).

**Guarde duas coisas fora desta máquina**, num gerenciador de senhas:

- a `BACKUP_PASSPHRASE`: sem ela o arquivo de backup não abre;
- a `MASTER_KEY`: as conversas e os anexos estão cifrados com ela.
  Um backup restaurado sem a `MASTER_KEY` certa mostra
  "[conteúdo ilegível]" no lugar de cada mensagem.

### Trocar a MASTER_KEY

Faça se desconfiar que ela vazou. Nada se perde, e o Age pode ficar no ar:

1. No `.env`, copie a chave atual para `MASTER_KEY_PREVIOUS` e ponha uma
   nova, de 32 caracteres ou mais, em `MASTER_KEY`.
2. Suba de novo: `.\age.ps1 prod`. A partir daqui o Age lê com
   as duas e grava com a nova.
3. Rode `.\age.ps1 rotate-key`, que age na produção. Ele
   faz um backup, regrava tudo e mostra a contagem por tabela. Se for
   interrompido, rode de novo: continua de onde parou.
4. Quando ele disser "Tudo na chave atual", apague o valor de
   `MASTER_KEY_PREVIOUS` e suba de novo.

Para só contar, sem gravar: `.\age.ps1 rotate-key conferir`.

O desenvolvimento usa o mesmo `.env`: depois da troca, as chaves de API e as
conversas de teste salvas nele deixam de abrir. Rode `.\age.ps1 reset`.

Guarde a chave antiga enquanto existir backup feito com ela: o backup
não é regravado.

---

## Apagar o desenvolvimento e recomeçar

```powershell
.\age.ps1 reset
```

**Apaga o banco e o Redis do desenvolvimento.** Ele pede confirmação (`y`)
antes. Depois, suba de novo com `.\age.ps1 up`.

A produção não é tocada, e `reset -Prod` é recusado. Só o `restore` sem nome
de banco troca os seus dados, e ele pede confirmação.

---

## Quando algo não sobe

| Sintoma | O que fazer |
|---|---|
| `.env não existe` | `.\age.ps1 env` |
| "Build falhou (provavelmente rede)" | Ele sobe com as imagens já construídas. Para reconstruir de verdade depois: `.\age.ps1 rebuild` |
| Porta 80 ou 443 ocupada no `prod` | Outro programa (IIS, Skype antigo, outro proxy) está nela. Feche-o, ou rode `up` |
| Navegador diz "conexão não é particular" em age.localhost | `.\age.ps1 trust-cert` e reabra o navegador |
| Mudei o código e a tela não mudou | No modo `prod` o front é um build: `.\age.ps1 prod` de novo. No modo `up`, reinicie o container do web (e o `ai-worker`, se mexeu nele) |
| "Pedido recusado: ele não veio de uma página do Age" | Um script fez POST sem o cabeçalho `Origin`. Mande `Origin: <endereço do Age>`, como o navegador faz |
| `core-api não ficou pronto` | `.\age.ps1 logs` (`-Prod` na produção) e olhe as linhas do `core-api` |

---

## A lista inteira

```powershell
.\age.ps1 help
```

Cada comando mostra na tela o projeto em que age:

- **Produção (`age`), sempre:** `prod`, `trust-cert`, `backup`, `restore`,
  `rotate-key` e `convert-study`.
- **Desenvolvimento (`age-dev`), sempre:** `up`, `rebuild`, `migration`,
  `lint`, `fmt`, `gen-types` e `reset`.
- **Desenvolvimento, ou produção com `-Prod`:** `down`, `ps`, `logs`,
  `migrate`, `shell-db` e `shell-redis`.
- **Testes (`age-smoke`), sempre:** `smoke`, `test`, `check` e
  `acessibilidade`. Não precisam de nada no ar: criam um ambiente próprio e o
  apagam no fim, mesmo se falharem. A primeira vez demora, porque constrói as
  imagens. Se faltar luz no meio, `bash infra/em-smoke.sh apagar` limpa.

No Linux ou no Mac os comandos do dia a dia existem no `make` (`make up`,
`make down`), com `PROD=1` no lugar de `-Prod`. Os de cuidar da produção
(`prod`, `backup` e companhia) só existem no `age.ps1`.
