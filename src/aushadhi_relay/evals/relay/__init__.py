"""Automated evaluation of Aushadhi Relay against `aushadhi_relay_eval_v1` (90 synthetic cases).

The harness drives the real `CaseService` (state machine, planner, verifier, human-approval gate)
against a real database inside a transaction that is rolled back after every case. It never
produces an answer of its own: every observed value is read from what the system did (its event
log, its plan, its refusals). Where the system has no behaviour to observe, the case is BLOCKED.
"""
