# Contributing

Aushadhi Relay is decision support for medicine supply, so the rules below protect people more than they protect style. Read [CLAUDE.md](CLAUDE.md) and [docs/DECISIONS.md](docs/DECISIONS.md) first.

## Safety rules that no change may weaken

1. **Humans approve; agents never do.** No code path may let an agent approve, dispatch or close a case (D-003). `tests/test_agent_chaos.py` and `tests/test_agent_service.py` enforce this.
2. **LLM proposes, code verifies, human approves** (D-006). Quantities, eligibility, expiry and the approver come from deterministic code and are re-checked by an independent verifier.
3. **Synthetic data only.** No patient data, no real policy claims (D-004, D-007).
4. **Never commit secrets.** The OpenRouter key lives in the environment, not in files.
5. **"Now" is injected.** Core logic never reads the clock; all datetimes are timezone-aware UTC.

## Workflow

```bash
uv sync && make db-up && make migrate
make check        # ruff + mypy --strict + pytest (needs Postgres; CI requires it)
make cov          # the same tests with a coverage report (floor: 90%)
```

- Record a decision in `docs/DECISIONS.md` **before** building it.
- Tests and evals use recorded cassettes, so they cost nothing and are deterministic. Re-record (`make eval-agents-record`) only after you change a prompt or schema, and say so in the commit.
- Report evaluation numbers honestly: label anything measured after a fix as post-fix, say which sets were seen before the fix, and never tune on the set you report.
- Conventional Commits, small commits, push after each milestone.

## Where things live

| Path | What |
|---|---|
| `src/aushadhi_relay/core` | The deterministic planner, options and independent verifier (no LLM, no I/O) |
| `src/aushadhi_relay/cases` | Event-sourced case state machine, approver matrix, service |
| `src/aushadhi_relay/agents` | Bounded tool loop, schemas, investigator, planner, communicator |
| `src/aushadhi_relay/llm` | Provider client, budget governor, ledger, record/replay |
| `src/aushadhi_relay/api`, `web` | FastAPI app and the dependency-free console |
| `src/aushadhi_relay/chat` | The simulated WhatsApp-style Field Chat |
| `src/aushadhi_relay/synth` | Synthetic district, scenarios, generator, attack corpus |
| `src/aushadhi_relay/evals` | Baseline, agent and stress evaluations |

## The console

`src/aushadhi_relay/web/static` is plain HTML, CSS and ES modules with no build step. Every server string is inserted as a text node; `tests/test_api.py` fails if `innerHTML` appears, so record text can never inject markup.
