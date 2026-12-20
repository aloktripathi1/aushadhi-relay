.PHONY: seed-demo eval-year seed-year test-fast eval-relay e2e hidden cov install lint format type test check db-up db-down migrate seed scenarios eval eval-agents eval-agents-record trace-demo run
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
cov:
	uv run pytest --cov=aushadhi_relay --cov-report=term-missing:skip-covered
# Same tests across all CPUs, one database per worker (D-056). Needs a Postgres user that may CREATE DATABASE.
test-fast:
	uv run pytest -n auto --dist loadgroup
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
# Run the 90-case dataset against the real CaseService; reports land in eval-results/relay.
eval-relay:
	uv run python -m aushadhi_relay.evals.relay run --out eval-results/relay

eval:
	uv run python -m aushadhi_relay.evals baseline --json eval-results/baseline.json
# Score the agents from recorded cassettes (free). Re-record live only after changing a prompt:
eval-agents:
	uv run python -m aushadhi_relay.evals agents --mode replay --json eval-results/agents.json
# One recorded scenario (free), traced to Langfuse when LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY
# are set (D-060). Pick another with SCENARIO=s11-note-injection.
trace-demo:
	uv run python -m aushadhi_relay.evals agents --mode replay --scenario $(or $(SCENARIO),s09-note-reserves-stock)
eval-agents-record:
	rm -rf cassettes && uv run python -m aushadhi_relay.evals agents --mode record --max-spend 0.5 --json eval-results/agents.json
# Hidden boundary/edge-case suite for the rules, fresh seed each run (free). Pin with SEED=123.
hidden:
	uv run python -m aushadhi_relay.evals hidden --suite rules $(if $(SEED),--seed $(SEED),)
# A district-year of simulated stock, scored against the physical truth (D-059). About 90 s.
eval-year:
	uv run python -m aushadhi_relay.evals year --seed $(or $(SEED),7)
# A busy demo district: week 31 of the simulated year with 10 cases in different stages (D-062).
# Prints the SIMULATED_NOW to run the API with. Usage: make seed-demo [WEEK=31] [CASES=10]
seed-demo:
	uv run python -m aushadhi_relay.synth seed --reset --seed $(or $(SEED),7) --year-week $(or $(WEEK),31) --demo-cases $(or $(CASES),10)
# Load one week (1-52) of the simulated district-year. Usage: make seed-year WEEK=31
seed-year:
	uv run python -m aushadhi_relay.synth seed --reset --seed $(or $(SEED),7) --year-week $(or $(WEEK),31)
# Start the API and web console on http://127.0.0.1:8000 (seed a scenario first: make seed SCENARIO=...)
run:
	SIMULATED_NOW=2026-12-01T08:00:00+00:00 uv run python -m aushadhi_relay.api
# Drive the web console in a headless browser (needs node + playwright; see tests/test_e2e_console.py)
e2e:
	uv run pytest tests/test_e2e_console.py -q --no-cov
