.PHONY: install lint format type test check db-up db-down migrate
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
