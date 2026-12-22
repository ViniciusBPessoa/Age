# Age — comandos de desenvolvimento no Windows
#
# O Makefile é a referência (ARQUITETURA.md §11.4), mas `make` não vem no
# Windows nem no Git Bash. Este script expõe os mesmos comandos.
#
#   .\age.ps1 up        sobe tudo e migra
#   .\age.ps1 smoke     valida a integridade
#   .\age.ps1 help      lista tudo

[CmdletBinding()]
param(
    [Parameter(Position = 0)]
    [string]$Command = "help",

    [Parameter(Position = 1, ValueFromRemainingArguments = $true)]
    [string[]]$Rest,

    # Usado pelo `prod` ao chamar `migrate`: aponta para o compose de
    # produção em vez do de dev.
    [switch]$Prod,

    # `prod -SemMigrar`: sobe a versão nova sem tocar no banco. Só serve
    # se não houver migration pendente.
    [switch]$SemMigrar
)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

# --env-file: o .env está na raiz e o compose em infra/ — o Docker só
# carrega .env automaticamente do diretório do arquivo compose.
$Compose = @(
    "compose", "-f", "infra/docker-compose.yml", "--env-file", ".env"
)

# Produção: arquivo independente, nunca somado ao de dev (ver o
# cabeçalho de infra/docker-compose.prod.yml).
$ComposeProd = @(
    "compose", "-f", "infra/docker-compose.prod.yml", "--env-file", ".env"
)
if ($Prod) { $Compose = $ComposeProd }

function Get-EnvValue {
    # Lê uma variável do .env sem carregar o arquivo inteiro no ambiente.
    param([string]$Name, [string]$Default)
    $linha = Get-Content ".env" -ErrorAction SilentlyContinue |
        Where-Object { $_ -match "^\s*$Name=(.*)$" } |
        Select-Object -Last 1
    if ($linha -and $Matches[1].Trim()) { return $Matches[1].Trim() }
    return $Default
}

function Invoke-Compose {
    # `$Args` é variável automática do PowerShell: usar esse nome como
    # parâmetro faz o splat chegar vazio no binário. Daí `ComposeArgs`.
    param([string[]]$ComposeArgs)
    # `Continue` durante a chamada: o compose (e o alembic por baixo
    # dele) escrevem progresso normal em stderr, e com o `Stop` do
    # script o PowerShell promoveria isso a exceção mesmo com exit 0.
    # Quem decide o sucesso é o exit code, conferido logo abaixo.
    $anterior = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        # `2>&1 | Out-String` em vez de deixar o stderr solto: o
        # PowerShell o pinta de vermelho com um bloco de NativeCommand-
        # Error por linha, o que faz progresso normal do alembic e do
        # compose parecer falha. Aqui vira texto comum, e o veredito
        # continua sendo o exit code.
        & docker @Compose @ComposeArgs 2>&1 | ForEach-Object {
            # `$_.Exception.Message` e não `$_.ToString()`: num
            # ErrorRecord vindo de stderr nativo o ToString() às vezes
            # devolve o nome da classe em vez da linha original. Sem
            # operador ternário, que não existe no PowerShell 5.1.
            if ($_ -is [System.Management.Automation.ErrorRecord]) {
                Write-Host $_.Exception.Message
            }
            else { Write-Host $_ }
        }
    }
    finally { $ErrorActionPreference = $anterior }
    if ($LASTEXITCODE -ne 0) { throw "docker compose falhou (exit $LASTEXITCODE)" }
}

function Get-GitBash {
    # `bash` no PATH do Windows resolve para o stub do WSL, que não tem
    # bash instalado. O que queremos é o do Git for Windows.
    $candidates = @(
        "$env:ProgramFiles\Git\bin\bash.exe",
        "${env:ProgramFiles(x86)}\Git\bin\bash.exe",
        "$env:LOCALAPPDATA\Programs\Git\bin\bash.exe"
    )
    foreach ($c in $candidates) { if (Test-Path $c) { return $c } }
    return $null
}

function Assert-Env {
    if (-not (Test-Path ".env")) {
        Write-Host ".env não existe. Rode: .\age.ps1 env" -ForegroundColor Red
        exit 1
    }
}

function New-Secret {
    # 24 bytes em hex = 48 caracteres, acima do mínimo de 32 do config.
    $bytes = New-Object byte[] 24
    [System.Security.Cryptography.RandomNumberGenerator]::Fill($bytes)
    -join ($bytes | ForEach-Object { $_.ToString("x2") })
}

function Wait-CoreApi {
    param([int]$TimeoutSeconds = 150)
    Write-Host "aguardando core-api ficar pronto…" -NoNewline
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        $status = & docker @Compose ps core-api 2>$null
        if ($status -match "healthy") { Write-Host " ok"; return }
        Write-Host "." -NoNewline
        Start-Sleep -Seconds 3
    }
    Write-Host ""
    throw "core-api não ficou pronto em ${TimeoutSeconds}s. Veja: .\age.ps1 logs"
}

function Wait-Web {
    # O `depends_on` espera o core-api ficar healthy, mas em dev o
    # Next ainda compila a rota sob demanda depois disso. Abrir a
    # página nessa janela dá 503 em tela cheia
    # ("upstream_unavailable"), que parece defeito e é só pressa.
    # Então o `up` só devolve o controle quando o web responde.
    param([int]$TimeoutSeconds = 180)
    Write-Host "aguardando web compilar…" -NoNewline
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        try {
            $r = Invoke-WebRequest -Uri "http://localhost:3000/login" -UseBasicParsing -TimeoutSec 20 -ErrorAction Stop
            if ($r.StatusCode -ge 200 -and $r.StatusCode -lt 400) {
                Write-Host " ok"; return
            }
        } catch {}
        Write-Host "." -NoNewline
        Start-Sleep -Seconds 3
    }
    Write-Host ""
    Write-Host "web não respondeu em ${TimeoutSeconds}s — veja os logs" -ForegroundColor Yellow
}

switch ($Command.ToLower()) {

    "help" {
        Write-Host ""
        Write-Host "  Age — comandos" -ForegroundColor Cyan
        Write-Host ""
        $rows = @(
            @("env", "gera .env com segredos aleatórios"),
            @("up", "sobe os serviços e aplica as migrations"),
            @("prod", "produção com HTTPS (https://age.localhost)"),
            @("trust-cert", "confia na CA local do Caddy (uma vez)"),
            @("rebuild", "reconstrói as imagens do zero e sobe"),
            @("down", "para os serviços (mantém os dados)"),
            @("ps", "estado dos containers"),
            @("logs", "segue os logs dos três serviços"),
            @("smoke", "valida a integridade do ambiente"),
            @("migrate", "aplica migrations dos dois schemas"),
            @("migration", 'cria migration: .\age.ps1 migration "descrição"'),
            @("test", "suíte completa"),
            @("check", "lint, tipos e testes dos três serviços"),
            @("lint", "ruff e mypy nos dois serviços + tsc no web"),
            @("fmt", "formata o código"),
            @("gen-types", "OpenAPI -> tipos TypeScript"),
            @("backup", "pg_dump cifrado em backups\"),
            @("rotate-key", "troca a MASTER_KEY (antes, leia COMO-RODAR.md)"),
            @("convert-study", "planos de estudo antigos viram sessão (só mostra)"),
            @("restore", 'restaura: .\age.ps1 restore <arquivo> [banco]'),
            @("shell-db", "abre psql"),
            @("shell-redis", "abre redis-cli"),
            @("reset", "APAGA os volumes e recomeça")
        )
        foreach ($r in $rows) {
            Write-Host ("    {0,-12} {1}" -f $r[0], $r[1])
        }
        Write-Host ""
    }

    "env" {
        if (Test-Path ".env") {
            Write-Host ".env já existe — apague antes se quiser regerar." -ForegroundColor Yellow
            exit 1
        }
        Copy-Item ".env.example" ".env"
        $keys = @(
            "POSTGRES_PASSWORD", "AGE_OWNER_PASSWORD", "CORE_API_DB_PASSWORD",
            "AI_WORKER_DB_PASSWORD", "REDIS_PASSWORD", "MASTER_KEY",
            "JWT_SIGNING_KEY", "SERVICE_JWT_SECRET", "BACKUP_PASSPHRASE"
        )
        $content = Get-Content ".env" -Raw
        foreach ($key in $keys) {
            $content = $content -replace "(?m)^$key=.*$", "$key=$(New-Secret)"
        }
        Set-Content ".env" $content -NoNewline -Encoding utf8
        Write-Host ".env gerado com segredos aleatórios." -ForegroundColor Green
        Write-Host "AVISO: perder MASTER_KEY = perder as credenciais salvas." -ForegroundColor Yellow
    }

    "up" {
        Assert-Env
        # O build resolve `python:3.12-slim` e `node:22-alpine` no
        # registry para conferir se há versão nova. Com a internet
        # oscilando isso estoura em 60s e derruba o `up` inteiro —
        # mesmo com as imagens já construídas aqui. Nesse caso sobe com
        # o que existe: é dev, e a alternativa é não trabalhar.
        try {
            # `--remove-orphans`: ao voltar do `prod`, tira o Caddy,
            # que ficaria segurando 80/443 sem ter para quem repassar.
            Invoke-Compose -ComposeArgs @("up", "-d", "--build", "--remove-orphans")
        }
        catch {
            $locais = & docker images --format "{{.Repository}}" |
                Where-Object { $_ -like "age-*" } |
                Select-Object -Unique
            if ($locais.Count -lt 4) {
                Write-Host ""
                Write-Host "O build falhou e nao ha imagens locais para usar." -ForegroundColor Red
                Write-Host "Parece rede: confira a conexao e rode de novo." -ForegroundColor Yellow
                throw
            }
            Write-Host ""
            Write-Host "Build falhou (provavelmente rede). Subindo com as imagens ja construidas." -ForegroundColor Yellow
            Write-Host "Para reconstruir depois: .\age.ps1 rebuild" -ForegroundColor Yellow
            Write-Host ""
            Invoke-Compose -ComposeArgs @("up", "-d", "--no-build")
        }
        Wait-CoreApi
        & $PSCommandPath migrate
        Wait-Web
        Write-Host ""
        Write-Host "  web       http://localhost:3000" -ForegroundColor Green
        Write-Host "  core-api  http://localhost:8000/docs" -ForegroundColor Green
        Write-Host ""
    }

    "prod" {
        # Producao de verdade: front compilado, HTTPS pelo Caddy, nenhuma
        # porta publicada alem de 80/443 e ENVIRONMENT=production (que
        # fecha /docs e liga o Secure do cookie de refresh).
        #
        # `infra/docker-compose.prod.yml` e independente do de dev: o
        # compose mescla listas de `ports` entre arquivos, entao um
        # override nao conseguiria tirar a 5432 nem a 8000.
        Assert-Env
        $script:Compose = $ComposeProd
        Write-Host "construindo as imagens de producao (leva ~1 min)..."
        # `--remove-orphans`: tira o `web-prod` do modo antigo (antes do
        # Caddy), que seguraria a porta 3000 sem motivo.
        Invoke-Compose -ComposeArgs @("up", "-d", "--build", "--remove-orphans")
        Wait-CoreApi
        if ($SemMigrar) {
            Write-Host "migrations NAO aplicadas (-SemMigrar)" -ForegroundColor Yellow
        }
        else { & $PSCommandPath migrate -Prod }
        $dominio = Get-EnvValue "AGE_DOMAIN" "age.localhost"
        Write-Host ""
        Write-Host "  aplicacao   https://$dominio" -ForegroundColor Green
        if ($dominio -like "*.localhost") {
            Write-Host "  certificado da CA local: rode .\age.ps1 trust-cert uma vez" -ForegroundColor Yellow
        }
        Write-Host ""
    }

    "trust-cert" {
        # A CA interna do Caddy (AGE_TLS=internal) e criada no primeiro
        # `prod`. Importar a raiz no repositorio do USUARIO, nao da
        # maquina: nao pede administrador, e afeta so esta conta.
        Assert-Env
        $script:Compose = $ComposeProd
        $destino = Join-Path $env:TEMP "age-caddy-root.crt"
        & docker @Compose cp "caddy:/data/caddy/pki/authorities/local/root.crt" $destino
        if ($LASTEXITCODE -ne 0) {
            Write-Host "nao achei a CA. O Caddy esta de pe? Rode .\age.ps1 prod antes." -ForegroundColor Red
            exit 1
        }
        Import-Certificate -FilePath $destino -CertStoreLocation Cert:\CurrentUser\Root | Out-Null
        Remove-Item $destino
        Write-Host "CA local do Age instalada. Feche e reabra o navegador." -ForegroundColor Green
        Write-Host "(Firefox usa repositorio proprio: importe o root.crt nas configuracoes dele.)"
    }

    "down" {
        Assert-Env
        # `--remove-orphans` tira o Caddy do `prod`: sem isso ele
        # ficaria de pe segurando 80/443 depois do down.
        Invoke-Compose -ComposeArgs @("down", "--remove-orphans")
    }

    "rebuild" {
        # Reconstrói de fato, consultando o registry. Use depois de um
        # `up` que caiu no modo offline, ou ao mudar dependência.
        Assert-Env
        Invoke-Compose -ComposeArgs @("build", "--pull")
        Invoke-Compose -ComposeArgs @("up", "-d")
        Wait-CoreApi
        & $PSCommandPath migrate
        Wait-Web
        Write-Host ""
        Write-Host "  web       http://localhost:3000" -ForegroundColor Green
        Write-Host "  core-api  http://localhost:8000/docs" -ForegroundColor Green
        Write-Host ""
    }
    "ps" { Assert-Env; Invoke-Compose -ComposeArgs @("ps") }

    "logs" {
        Assert-Env
        Invoke-Compose -ComposeArgs @("logs", "-f", "core-api", "ai-worker", "ai-worker-api", "web")
    }

    "migrate" {
        # Serviços próprios, que rodam e terminam: a credencial do dono das
        # tabelas não fica no ambiente do core-api nem do ai-worker.
        Assert-Env
        Write-Host "→ migrando schema core"
        Invoke-Compose -ComposeArgs @("run", "--rm", "-T", "migrate-core")
        Write-Host "→ migrando schema ai"
        Invoke-Compose -ComposeArgs @("run", "--rm", "-T", "migrate-ai")
    }

    "rotate-key" {
        # Regrava todo segredo na MASTER_KEY nova. Backup antes, sempre:
        # é a única operação do Age que reescreve conversa e chave de API.
        Assert-Env
        if (-not (Get-EnvValue "MASTER_KEY_PREVIOUS" "")) {
            Write-Host "No .env, ponha a chave antiga em MASTER_KEY_PREVIOUS e a nova em MASTER_KEY." -ForegroundColor Red
            Write-Host "Depois suba o Age de novo (.\age.ps1 up, ou prod) e repita este comando." -ForegroundColor Red
            exit 1
        }
        $soConferir = $Rest -contains "conferir"
        if (-not $soConferir) {
            if ($Prod) { & $PSCommandPath backup -Prod } else { & $PSCommandPath backup }
            if ($LASTEXITCODE -ne 0) {
                Write-Host "O backup falhou; nada foi regravado." -ForegroundColor Red
                exit 1
            }
        }
        $job = @("run", "--rm", "-T", "migrate-core", "python", "-m", "app.jobs.rotaciona_chave")
        if ($soConferir) { $job += "--conferir" }
        Invoke-Compose -ComposeArgs $job
    }

    "convert-study" {
        # Sem "gravar", só mostra. Com ele, grava os planos citados.
        Assert-Env
        $job = @("exec", "-T", "core-api", "python", "-m", "app.jobs.converte_estudo")
        if ($Rest -contains "gravar") {
            $planos = @($Rest | Where-Object { $_ -ne "gravar" })
            if (-not $planos) {
                Write-Host "Diga qual plano: .\age.ps1 convert-study gravar <plano>" -ForegroundColor Red
                Write-Host "Os ids aparecem em .\age.ps1 convert-study" -ForegroundColor Red
                exit 1
            }
            if ($Prod) { & $PSCommandPath backup -Prod } else { & $PSCommandPath backup }
            if ($LASTEXITCODE -ne 0) {
                Write-Host "O backup falhou; nada foi gravado." -ForegroundColor Red
                exit 1
            }
            $job += @("--gravar") + $planos
        }
        Invoke-Compose -ComposeArgs $job
    }

    "migration" {
        Assert-Env
        $msg = $Rest -join " "
        if (-not $msg) {
            Write-Host 'uso: .\age.ps1 migration "descrição"' -ForegroundColor Red
            exit 1
        }
        Invoke-Compose -ComposeArgs @(
            "run", "--rm", "migrate-core", "alembic", "revision", "--autogenerate", "-m", $msg
        )
    }

    "smoke" {
        Assert-Env
        $bash = Get-GitBash
        if (-not $bash) {
            Write-Host "Git Bash não encontrado (instale o Git for Windows)." -ForegroundColor Red
            exit 1
        }
        & $bash "infra/smoke.sh"
        exit $LASTEXITCODE
    }

    "test" {
        Assert-Env
        Invoke-Compose -ComposeArgs @("run", "--rm", "-T", "test-core")
        Invoke-Compose -ComposeArgs @("exec", "-T", "ai-worker", "pytest", "-q")
    }

    "check" {
        & $PSCommandPath lint
        & $PSCommandPath test
        Push-Location "services/web"
        try {
            & npm test
            if ($LASTEXITCODE -ne 0) { throw "testes do web falharam (exit $LASTEXITCODE)" }
        }
        finally { Pop-Location }
        Write-Host "tudo certo" -ForegroundColor Green
    }

    "lint" {
        Assert-Env
        Invoke-Compose -ComposeArgs @("exec", "-T", "core-api", "ruff", "check", ".")
        Invoke-Compose -ComposeArgs @("exec", "-T", "ai-worker", "ruff", "check", ".")
        Invoke-Compose -ComposeArgs @("exec", "-T", "core-api", "mypy")
        Invoke-Compose -ComposeArgs @("exec", "-T", "ai-worker", "mypy")
        Invoke-Compose -ComposeArgs @("exec", "-T", "web", "npx", "tsc", "--noEmit")
    }

    "fmt" {
        Assert-Env
        Invoke-Compose -ComposeArgs @("exec", "-T", "core-api", "ruff", "format", ".")
        Invoke-Compose -ComposeArgs @("exec", "-T", "ai-worker", "ruff", "format", ".")
    }

    "gen-types" {
        # Do código, e não do servidor: em produção /openapi.json não existe.
        Assert-Env
        $destino = Join-Path (Get-Location) "services/web/tests/api/openapi.json"
        # `cmd` redireciona os bytes como vieram; o PowerShell 5.1 os
        # reescreveria em UTF-16.
        $alvo = "docker $($Compose -join ' ') run --rm -T --no-deps core-api " +
            "python -m app.jobs.exporta_openapi"
        & cmd /c "$alvo > `"$destino.novo`""
        if ($LASTEXITCODE -ne 0) {
            Remove-Item "$destino.novo" -ErrorAction SilentlyContinue
            throw "não consegui gerar o OpenAPI (exit $LASTEXITCODE)"
        }
        Move-Item -Force "$destino.novo" $destino
        Push-Location "services/web"
        try {
            & npm run -s tipos
            & npm run -s typecheck
        }
        finally { Pop-Location }
        Write-Host "tipos gerados em services/web/tests/api" -ForegroundColor Green
    }

    "shell-db" {
        Assert-Env
        Invoke-Compose -ComposeArgs @("exec", "postgres", "psql", "-U", "age_super", "-d", "age")
    }

    "shell-redis" {
        Assert-Env
        Invoke-Compose -ComposeArgs @(
            "exec", "redis", "sh", "-c", 'redis-cli -a "$REDIS_PASSWORD"'
        )
    }

    "backup" {
        # pg_dump do banco inteiro, cifrado com BACKUP_PASSPHRASE
        # (AES-256-GCM, infra/cifra_backup.py). O dump em claro existe só
        # entre o `cp` e a cifra, e é apagado no `finally`.
        Assert-Env
        $senha = Get-EnvValue "BACKUP_PASSPHRASE" ""
        if ($senha.Length -lt 16) {
            Write-Host "BACKUP_PASSPHRASE ausente no .env (minimo 16 caracteres)." -ForegroundColor Red
            exit 1
        }
        New-Item -ItemType Directory -Force -Path "backups" | Out-Null
        $nome = "age-$(Get-Date -Format 'yyyyMMdd-HHmmss').dump"
        $plano = Join-Path "backups" $nome
        Invoke-Compose -ComposeArgs @("exec", "-T", "postgres", "pg_dump", "-U", "age_super", "-Fc", "-f", "/tmp/backup.dump", "age")
        try {
            Invoke-Compose -ComposeArgs @("cp", "postgres:/tmp/backup.dump", $plano)
            $env:BACKUP_PASSPHRASE = $senha
            # `--network none`: quem cifra o backup não precisa de rede.
            # A senha vai por variável (só o nome no comando), não por
            # argumento, que apareceria na lista de processos.
            & docker run --rm --network none -e BACKUP_PASSPHRASE `
                -v "${PWD}\backups:/work" -v "${PWD}\infra\cifra_backup.py:/cifra.py:ro" `
                age-core-api python /cifra.py cifrar "/work/$nome" "/work/$nome.enc"
            if ($LASTEXITCODE -ne 0) { throw "a cifra do backup falhou" }
        }
        finally {
            Remove-Item Env:\BACKUP_PASSPHRASE -ErrorAction SilentlyContinue
            Remove-Item $plano -ErrorAction SilentlyContinue
            Invoke-Compose -ComposeArgs @("exec", "-T", "postgres", "rm", "-f", "/tmp/backup.dump")
        }
        $tam = [math]::Round((Get-Item "$plano.enc").Length / 1KB)
        Write-Host "backup cifrado: $plano.enc ($tam KB)" -ForegroundColor Green
        Write-Host "Guarde a BACKUP_PASSPHRASE e a MASTER_KEY fora desta maquina:" -ForegroundColor Yellow
        Write-Host "sem a primeira o arquivo nao abre; sem a segunda as conversas nao abrem." -ForegroundColor Yellow
    }

    "restore" {
        # .\age.ps1 restore backups\age-....dump.enc [banco]
        # Sem [banco], restaura por cima do `age` (pede confirmacao). Com
        # um nome, cria esse banco do zero: e como se testa um backup sem
        # arriscar os dados.
        Assert-Env
        $arquivo = if ($Rest) { $Rest[0] } else { $null }
        $banco = if ($Rest -and $Rest.Count -gt 1) { $Rest[1] } else { "age" }
        if (-not $arquivo -or -not (Test-Path $arquivo)) {
            Write-Host 'uso: .\age.ps1 restore backups\<arquivo>.dump.enc [banco]' -ForegroundColor Red
            exit 1
        }
        if ($banco -notmatch '^[a-z_][a-z0-9_]{0,40}$') {
            Write-Host "nome de banco invalido: $banco" -ForegroundColor Red
            exit 1
        }
        if ($banco -eq "age") {
            Write-Host "Isto SUBSTITUI os dados atuais pelo backup. Pare a aplicacao antes (.\age.ps1 down e suba so o postgres)." -ForegroundColor Yellow
            $ans = Read-Host "Confirma? [y/N]"
            if ($ans -ne "y") { Write-Host "cancelado."; exit 0 }
        }
        $senha = Get-EnvValue "BACKUP_PASSPHRASE" ""
        $pasta = Split-Path -Parent (Resolve-Path $arquivo)
        $nome = Split-Path -Leaf $arquivo
        $plano = Join-Path $pasta "restore-tmp.dump"
        try {
            $env:BACKUP_PASSPHRASE = $senha
            & docker run --rm --network none -e BACKUP_PASSPHRASE `
                -v "${pasta}:/work" -v "${PWD}\infra\cifra_backup.py:/cifra.py:ro" `
                age-core-api python /cifra.py decifrar "/work/$nome" "/work/restore-tmp.dump"
            if ($LASTEXITCODE -ne 0) { throw "nao foi possivel decifrar o backup" }
            Invoke-Compose -ComposeArgs @("cp", $plano, "postgres:/tmp/restore.dump")
            if ($banco -eq "age") {
                Invoke-Compose -ComposeArgs @("exec", "-T", "postgres", "pg_restore", "-U", "age_super", "--clean", "--if-exists", "-d", "age", "/tmp/restore.dump")
            }
            else {
                Invoke-Compose -ComposeArgs @("exec", "-T", "postgres", "dropdb", "-U", "age_super", "--if-exists", $banco)
                Invoke-Compose -ComposeArgs @("exec", "-T", "postgres", "createdb", "-U", "age_super", $banco)
                Invoke-Compose -ComposeArgs @("exec", "-T", "postgres", "pg_restore", "-U", "age_super", "-d", $banco, "/tmp/restore.dump")
            }
        }
        finally {
            Remove-Item Env:\BACKUP_PASSPHRASE -ErrorAction SilentlyContinue
            Remove-Item $plano -ErrorAction SilentlyContinue
            & docker @Compose exec -T postgres rm -f /tmp/restore.dump 2>$null | Out-Null
        }
        Write-Host "restaurado no banco '$banco'." -ForegroundColor Green
    }

    "reset" {
        Assert-Env
        Write-Host "Isto apaga o banco e o Redis." -ForegroundColor Yellow
        $ans = Read-Host "Confirma? [y/N]"
        if ($ans -ne "y") { Write-Host "cancelado."; exit 0 }
        Invoke-Compose -ComposeArgs @("down", "-v")
        Write-Host "volumes removidos. rode .\age.ps1 up" -ForegroundColor Green
    }

    default {
        Write-Host "comando desconhecido: $Command" -ForegroundColor Red
        Write-Host "rode: .\age.ps1 help"
        exit 1
    }
}
