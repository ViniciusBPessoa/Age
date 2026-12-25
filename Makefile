# Age — comandos de desenvolvimento
# ARQUITETURA.md §11.4

# --env-file: o .env está na raiz e o compose em infra/ — o Docker só
# carrega .env automaticamente do diretório do arquivo compose.
#
# Três projetos do Docker, que não dividem banco: `age` é a produção,
# `age-dev` o desenvolvimento e `age-smoke` o dos testes, criado e apagado a
# cada vez (infra/em-smoke.sh). `-p` vale mais que COMPOSE_PROJECT_NAME.
COMPOSE := docker compose -p age-dev -f infra/docker-compose.yml --env-file .env
ALVO := $(COMPOSE)
NOME := age-dev (desenvolvimento)

# `make logs PROD=1`: só estes agem na produção.
COM_PROD := help down ps logs migrate shell-db shell-redis
ifdef PROD
  ifneq ($(filter-out $(COM_PROD),$(or $(MAKECMDGOALS),help)),)
    $(error '$(filter-out $(COM_PROD),$(MAKECMDGOALS))' nunca age na produção. Nada foi feito)
  endif
  ALVO := docker compose -p age -f infra/docker-compose.prod.yml --env-file .env
  NOME := age (PRODUÇÃO)
endif
MOSTRA = @echo "→ projeto $(NOME)"

.DEFAULT_GOAL := help
.PHONY: help env up down logs ps migrate migration gen-types test check \
        test-contract lint fmt shell-db shell-redis reset smoke acessibilidade

help: ## Lista os comandos (PROD=1 em down, ps, logs, migrate e shell-*: produção)
	@grep -hE '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) \
	  | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-16s\033[0m %s\n", $$1, $$2}'

env: ## Gera .env com segredos aleatórios (não sobrescreve existente)
	@if [ -f .env ]; then \
	  echo ".env já existe — apague antes se quiser regerar."; exit 1; \
	fi
	@cp .env.example .env
	@for key in POSTGRES_PASSWORD AGE_OWNER_PASSWORD CORE_API_DB_PASSWORD \
	            AI_WORKER_DB_PASSWORD REDIS_PASSWORD MASTER_KEY \
	            JWT_SIGNING_KEY SERVICE_JWT_SECRET; do \
	  secret=$$(openssl rand -hex 24); \
	  sed -i.bak "s|^$$key=.*|$$key=$$secret|" .env; \
	done
	@rm -f .env.bak
	@echo ".env gerado com segredos aleatórios."
	@echo "AVISO: perder MASTER_KEY = perder as credenciais salvas."

up: ## Desenvolvimento: sobe tudo e aplica as migrations
	$(MOSTRA)
	$(COMPOSE) up -d --build
	@echo "aguardando core-api ficar pronto…"
	@until $(COMPOSE) ps core-api | grep -q healthy; do sleep 2; done
	@$(MAKE) migrate
	@echo ""
	@echo "  web       http://localhost:3000"
	@echo "  core-api  http://localhost:8000/docs"
	@echo ""

down: ## Para os serviços (mantém os dados)
	$(MOSTRA)
	$(ALVO) down

ps: ## Estado dos containers
	$(MOSTRA)
	$(ALVO) ps

logs: ## Segue os logs dos três serviços
	$(MOSTRA)
	$(ALVO) logs -f core-api core-worker ai-worker ai-worker-api web

migrate: ## Aplica as migrations dos dois schemas, na ordem
	$(MOSTRA)
	@echo "→ migrando schema core"
	$(ALVO) run --rm -T migrate-core
	@echo "→ migrando schema ai"
	$(ALVO) run --rm -T migrate-ai

migration: ## Cria migration no core-api: make migration m="descrição"
	@test -n "$(m)" || (echo 'uso: make migration m="descrição"'; exit 1)
	$(MOSTRA)
	$(COMPOSE) run --rm migrate-core alembic revision --autogenerate -m "$(m)"

gen-types: ## OpenAPI do core-api -> tipos TypeScript (§2.5)
	$(MOSTRA)
	@$(COMPOSE) run --rm -T --no-deps core-api \
	  python -m app.jobs.exporta_openapi > services/web/tests/api/openapi.json
	@cd services/web && npm run -s tipos && npm run -s typecheck

test: ## Suíte do core-api e do ai-worker, no age-smoke
	@bash infra/em-smoke.sh test

test-contract: ## Só as suítes de contrato das portas (§10.1)
	@bash infra/em-smoke.sh contrato

check: ## Lint, tipos e testes dos três serviços, no age-smoke
	@bash infra/em-smoke.sh check

lint: ## Ruff, mypy e tsc
	$(MOSTRA)
	$(COMPOSE) exec -T core-api ruff check .
	$(COMPOSE) exec -T ai-worker ruff check .
	$(COMPOSE) exec -T core-api mypy
	$(COMPOSE) exec -T ai-worker mypy
	cd services/web && npm run typecheck

fmt: ## Formata
	$(MOSTRA)
	$(COMPOSE) exec -T core-api ruff format .
	$(COMPOSE) exec -T ai-worker ruff format .

shell-db: ## psql
	$(MOSTRA)
	$(ALVO) exec postgres psql -U age_super -d age

shell-redis: ## redis-cli autenticado
	$(MOSTRA)
	$(ALVO) exec redis sh -c 'redis-cli -a "$$REDIS_PASSWORD"'

smoke: ## Valida o M0 ponta a ponta, no age-smoke
	@bash infra/em-smoke.sh smoke

acessibilidade: ## axe nas telas com dados, no age-smoke
	@bash infra/em-smoke.sh acessibilidade

reset: ## APAGA os volumes do desenvolvimento e recomeça do zero
	$(MOSTRA)
	@printf "Isto apaga o banco e o Redis do desenvolvimento. Confirma? [y/N] " && read ans && [ "$$ans" = "y" ]
	$(COMPOSE) down -v
	@echo "volumes removidos. rode make up"
