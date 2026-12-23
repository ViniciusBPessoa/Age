# Todo `smoke*.sh` começa por aqui: eles criam conta e escrevem no banco, e já
# fizeram isso no de produção, quando os dois dividiam o projeto `age`.
#
# Chamado direto, o script sobe o `age-smoke` e roda lá dentro. Chamado pelo
# `em-smoke.sh`, confere que está mesmo nele antes de fazer qualquer coisa.
if [ "${AGE_PROJETO:-}" != age-smoke ]; then
  etapa=$(basename "$0" .sh)
  exec bash "$(dirname "$0")/em-smoke.sh" "${etapa#smoke-}"
fi

API_BASE=http://localhost:${AGE_SMOKE_API:?}
WEB_BASE=http://localhost:${AGE_SMOKE_WEB:?}
for alvo in "$(${COMPOSE:?} config 2>/dev/null | sed -n 's/^name: //p')" \
  "$(docker ps --filter "publish=$AGE_SMOKE_API" --format '{{.Label "com.docker.compose.project"}}')" \
  "$(docker ps --filter "publish=$AGE_SMOKE_WEB" --format '{{.Label "com.docker.compose.project"}}')"; do
  if [ "$alvo" != age-smoke ]; then
    echo "recusado: isto só roda no projeto age-smoke, e apontava para '${alvo:-nenhum}'."
    exit 2
  fi
done
