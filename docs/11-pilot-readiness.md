# Pilot readiness: what must be true before any real data

Status: **not ready.** The system is deployed as a public demo on synthetic data (D-054). This page turns docs/10 section 7 into gates. A gate is closed only by the evidence in its last column, not by a claim. Decision: D-057 (shadow mode, one district, stock data only).

Owner key: **E** = engineering (I can build and test it), **O** = project owner, **P** = pilot partner (the district), **E+P** = needs both.

## A. People and permission (code cannot close these)
| # | Gate | Owner | Closed by |
|---|------|-------|-----------|
| A1 | A named district and an accountable officer who agrees to a shadow pilot | O+P | Written agreement naming the officer |
| A2 | Permission to use their stock and consumption data; data-sharing agreement; no patient-level data (D-004) | O+P | Signed agreement; a data dictionary listing every field received |
| A3 | Real policy rules (reorder, transfer, escalation hours, eligibility) reviewed and signed, replacing the synthetic policy (D-016); their version recorded on each case | P+E | Signed policy file; its version appears in a case's record |
| A4 | Privacy and security review of the deployment, including where model calls go (D-012) | O+P | Written review; residency decision recorded |
| A5 | A pilot protocol with a stop rule and numeric thresholds | O+P | Signed protocol |

## B. Product gaps the evaluation found (engineering)
| # | Gate | Owner | Closed by |
|---|------|-------|-----------|
| B1 | Wrong-batch/over receipts held for a person (D-055) | E | **Done**; tests and simulator invariant |
| B2 | Requested-quantity contract (23 failing cases) | E | Decision, then all 23 cases pass and the suite is re-baselined |
| B3 | Recall status: a recalled batch is never allocated (AR-030) | E | New batch status, planner excludes it, red-team case passes |
| B4 | Approved-source registry: only registered facilities can supply (AR-088) | E | Registry table, planner honours it, case passes |
| B5 | Invalid input is refused **and someone is told** (AR-012); zero consumption is "needs verification", not "no shortage" (AR-004) | E | Both cases pass |
| B6 | Unit and pack-size conversion (AR-014) | E+P | Conversion table from the partner's real units; case passes |
| B7 | Escalation state naming (AR-021, 022, 027, 028) | E | Decision, then cases pass |
| B8 | Zero critical violations on the full relay suite after B2 to B7 | E | `make eval-relay` report committed to docs/10 |

## C. Access and audit (engineering)
| # | Gate | Owner | Closed by |
|---|------|-------|-----------|
| C1 | Per-facility access: today any signed-in user reads district-wide | E | Grants carry facility scope; API tests show a user cannot read another facility |
| C2 | Approval audit record: who approved what, on which evidence, under which policy version | E | Append-only record; export; tests |
| C3 | Separate pilot deployment, database, backups and sign-in list from the demo | E+O | Second environment; restore drill passed |
| C4 | Data import path with validation (no hand-typed stock) | E+P | Importer with rejects report; run on partner sample |

## D. Field evidence (partly engineering)
| # | Gate | Owner | Closed by |
|---|------|-------|-----------|
| D1 | Shadow log: each proposal stored next to what staff actually did | E | Table and report |
| D2 | Live-model evaluation with repeats if the LLM roles are on (about $1 to $1.5 of the $4 cap) | E+O | OpenRouter key, network to `openrouter.ai`, scored report |
| D3 | A review each week with the officer: where the system was wrong | O+P | Notes kept in the repo |

## Order of work
B2, B5 → B3, B4 → C1, C2 → B6, B7 → B8 → D1, D2 → (when A is signed) C3, C4. Each item gets a decision first and a re-baseline after.

## What "ready" would still not mean
Passing these gates makes a **shadow pilot** reasonable. It does not make the system fit to run a district's supply on its own. That claim needs the pilot's own evidence.
