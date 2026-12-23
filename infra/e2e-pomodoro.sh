#!/usr/bin/env bash
# Age — da conversa ao Pomodoro, na imagem de produção e com HTTPS (§7.4).
#
# Pede um plano na conversa, aprova, lê pelo token do Pomodoro, foca, conclui
# e confere o tempo em Estudo e no Relatório. Só o modelo é de mentira.
#
# Sobe um projeto à parte (`age-e2e`), com banco e segredos descartáveis, e
# apaga tudo no fim. Pode rodar com o Age no ar: não usa porta nenhuma dele.
#
#   bash infra/e2e-pomodoro.sh            MANTER=1 deixa de pé para olhar
#
# Para o Pomodoro de verdade, que roda fora do Docker:
#
#   bash infra/e2e-pomodoro.sh ligar      deixa no ar, com dados fictícios
#   bash infra/e2e-pomodoro.sh desligar   apaga contêineres, banco e arquivos
#
# `ligar` sempre começa do zero. A porta é 18443; AGE_TESTE_PORTA muda.
set -uo pipefail
cd "$(dirname "$0")/.."

MODO=${1:-provar}
case $MODO in
  provar) PROJETO=age-e2e ;;
  ligar | desligar) PROJETO=age-e2e-no-ar ;;
  *) echo "uso: bash infra/e2e-pomodoro.sh [ligar | desligar]"; exit 2 ;;
esac

ENVFILE=$(mktemp)
sed -E 's/^(POSTGRES_PASSWORD|AGE_OWNER_PASSWORD|CORE_API_DB_PASSWORD|AI_WORKER_DB_PASSWORD|REDIS_PASSWORD|MASTER_KEY|JWT_SIGNING_KEY|SERVICE_JWT_SECRET|INSTANCE_LLM_API_KEY|INSTANCE_LLM_BASE_URL)=.*//' .env.example > "$ENVFILE"
for key in POSTGRES_PASSWORD AGE_OWNER_PASSWORD CORE_API_DB_PASSWORD \
           AI_WORKER_DB_PASSWORD REDIS_PASSWORD MASTER_KEY \
           JWT_SIGNING_KEY SERVICE_JWT_SECRET; do
  echo "$key=$(openssl rand -hex 24)" >> "$ENVFILE"
done
echo "INSTANCE_LLM_API_KEY=de-mentira" >> "$ENVFILE"
echo "INSTANCE_LLM_BASE_URL=http://modelo:9000" >> "$ENVFILE"

ARQUIVOS=(-f infra/docker-compose.prod.yml -f infra/e2e/docker-compose.yml)
NO_AR=infra/e2e/no-ar
if [ "$PROJETO" = age-e2e-no-ar ]; then
  ARQUIVOS+=(-f infra/e2e/no-ar.yml)
  # Nome próprio: cookie não separa por porta, e com `age.localhost` entrar
  # aqui pelo navegador derrubaria o login do Age em uso.
  export AGE_DOMAIN=age-teste.localhost AGE_TLS=internal
  export AGE_TESTE_PORTA=${AGE_TESTE_PORTA:-18443}
fi

dc() {
  docker compose -p "$PROJETO" "${ARQUIVOS[@]}" --env-file "$ENVFILE" "$@"
}
apaga() {
  dc --profile cliente --profile migrate down -v --rmi local > /dev/null 2>&1
}
limpa() {
  if [ -z "${MANTER:-}" ]; then
    apaga
    [ "$MODO" != ligar ] || rm -rf "$NO_AR"
  fi
  rm -f "$ENVFILE"
}
trap limpa EXIT

if [ "$MODO" != provar ]; then
  apaga
  rm -rf "$NO_AR"
  if [ "$MODO" = desligar ]; then
    sobrou=$(docker ps -aq --filter "label=com.docker.compose.project=$PROJETO")
    [ -z "$sobrou" ] || { echo "não consegui apagar tudo; o Docker está de pé?"; exit 1; }
    echo "ambiente de teste apagado."
    exit 0
  fi
  mkdir -p "$NO_AR"
fi

dc build --quiet core-api ai-worker ai-worker-api web || exit 1
dc up -d --wait postgres redis || exit 1
dc run --rm -T migrate-core > /dev/null || exit 1
dc run --rm -T migrate-ai > /dev/null || exit 1
dc up -d --wait || exit 1
if [ "$MODO" = provar ]; then
  dc run --rm -T cliente || { dc logs --tail 40 core-api ai-worker; exit 1; }
  exit 0
fi

dc run --rm -T dados || { dc logs --tail 40 core-api ai-worker; exit 1; }

# De fora do Docker, como o aplicativo, e conferindo o certificado. O token
# entra pela entrada padrão, para não aparecer na lista de processos.
# `--ssl-revoke-best-effort`: autoridade local não publica lista de revogação,
# e o curl do Windows a exige. Cadeia e nome continuam conferidos.
BASE=https://$AGE_DOMAIN:$AGE_TESTE_PORTA
HOJE=$(date +%Y-%m-%d)
STATUS=$(printf 'header = "Authorization: Bearer %s"\n' "$(cat "$NO_AR/token.txt")" |
  curl -sS -o /dev/null -w '%{http_code}' -K - --cacert "$NO_AR/autoridade.crt" \
    --ssl-revoke-best-effort \
    --resolve "$AGE_DOMAIN:$AGE_TESTE_PORTA:127.0.0.1" \
    "$BASE/api/integracoes/pomodoro/v1/itens?inicio=${HOJE}T00:00:00Z&fim=${HOJE}T23:59:59Z")
[ "$STATUS" = 200 ] || { echo "GET /itens de fora do Docker: $STATUS"; exit 1; }

MANTER=1 # deu certo: fica no ar
PASTA=$(cd "$NO_AR" && { pwd -W 2> /dev/null || pwd; })
cat << FIM
  GET /itens de fora do Docker, com o certificado conferido: $STATUS

  Endereço               $BASE
  Token do Pomodoro      $PASTA/token.txt
  Autoridade local       $PASTA/autoridade.crt
  Login para ver o Age   $PASTA/acesso.txt

  Desligar e apagar tudo: bash infra/e2e-pomodoro.sh desligar
FIM
