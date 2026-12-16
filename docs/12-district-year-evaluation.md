# 12. District-year evaluation: the rules on a realistic simulated year

Decision: D-059. Code: `synth/year.py` (the simulator), `evals/year.py` (the scoring). Reproduce: `make eval-year` (about 90 seconds, no network, no LLM).

## What this is

A district of 31 facilities and 30 medicines run day by day for a warm-up plus a year. Shortages **emerge** from seasons (diarrhoea and fever in the monsoon, chest illness in winter), weekday patterns, heavy-tailed facility sizes, weekly reordering against the parent facility, suppliers that deliver late or short, block-level outbreaks, and batches that expire. The simulator knows the **physical** truth (what was on every shelf, what patients were turned away). The system under test sees only a **reported** version of it: readings that are days old or missing, count errors, deliveries nobody entered, and field notes in English and Hinglish.

Because the cause of each stock-out is recorded by the process that created it, the answer key does not come from the rules being scored. A test (`tests/test_year_sim.py`) fails if the simulator ever imports the classifier or planner, and another checks that every unit is accounted for (initial stock plus supplier deliveries equals dispensed plus expired plus on hand plus in transit, exactly).

## What was measured, on three seeds

The real deterministic core (`assess_shortage`, `infer_root_cause`, `plan_case`) was run on every facility-medicine pair at every Monday snapshot (about 44,000 per year). No agent or model was used.

| Measure | Seed 7 | Seed 11 | Seed 23 |
|---|---|---|---|
| Stock-outs (patients turned away, material) | 370 | 395 | 263 |
| Near-misses (cover under 3 days, nobody turned away) | 1,506 | 1,417 | 1,522 |
| Alerts raised in the year | 3,003 | 2,903 | 2,845 |
| **Warned a week or more before the stock-out** | 22.7% | 23.5% | 29.3% |
| Warned, but under a week ahead | 9.2% | 15.2% | 12.9% |
| **Only caught while it was already happening** | 63.5% | 57.7% | 53.2% |
| Missed entirely | 4.6% | 3.5% | 4.6% |
| Median warning time (days) | 0 | 0 | 0 |
| **Alerts that preceded or accompanied a stock-out** | 20.9% | 24.4% | 16.1% |
| Alerts that matched a near-miss | 30.6% | 26.2% | 29.5% |
| Alerts on pairs with neither | 48.5% | 49.4% | 54.4% |
| Unexplained false alarms, per healthy pair-week | 2.53% | 2.51% | 2.45% |
| **Wrong readings (a delivery never entered) that the core called a confirmed shortage** | 76.7% | 72.8% | 74.5% |
| Root cause right, all stock-outs | 49.7% | 52.1% | 40.2% |
| Root cause right, where the truth had a dominant cause | 42.3% | 45.2% | 33.9% |
| **Plans that were safe against the shelf** | 98.7% | 98.7% | 98.5% |
| Plans that drew on stock that was not there | 0.7% | 0.7% | 1.0% |
| Plans that would have left the source short | 0.6% | 0.7% | 0.5% |

The three seeds agree closely, so these are properties of the rules on this kind of data, not a lucky draw.

## What it says about the system

1. **Warning is the weak point.** Most stock-outs are noticed only once they are under way; the typical warning is zero days. The rules look at cover now, not at where cover is heading.
2. **Half the alerts lead nowhere.** About 50 alerts a week against roughly 7 genuine stock-outs a week is a lot for a district officer. Ranking and thresholds matter more than adding alerts.
3. **A fresh, wrong reading is believed.** About three in four faulty readings produced a confirmed shortage with no verification step. The rules catch one kind of record problem (a receipt dated after the last count) and miss miscounts and unentered deliveries.
4. **Cause naming over-claims.** When the true answer was "no dominant cause", the rules usually still named one (most often delayed replenishment). Naming nothing is sometimes the correct answer.
5. **The plans themselves are sound.** Almost all would have been safe against what was physically on the shelf. The few that were not drew on stock that existed only in the reports.

## What this does not show

- **No language model was involved.** This is the baseline the agents must beat, not a score for them. Measuring the investigator and planner on these cases needs an OpenRouter key, network access to `openrouter.ai`, and budget; a sample of cases would cost cents to a few dollars against the $4 cap.
- **The simulator's assumptions are mine.** Lead times, reorder points, outbreak sizes and error rates are invented and unvalidated. A real district would differ, and the absolute numbers would too. The three seeds show the result is stable under *this* model, not that the model is right.
- **Weekly sampling.** The core is run each Monday, so a warning is at best accurate to a week. A daily run would show earlier warnings.
- **"Cause" is defined by effect size.** For each stock-out the simulator compares the units attributable to an outbreak, to a backordered indent, and to stock sitting upstream, and takes the largest above a floor; otherwise the cause is "none". Other reasonable definitions would give different truth labels.
- **Plan safety uses my floor.** A plan counts as unsafe if it leaves a source under 7 days of its true use. That is a judgement, not policy.
- **Synthetic, and not field truth.** Nothing here says how the system would do in a real district.

## Using the same data in the app

```bash
make seed-year WEEK=31        # week 31 of the seed-7 year: peak monsoon, many ORS stock-outs
SIMULATED_NOW=2026-08-03T08:00:00+00:00 make run
```

`seed` prints the date to use and the stock-outs that begin around it, with their true causes, so you can report one and compare what the system says with what actually happened.

## Pass marks

None are set yet (D-059): they will be chosen by the owner after reading this, not tuned to make the numbers pass.
