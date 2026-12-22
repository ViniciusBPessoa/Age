#!/usr/bin/env bash
# Age — da conversa ao Pomodoro, na imagem de produção e com HTTPS (§7.4).
#
# Pede um plano na conversa, aprova, lê pelo token do Pomodoro, foca, conclui
# e confere o tempo em Estudo e no Relatório. Só o modelo é de mentira.
#
# Sobe um projeto à parte (`age-e2e`), com banco e segredos descartáveis, e
# apaga tudo no fim. Pode rodar com o Age no ar: não usa porta nenhuma dele.
#
#   bash infra/e2e-pomodoro.sh          MANTER=1 deixa de pé para olhar
set -uo pipefail
cd "$(dirname "$0")/.."

ENVFILE=$(mktemp)
sed -E 's/^(POSTGRES_PASSWORD|AGE_OWNER_PASSWORD|CORE_API_DB_PASSWORD|AI_WORKER_DB_PASSWORD|REDIS_PASSWORD|MASTER_KEY|JWT_SIGNING_KEY|SERVICE_JWT_SECRET|INSTANCE_LLM_API_KEY|INSTANCE_LLM_BASE_URL)=.*//' .env.example > "$ENVFILE"
for key in POSTGRES_PASSWORD AGE_OWNER_PASSWORD CORE_API_DB_PASSWORD \
           AI_WORKER_DB_PASSWORD REDIS_PASSWORD MASTER_KEY \
           JWT_SIGNING_KEY SERVICE_JWT_SECRET; do
  echo "$key=$(openssl rand -hex 24)" >> "$ENVFILE"
done
echo "INSTANCE_LLM_API_KEY=de-mentira" >> "$ENVFILE"
echo "INSTANCE_LLM_BASE_URL=http://modelo:9000" >> "$ENVFILE"

dc() {
  docker compose -p age-e2e -f infra/docker-compose.prod.yml \
    -f infra/e2e/docker-compose.yml --env-file "$ENVFILE" "$@"
}
limpa() {
  [ -n "${MANTER:-}" ] || dc --profile cliente --profile migrate down -v --rmi local > /dev/null 2>&1
  rm -f "$ENVFILE"
}
trap limpa EXIT

dc build --quiet core-api ai-worker ai-worker-api web || exit 1
dc up -d --wait postgres redis || exit 1
dc run --rm -T migrate-core > /dev/null || exit 1
dc run --rm -T migrate-ai > /dev/null || exit 1
dc up -d --wait || exit 1
dc run --rm -T cliente || { dc logs --tail 40 core-api ai-worker; exit 1; }
