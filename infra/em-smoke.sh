#!/usr/bin/env bash
# Age — tudo que cria conta de teste roda aqui dentro.
#
# Sobe o projeto `age-smoke`, com banco, segredos e portas próprios, roda o
# que foi pedido e apaga tudo no fim, mesmo se falhar. Pode rodar com o
# desenvolvimento e a produção no ar: não usa nada deles.
#
#   bash infra/em-smoke.sh <etapa> [<etapa>...]
#
#   smoke             infraestrutura (M0)
#   m1 a m5, ui       um marco do produto, ou a interface
#   todos             os sete de cima
#   test              suíte do core-api e do ai-worker
#   contrato          só as suítes de contrato das portas (§10.1)
#   lint              ruff, mypy e tsc
#   web               testes do front, com a API no ar
#   check             lint, test e web
#   acessibilidade    axe nas telas com dados
#   apagar            limpa o que uma queda de luz tenha deixado
#
# AGE_SMOKE_API e AGE_SMOKE_WEB mudam as portas (18000 e 13000).
set -uo pipefail
cd "$(dirname "$0")/.."

ETAPAS=()
for pedida in "$@"; do
  case $pedida in
    todos) ETAPAS+=(smoke m1 m2 m3 m4 m5 ui) ;;
    check) ETAPAS+=(lint test web) ;;
    smoke | m[1-5] | ui | test | contrato | lint | web | acessibilidade | apagar)
      ETAPAS+=("$pedida") ;;
    *) echo "etapa desconhecida: $pedida"; sed -n '8,20s/^# \{0,1\}//p' "$0"; exit 2 ;;
  esac
done
[ ${#ETAPAS[@]} -gt 0 ] || { sed -n '8,20s/^# \{0,1\}//p' "$0"; exit 2; }

export AGE_PROJETO=age-smoke
export AGE_SMOKE_API=${AGE_SMOKE_API:-18000} AGE_SMOKE_WEB=${AGE_SMOKE_WEB:-13000}
export PUBLIC_BASE_URL=http://localhost:$AGE_SMOKE_WEB

# Segredos novos a cada vez. O `.env` da pessoa não entra: nem as senhas, nem
# a chave do provedor de LLM.
ENVFILE=$(mktemp)
SEGREDOS="POSTGRES_PASSWORD AGE_OWNER_PASSWORD CORE_API_DB_PASSWORD
  AI_WORKER_DB_PASSWORD REDIS_PASSWORD MASTER_KEY JWT_SIGNING_KEY SERVICE_JWT_SECRET"
for nome in $SEGREDOS; do echo "$nome=$(openssl rand -hex 24)"; done > "$ENVFILE"

# `-p` vale mais que o `name` do arquivo e que COMPOSE_PROJECT_NAME.
export COMPOSE="docker compose -p $AGE_PROJETO -f infra/docker-compose.yml -f infra/smoke.yml --env-file $ENVFILE"

sobrou() { docker ps -aq --filter "label=com.docker.compose.project=$AGE_PROJETO"; }
apaga() { $COMPOSE --profile "*" down -v --rmi local --remove-orphans > /dev/null 2>&1; }
limpa() {
  apaga
  rm -f "$ENVFILE"
  if [ -n "$(sobrou)" ]; then
    echo "não consegui apagar o $AGE_PROJETO. Tente: bash infra/em-smoke.sh apagar"
  else
    echo "projeto $AGE_PROJETO apagado."
  fi
}

echo "→ projeto $AGE_PROJETO (descartável)"
if [ "${ETAPAS[*]}" = apagar ]; then limpa; exit 0; fi
if [ -n "$(sobrou)" ]; then
  rm -f "$ENVFILE"
  echo "o $AGE_PROJETO já existe: outra bateria está rodando, ou uma parou no meio."
  echo "Se for o segundo caso: bash infra/em-smoke.sh apagar"
  exit 1
fi
trap limpa EXIT
trap 'exit 130' INT TERM

falhou() { echo "não subiu: $1"; $COMPOSE logs --tail 40; exit 1; }
$COMPOSE build --quiet || falhou "a construção das imagens"
$COMPOSE up -d --wait postgres redis > /dev/null 2>&1 || falhou "o banco ou o Redis"
$COMPOSE run --rm -T migrate-core > /dev/null 2>&1 || falhou "a migração do core"
$COMPOSE run --rm -T migrate-ai > /dev/null 2>&1 || falhou "a migração do ai"
$COMPOSE up -d --wait > /dev/null 2>&1 || falhou "os serviços"
# O Next compila a tela no primeiro pedido.
for _ in $(seq 1 60); do
  curl -sf -o /dev/null --max-time 20 "http://localhost:$AGE_SMOKE_WEB/login" && break
  sleep 3
done

roda() {
  case $1 in
    smoke) bash infra/smoke.sh ;;
    m[1-5] | ui) bash "infra/smoke-$1.sh" ;;
    test)
      $COMPOSE run --rm -T test-core < /dev/null
      local core=$?
      $COMPOSE exec -T ai-worker pytest -q < /dev/null && [ $core -eq 0 ]
      ;;
    contrato)
      $COMPOSE run --rm -T test-core pytest -q tests/contract < /dev/null
      local core=$?
      $COMPOSE exec -T ai-worker pytest -q tests/contract < /dev/null && [ $core -eq 0 ]
      ;;
    lint)
      local ruim=0
      for s in core-api ai-worker; do
        $COMPOSE exec -T "$s" ruff check . < /dev/null || ruim=1
        $COMPOSE exec -T "$s" mypy < /dev/null || ruim=1
      done
      $COMPOSE exec -T web npx tsc --noEmit < /dev/null || ruim=1
      return $ruim
      ;;
    web) (cd services/web && CORE_API_URL=http://localhost:$AGE_SMOKE_API npm test) ;;
    acessibilidade)
      (cd services/web && BASE=http://localhost:$AGE_SMOKE_WEB npm run -s acessibilidade)
      ;;
  esac
}

RUINS=()
for etapa in "${ETAPAS[@]}"; do
  printf '\n== %s\n' "$etapa"
  roda "$etapa" || RUINS+=("$etapa")
done

if [ ${#RUINS[@]} -gt 0 ]; then
  printf '\nfalharam: %s\n' "${RUINS[*]}"
  $COMPOSE logs --tail 60 core-api ai-worker ai-worker-api web
  exit 1
fi
printf '\ntudo certo: %s\n' "${ETAPAS[*]}"
