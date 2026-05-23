.PHONY: install dev seed trigger inject inject-all inject-dns inject-phantom inject-timebomb e2e frontend test lint clean help

help: ## Show this help message
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | sort | \
		awk 'BEGIN {FS = ":.*?## "}; {printf "\033[36m%-20s\033[0m %s\n", $$1, $$2}'

install: ## Install Python dependencies
	pip install -e ".[dev]"

dev: ## Run the FastAPI backend server
	uvicorn agentsre.api.main:app --reload --host 0.0.0.0 --port 8000

seed: ## Seed ClickHouse with sample incident data
	python scripts/seed_clickhouse.py

trigger: ## Trigger a demo incident (default: db_driver_regression)
	curl -X POST http://localhost:8000/demo/trigger \
		-H "Content-Type: application/json" \
		-d '{"scenario": "db_driver_regression"}'

inject: ## Inject demo incident data into Datadog (default: db_driver_regression)
	python scripts/inject_incident.py

inject-all: ## Inject all demo scenarios into Datadog
	python scripts/inject_incident.py --scenario all

inject-dns: ## Inject cascading DNS failure scenario
	python scripts/inject_incident.py --scenario cascading_dns

inject-phantom: ## Inject phantom latency scenario
	python scripts/inject_incident.py --scenario phantom_latency

inject-timebomb: ## Inject delayed deployment scenario
	python scripts/inject_incident.py --scenario time_bomb


e2e: ## Run end-to-end investigation test
	python scripts/test_e2e.py

frontend: ## Start the React frontend dev server
	cd frontend && npm run dev

test: ## Run all tests
	pytest tests/ -v

test-tools: ## Quick smoke test for tool modules
	python scripts/test_tools.py

lint: ## Lint and format code
	ruff check agentsre/ tests/ scripts/ --fix
	ruff format agentsre/ tests/ scripts/

db-up: ## Start ClickHouse via Docker
	docker compose up -d clickhouse

db-down: ## Stop ClickHouse
	docker compose down

db-shell: ## Open ClickHouse SQL shell
	docker exec -it agentsre-clickhouse clickhouse-client --database=agentsre

clean: ## Remove build artifacts and caches
	rm -rf __pycache__ .pytest_cache .ruff_cache .mypy_cache
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
	find . -type f -name "*.pyc" -delete 2>/dev/null || true
