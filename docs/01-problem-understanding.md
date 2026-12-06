# 01. Problem Understanding

> Status: Draft v0.1. Facts marked **[VERIFY]** are my domain assumptions and must be checked with real sources before we rely on them.

## 1. The task in one paragraph

A public health facility (say, a PHC) runs short of a medicine. Today a person has to work out whether the shortage is real, why it happened, who nearby has spare stock, whether they are *allowed* to move it, who must approve, how to get it there, and whether it actually arrived. That information is scattered across inventory screens, consumption reports, procurement records, documents, and phone calls.

**Aushadhi Relay is an agent that owns that whole chain for one shortage at a time.** Its unit of work is a **shortage case** that stays open until the medicine is verifiably received, or until an authorised human closes it as unresolved.

## 2. The key distinction: monitoring vs. resolving

| Inventory monitoring (already exists, e.g. DVDMS/e-Aushadhi **[VERIFY]**) | Shortage resolution (what we build) |
|---|---|
| "Stock of drug X at PHC-7 is 40 units" | "PHC-7 will run out in 3 days. CHC-2 has 600 spare units, 400 of them safely transferable. Here is the request for the CMO's approval." |
| Answers *what is the number?* | Answers *what should be done, by whom, and did it work?* |
| Stateless snapshot | Long-running, stateful process |
| Reports | Acts, within authority limits, and follows up |

This is why the project is "agentic" and not a dashboard: the value is in the **multi-step, stateful, tool-using, human-coordinating** behaviour.

## 3. The five questions (from the brief) mapped to system stages

| # | Question | Stage | Mostly done by |
|---|---|---|---|
| 1 | What is the shortage, how urgent? | **Assess** | Deterministic code (days-of-cover, thresholds) |
| 2 | Why is it happening? | **Investigate** | LLM agent reading records and docs, with code-computed evidence |
| 3 | Where can we get it, via an authorised, feasible route? | **Source + Plan** | Deterministic eligibility + quantity maths, LLM compares and explains trade-offs |
| 4 | What actions and approvals are needed? | **Coordinate** | Policy rules decide *who* approves; LLM drafts the request; humans approve |
| 5 | Was it actually resolved? | **Verify** | Receipt confirmation + reconciliation (code), exceptions loop back to Plan |

## 4. Who is involved and who holds authority

| Actor | Role in a case | Can the agent act for them? |
|---|---|---|
| Facility pharmacist / inventory officer | Reports shortage, verifies stock, confirms receipt | No. Agent asks, they confirm |
| District supply coordinator (**primary user**) | Oversees cases, reviews recommendations | No. Agent recommends |
| District warehouse staff | Verify stock, dispatch | No. Agent requests |
| Medical officer / facility admin | Reviews operational need at source facility | No |
| Authorised district/state official | **Approves transfers** | **Never**. Hard rule |
| Transport/logistics | Moves the medicine | Agent coordinates only |
| State-level admin | Monitors recurring shortages | Read-only reports |

**Design consequence:** the agent's permission model is "read, compute, draft, notify, track". Every state-changing, consequential action sits behind a human gate.

## 5. Domain glossary (working definitions) **[VERIFY all]**

- **PHC / CHC / District Hospital**: Primary / Community Health Centre / district-level hospital.
- **District warehouse (CMS)**: district-level store feeding facilities.
- **UPMSCL**: state-level procurement/distribution body in Uttar Pradesh.
- **DVDMS / e-Aushadhi**: government inventory and distribution management platform(s). We do **not** assume API access.
- **EDL**: Essential Drugs List. Which medicines each facility tier is meant to stock.
- **Batch**: units of a medicine with a shared expiry date. Stock must be tracked per batch, not just per medicine.
- **Days of cover**: usable stock ÷ average daily consumption.
- **Reorder / minimum level**: threshold below which replenishment should be raised.
- **Indent**: a formal request for stock from a higher/other node. **Transfer/issue**: the movement itself.
- **Stock-out**: zero usable stock. **Near-expiry**: stock whose remaining shelf life is below a policy threshold.

## 6. The hard parts (where the real engineering is)

1. **Data trust.** Stock numbers can be stale, wrong, or "physically present but unusable" (expired, quarantined, reserved). Every datum needs a source, a timestamp, and a confidence. The system must say "I don't know" and ask for verification rather than guess.
2. **Constrained decision-making.** A transfer must not create a new shortage at the source. Quantity depends on reserves, commitments, consumption during transit, expiry, and policy limits.
3. **Policy compliance.** Who can approve what depends on administrative rules we must model as data, not hard-code, and must be able to cite.
4. **Long-running state.** A case lives for hours or days across human responses. State must be durable and resumable, and events can arrive out of order.
5. **Failure is normal.** Rejections, partial dispatch, quantity mismatches, delays, stale stock found on arrival. The "happy path" is the minority of the design.
6. **Accountability.** Every recommendation must trace back to evidence, rules, and an approver.
7. **Safety.** Prompt injection from documents, hallucinated quantities, over-eager autonomy. The agent must be structurally unable to do the dangerous things, not merely told not to.

## 7. Honest take: where an LLM helps and where it must not

| Use the LLM for | Do **not** use the LLM for |
|---|---|
| Reading messy text (reports, circulars, notes) and extracting facts | Arithmetic: days of cover, transfer quantity, expiry checks |
| Hypothesising causes and linking evidence | Deciding eligibility against rules |
| Comparing options and explaining trade-offs in plain language | Approving anything |
| Drafting requests and messages | Being the system of record for state |
| Deciding *which investigation step to do next* | Silently filling gaps in missing data |

Rule of thumb for this project: **LLM proposes, code verifies, human approves.**

## 8. Scope reminders (from the brief)

**In:** shortage identification, investigation, source discovery, feasibility, recommendation, approval support, transfer coordination, delivery monitoring, exceptions, reporting, district-level focus.
**Out:** clinical decisions, patient prioritisation, autonomous approval or procurement, replacing DVDMS, pharma QA, claiming integration without verified access.

## 9. Assumptions and open risks

| ID | Assumption / risk | Impact if wrong | Mitigation |
|---|---|---|---|
| A1 | We will **not** get real DVDMS data or API access for the foreseeable build | Cannot validate on real data | Synthetic data behind an adapter interface; design for later swap |
| A2 | Real UP transfer rules (approval hierarchy, limits) are not fully known to us | Policy engine encodes wrong rules | Policy as editable data; label synthetic rules clearly; get a domain reviewer |
| A3 | Facility data is incomplete and delayed | Bad recommendations | Freshness/confidence on every datum; "needs verification" state |
| A4 | Sending government supply data to a hosted LLM API may be restricted | Cannot deploy as designed | Keep LLM behind an interface; design so a self-hosted model can be swapped in; no patient data ever |
| A5 | Users have low connectivity and may prefer WhatsApp/SMS/phone over a web app | UI-only design fails adoption | Notification channel is an abstraction; web UI is not the only surface |
| A6 | Demo success can hide poor real-world quality | False confidence | Baseline comparison + scenario eval suite (see §12 of brief) |
