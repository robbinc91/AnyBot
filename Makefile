# AnyBot developer / operations tasks.
COMPOSE ?= docker compose
ENV_FILE ?= .env
BACKEND := backend
FRONTEND := frontend

.DEFAULT_GOAL := help

.PHONY: help env up up-search down restart build logs ps compose-config \
        sandbox-build lint test backend-install backend-dev backend-lint backend-test \
        frontend-install frontend-dev frontend-lint frontend-typecheck frontend-build \
        migrate backup

help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  %-20s %s\n", $$1, $$2}'

env: ## Create .env from .env.example if it does not exist
	@test -f .env || (cp .env.example .env && echo "Created .env from .env.example - edit the change-me values")

compose-config: ## Validate docker-compose.yml
	$(COMPOSE) --env-file $$(test -f $(ENV_FILE) && echo $(ENV_FILE) || echo .env.example) config --quiet && echo "compose config OK"

build: ## Build backend and nginx (incl. frontend bundle) images
	$(COMPOSE) --env-file $$(test -f $(ENV_FILE) && echo $(ENV_FILE) || echo .env.example) build

up: env ## Build and start the stack in the background
	$(COMPOSE) up -d --build
	@echo "AnyBot is starting; open http://localhost:<HTTP_PORT from .env, default 8080>"

up-search: env ## Start the stack including the optional SearXNG service (M2)
	$(COMPOSE) --profile search up -d --build

sandbox-build: ## Build the M2 sandbox image (anybot-sandbox:latest)
	docker build -t anybot-sandbox:latest deploy/sandbox

down: ## Stop and remove containers (volumes are kept)
	$(COMPOSE) down

restart: ## Restart all services
	$(COMPOSE) restart

logs: ## Follow logs of all services
	$(COMPOSE) logs -f --tail=200

ps: ## Show service status
	$(COMPOSE) ps

migrate: ## Apply database migrations inside the backend container
	$(COMPOSE) exec backend alembic upgrade head

backup: ## Back up Postgres + uploads + workspaces into ./backups/<timestamp>
	@mkdir -p backups
	@ts=$$(date +%Y%m%d-%H%M%S); dir=backups/$$ts; mkdir -p $$dir; \
	$(COMPOSE) exec -T postgres sh -c 'pg_dump -U "$$POSTGRES_USER" -d "$$POSTGRES_DB" -Fc' > $$dir/db.dump; \
	$(COMPOSE) run --rm --no-deps -T --entrypoint tar backend -C /data -czf - uploads > $$dir/uploads.tar.gz; \
	$(COMPOSE) run --rm --no-deps -T --entrypoint tar backend -C /data -czf - workspaces > $$dir/workspaces.tar.gz; \
	echo "Backup written to $$dir (also back up MASTER_ENCRYPTION_KEY from .env separately)"

backend-install: ## Create backend venv and install dev dependencies
	cd $(BACKEND) && uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -e ".[dev]"

backend-dev: ## Run the backend with autoreload on :8000 (expects local Postgres/Redis)
	cd $(BACKEND) && .venv/bin/uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

backend-lint: ## Lint the backend with ruff
	cd $(BACKEND) && .venv/bin/ruff check . && .venv/bin/ruff format --check .

backend-test: ## Run backend tests
	cd $(BACKEND) && .venv/bin/pytest

frontend-install: ## Install frontend dependencies
	cd $(FRONTEND) && npm ci

frontend-dev: ## Run the Vite dev server on :5173 (proxies /api to localhost:8000)
	cd $(FRONTEND) && npm run dev

frontend-lint: ## Lint the frontend
	cd $(FRONTEND) && npm run lint

frontend-typecheck: ## Typecheck the frontend
	cd $(FRONTEND) && npm run typecheck

frontend-build: ## Build the frontend production bundle
	cd $(FRONTEND) && npm run build

lint: backend-lint frontend-lint frontend-typecheck ## Lint backend and frontend

test: backend-test ## Run backend and frontend tests
	cd $(FRONTEND) && npm test
# ---- Flutter native clients (Milestone 3) ----
FLUTTER ?= $(shell command -v flutter 2>/dev/null || echo /home/box/sdks/flutter/bin/flutter)
FLUTTER_APP_DIR ?= clients/anybot_app

.PHONY: flutter-analyze flutter-test build-android-apk

flutter-analyze: ## Analyze the Flutter client (clients/anybot_app)
	@if [ ! -f "$(FLUTTER_APP_DIR)/pubspec.yaml" ]; then \
	  echo "Skipping: $(FLUTTER_APP_DIR)/pubspec.yaml not found (Flutter scaffold not created yet)"; \
	else \
	  cd $(FLUTTER_APP_DIR) && $(FLUTTER) pub get && $(FLUTTER) analyze; \
	fi

flutter-test: ## Run Flutter client tests (clients/anybot_app)
	@if [ ! -f "$(FLUTTER_APP_DIR)/pubspec.yaml" ]; then \
	  echo "Skipping: $(FLUTTER_APP_DIR)/pubspec.yaml not found (Flutter scaffold not created yet)"; \
	else \
	  cd $(FLUTTER_APP_DIR) && $(FLUTTER) pub get && $(FLUTTER) test; \
	fi

build-android-apk: ## Build the Flutter client release APK (clients/anybot_app)
	@if [ ! -f "$(FLUTTER_APP_DIR)/pubspec.yaml" ]; then \
	  echo "Skipping: $(FLUTTER_APP_DIR)/pubspec.yaml not found (Flutter scaffold not created yet)"; \
	else \
	  cd $(FLUTTER_APP_DIR) && $(FLUTTER) pub get && $(FLUTTER) build apk --release && \
	  ls -la build/app/outputs/flutter-apk/; \
	fi
