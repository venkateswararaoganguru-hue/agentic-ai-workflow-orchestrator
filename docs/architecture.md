# Architecture

This document describes how the orchestrator is put together, why the
boundaries are where they are, and what it deliberately does not do.
It is a portfolio implementation on **synthetic data only** — not
employer code, and it contains no real customer records.

## Request flow

```text
POST /run ─► injection guardrail ─► planner ─► executor ─► answer composer
                  │ blocked            │            │  per step:
                  ▼                    │            │   RBAC check
            blocked result             │            │   sensitive? ─► pause
            + audit event              │            │   tool call (retries)
                                       ▼            ▼
                                  ordered plan   session context + audit log
POST /approve ─► resume a paused run (staff roles only)
GET /tools, GET /health, GET /sessions/{id}/audit ─► introspection
```

## Components

| Module | Responsibility |
|---|---|
| `app/main.py` | FastAPI surface: `/health`, `/tools`, `/run`, `/approve`, `/sessions/{id}/audit`. Thin — all behaviour lives in the engine. |
| `app/engine.py` | `Orchestrator`: guardrail check, planning, step execution with retries, approval pausing/resuming, answer composition, audit events. |
| `app/planner.py` | `Planner` protocol, the deterministic rule-based `DeterministicPlanner` (default), and `LLMPlannerAdapter` — the seam where a LangChain / Azure OpenAI / Bedrock planner plugs in. |
| `app/tools.py` | `Tool` / `ToolRegistry` plus the tools themselves: BM25 `knowledge_search` with citations, AST-based safe `calculator`, synthetic ticket lookup/create/update, role-restricted record lookup, extractive `summarize`. |
| `app/safety.py` | Prompt-injection pattern detection and PII redaction (SSN, card, email, phone), applied to answers, step outputs, and audit details. |
| `app/models.py` | Pydantic contracts: `Plan`, `PlanStep`, `StepResult`, `RunResult`, `AuditEvent`, run/step status enums. |
| `app/data.py` | Synthetic policy documents and ticket/record fixtures, each document carrying the roles allowed to see it. |
| `app/cli.py` | Offline end-to-end demo (`python -m app.cli`). |

## Design decisions

- **The planner is replaceable, the safety layer is not.** Whether a
  plan comes from rules or an LLM, it still passes the same RBAC check,
  approval gate, redaction, and audit path in the executor. A model
  can propose; it cannot bypass.
- **Tools declare their own policy.** Each registry entry states its
  parameters, required roles, and whether it is sensitive, so adding a
  tool cannot silently skip authorization or approval.
- **Failures are data.** A failed step returns a structured
  `StepResult` with status, attempts, and error after retries; later
  steps still run and the run result explains what happened.
- **Deterministic by default.** The rule-based planner makes the whole
  system reproducible offline with no API keys, which is what makes
  the 18-test suite meaningful in CI. The LLM adapter is an interface,
  not a claim that a live model is wired up.
- **No `eval()` anywhere.** The calculator walks an AST allow-list
  (arithmetic only, capped exponents) instead of evaluating strings.

## Limitations

- Session context and the audit log are in-memory; a restart loses
  them. Production would persist both (and sign audit events).
- Injection/PII detection is pattern-based defence-in-depth, not a
  guarantee against novel phrasings or obfuscated PII.
- Roles are a flat ladder (`viewer` < `agent` < `compliance`/`admin`);
  real deployments need group/attribute-based policy.
- BM25 over a handful of synthetic documents stands in for hybrid
  retrieval over a real corpus; ranking quality here proves the
  plumbing, not retrieval performance.
