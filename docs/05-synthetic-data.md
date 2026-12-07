# 05. Synthetic Data, Scenarios and Ground Truth

> Everything in this document and in `src/aushadhi_relay/synth/` is **synthetic**. No real facility, medicine stock, consumption figure, or policy is represented. Names such as "Sampleganj" are fictional. See D-007 and D-016.

> **Update (D-047):** the eight scenarios below are **worked examples**: fixtures, demo data and teaching material whose numbers can be checked on paper. They are no longer the evaluation. Quality is measured by the generated hidden suite (`synth/hidden.py`, `synth/breakers.py`) against an independent exact-arithmetic oracle (`synth/oracle.py`); see [docs/06](06-agent-evaluation.md).

## Why this exists

We have no access to real inventory data (A1). A scenario generator gives us one source for three needs: **test fixtures**, an **evaluation set with an answer key**, and **demo data**. Each scenario is a healthy baseline district with one hand-authored problem injected, plus a `GroundTruth` record stating the correct answer.

## The baseline district

| Item | Value |
|---|---|
| Facilities | 1 district warehouse (`wh-01`), 5 CHCs (`chc-01..05`), 25 PHCs (`phc-CC-PP`) |
| Hierarchy | PHC → parent CHC → warehouse |
| Medicines | 30 invented essentials (`catalog.py`); only EDL-tier facilities stock a medicine |
| Stock | 1–3 batches per facility/medicine (warehouse 2–4), whole packs, expiry 4–23 months out |
| Consumption | 12 weekly records per pair, ending yesterday, with ±12% noise |
| Orders | One historical, fully received replenishment order per pair |
| Freshness | Readings are 0–2 days old (PHC), 0–1 (CHC), 0 (warehouse); confidence falls with age |
| Determinism | `random.Random(seed)` and an injected `now`; same config gives an identical world |

## The eight scenarios

All use amoxicillin 500 mg (pack of 10); recipient `phc-01-01`, parent `chc-01`, warehouse `wh-01`. Usage is 20/100/400 units per day at PHC/CHC/warehouse. Policy defaults: each source protects 21 days of its own use; 60 days of remaining shelf life are needed at receipt; readings older than 7 days need verification; a transfer targets 30 days of cover.

| ID | Injected problem | Correct answer |
|---|---|---|
| `s01-clean-transfer` | PHC has 2 days of cover after an overdue order | Confirmed, **critical**; CHC (900) and warehouse (3600) both eligible, need 560. Rejecting one still leaves another |
| `s02-demand-spike` | PHC usage tripled for 2 weeks (20 → 60/day) | Confirmed, **high** (5 days); need 1500 exceeds CHC's 900, so **split sourcing** |
| `s03-stale-source` | CHC's reading is 12 days old; physically it holds 1500, not 3000 | CHC **needs verification** (reported 900, truly **0**); warehouse eligible. Cause: under-supply (distribution imbalance) |
| `s04-near-expiry` | 2500 of the CHC's 4900 units expire in 25 days | CHC gives **300** (not the naive 2800); warehouse 3600 |
| `s05-reserved-stock` | 800 of the CHC's 3000 are committed to a programme | CHC gives **100** (not 900) |
| `s06-no-feasible-source` | PHC out of stock; CHC below its protected level; warehouse stocked out, state order 30 days late | **Escalate**: nothing can be redistributed |
| `s07-false-alarm` | PHC's 9-day-old reading says 40, but a 600-unit order was received 6 days ago and never recorded | **Alert needing verification**, not a shortage (physically ~460, 23 days of cover). Acting would move stock needlessly |
| `s08-quarantined-batch` | 2800 of the CHC's 5100 units are quarantined | CHC gives **200** (not 3000) |

Run `make scenarios` to list them, `python -m aushadhi_relay.synth truth --scenario <id>` for the full answer key, and `make seed SCENARIO=<id>` to load one into the dev database.

## How ground truth is guaranteed correct

Two independent paths, compared by tests:

1. **By construction:** the numbers in each scenario were worked out by hand and written as literals (the arithmetic is in the module docstring and scenario descriptions).
2. **By oracle:** `tests/synth_oracle.py` re-derives every number from the raw generated records with separately written, deliberately simple code.

`tests/test_synth_scenarios.py` fails if they disagree. It also checks that the world actually *contains evidence* for each stated root cause (an overdue open order, a receipt newer than the reading, a recent consumption jump), that the candidate-source set is exactly what the answer key lists, and that injecting a scenario does not disturb unrelated facilities. Four scenarios additionally have hand-pinned numbers.

**Mutation-checked:** we deliberately broke two scenarios (made a near-expiry batch fresh; made a stale reading fresh) and confirmed the right tests failed, so the checks can detect errors.

## Known limitations (honest list)

- **Circularity risk.** The oracle and the later production calculators (M2) implement the same *policy definitions*. They are independent implementations, but both encode our assumptions. If the policy is wrong, both are wrong consistently.
- **Defects we thought of.** Real data has failure modes we have not imagined. Eight scenarios cannot cover that; M7 adds more and randomised variants.
- **One medicine, one recipient** in the scenarios. Baseline data covers 30 medicines, but injected problems all use amoxicillin at `phc-01-01` so numbers stay checkable by hand.
- **Collapsed reserve rule.** "Minimum reserve + expected use until resupply" is one number (`source_protect_days = 21`) here. The M3 policy engine is finer-grained.
- **No transport, no cold chain.** Distance, vehicles, and cold-chain handling of oxytocin, insulin and vaccines are not modelled yet (transport arrives with M5).
- **Weekly consumption only**, aligned to the same weeks for all facilities.
- **Synthetic rules.** Thresholds are invented and labelled (D-016); real rules would replace them as data.
