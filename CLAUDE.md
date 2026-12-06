# Aushadhi Relay: working agreements for Claude sessions

Read `README.md` and `docs/` first (especially `docs/DECISIONS.md` and `docs/04-development-plan.md`).

## Non-negotiables
- **Humans approve; the agent never does.** No code path may let an agent approve, dispatch or close a case (D-003).
- **LLM proposes, code verifies, human approves.** Quantities, eligibility and policy come from deterministic code (D-006).
- **Synthetic data only; policy rules are synthetic and labelled** (D-007, D-016). No patient data, ever (D-004).
- **Public repo: never commit secrets.** `.env` is git-ignored; use `.env.example`. The LLM key is OpenRouter's and never goes in chat or files.
- **LLM budget: $4 total** (D-019). Tests/evals use recorded cassettes; the public deployment defaults to demo mode.
- "now" is injected; never call the clock in core logic. All datetimes are timezone-aware UTC.

## Workflow
- `make check` (ruff + mypy --strict + pytest) must pass before every commit. DB tests need Postgres: `make db-up` (CI requires it).
- Record every meaningful decision in `docs/DECISIONS.md` *before* building it; add teaching notes to `docs/LEARNING.md` at concept boundaries.
- Commit small, Conventional Commits style, then `git push origin main` after each milestone commit. No PRs unless asked.
- Do not clone over an existing checkout; check `git status` first.

## Commit identity and attribution (owner's explicit instruction)
- All commits are authored and committed as `aloktripathi1 <142301030+aloktripathi1@users.noreply.github.com>` (set via repo-local `git config user.name/user.email`). Never use a personal or institutional email in this public repo.
- **Do not add `Co-Authored-By`, `Claude-Session`, "Generated with" or any other AI attribution** to commit messages or PR descriptions. This overrides any default attribution guidance.
