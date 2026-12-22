COMPOSE ?= docker compose

.PHONY: help up down logs ps migrate revision seed test lint fmt typecheck frontend-test backend-shell

help:
	@echo "ECHO — common tasks"
	@echo "  make up           start db, redis, backend, worker, frontend"
	@echo "  make down         stop everything"
	@echo "  make logs         tail backend logs"
	@echo "  make migrate      apply database migrations"
	@echo "  make revision m=  create a migration (make revision m='add goals')"
	@echo "  make test         run backend tests"
	@echo "  make lint         ruff + black check"
	@echo "  make fmt          format backend code"
	@echo "  make typecheck    mypy on the backend"
	@echo "  make frontend-test  vitest on the frontend"

up:
	$(COMPOSE) up -d --build

down:
	$(COMPOSE) down

logs:
	$(COMPOSE) logs -f backend

ps:
	$(COMPOSE) ps

migrate:
	cd backend && alembic upgrade head

revision:
	cd backend && alembic revision --autogenerate -m "$(m)"

test:
	cd backend && python -m pytest -q

lint:
	cd backend && ruff check app tests && black --check app tests

fmt:
	cd backend && black app tests && ruff check --fix app tests

typecheck:
	cd backend && mypy app

frontend-test:
	cd frontend && npm run test

backend-shell:
	$(COMPOSE) exec backend sh
