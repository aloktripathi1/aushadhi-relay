.PHONY: install lint format type test check db-up db-down migrate seed scenarios eval run
install:
	uv sync
lint:
	uv run ruff check .
	uv run ruff format --check .
format:
	uv run ruff check --fix .
	uv run ruff format .
type:
	uv run mypy
test:
	uv run pytest
check: lint type test
# Local PostgreSQL without Docker (sandbox/dev). With Docker, `docker compose up -d db` is equivalent.
db-up:
	scripts/dev_postgres.sh start
db-down:
	scripts/dev_postgres.sh stop
migrate:
	uv run alembic upgrade head
# Seed the dev database. Usage: make seed [SCENARIO=s01-clean-transfer]
seed:
	uv run python -m aushadhi_relay.synth seed --reset $(if $(SCENARIO),--scenario $(SCENARIO),)
scenarios:
	uv run python -m aushadhi_relay.synth list
# Score the rules-only baseline against the synthetic answer keys (no LLM, no network).
eval:
	uv run python -m aushadhi_relay.evals baseline --json eval-results/baseline.json
# Start the API and web console on http://127.0.0.1:8000 (seed a scenario first: make seed SCENARIO=...)
run:
	SIMULATED_NOW=2026-12-01T08:00:00+00:00 uv run python -m aushadhi_relay.api
