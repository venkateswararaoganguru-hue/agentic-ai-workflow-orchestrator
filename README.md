# Agentic AI Workflow Orchestrator

A compact, production-style **agent workflow engine**: an intent router/planner
turns a request into a multi-step plan, a typed tool registry executes each
step with retries, sensitive actions pause for **human approval**, and every
step is written to an **audit log** — with prompt-injection blocking, PII
redaction, and role-based access control (RBAC) built into the execution path.

Built by [Venkateswararao Ganguru](https://github.com/venkateswararaoganguru-hue),
Senior AI/ML Engineer, as a portfolio implementation of the agentic-AI patterns
in enterprise assistant work: multi-step agent workflows, tool calling, task
routing/orchestration, conversational context, citation-based answers, and
RBAC / PII / prompt-injection defenses.

> **Honest scope.** This is a portfolio implementation using **synthetic data
> only** — it is not employer code or data, and it contains no real customer
> records. The default planner is **deterministic and rule-based; no live LLM
> is required or claimed**. A provider-agnostic LLM adapter interface is
> included so a real LangChain / Azure OpenAI / Amazon Bedrock planner can be
> plugged in (see below), but out of the box everything runs offline and the
> tests are fully reproducible.

## Problem

Enterprise assistants fail in predictable ways when an LLM is wired straight to
tools: hallucinated tool names, sensitive writes with no approval, restricted
data leaking to the wrong role, PII landing in logs, and no audit trail when
something goes wrong. This project implements the orchestration layer that
prevents those failures, independent of which model (if any) produces the plan.

## Architecture

```mermaid
flowchart LR
    U[User / API client] --> API[FastAPI<br/>/run /approve /audit]
    API --> G{Injection<br/>guardrail}
    G -- blocked --> B[Blocked response<br/>+ audit event]
    G -- ok --> P[Planner<br/>deterministic default<br/>or LLM adapter]
    P --> E[Executor<br/>retries · structured results]
    E --> R{RBAC check<br/>per tool}
    R -- denied --> D[Denied step]
    R -- ok --> S{Sensitive<br/>action?}
    S -- yes --> H[Pause: pending_approval]
    H -- POST /approve --> E
    S -- no --> T[Typed tool registry]
    T --> K[knowledge_search<br/>BM25 + citations]
    T --> C[calculator<br/>safe AST]
    T --> TK[ticket lookup/create/update<br/>synthetic records]
    T --> RR[restricted_record_lookup<br/>compliance/admin]
    T --> SUM[summarize<br/>extractive]
    E --> A[Answer composer<br/>citations · PII redaction]
    E --> L[(Session context<br/>+ audit log)]
```

## Implemented features

- **Planner / intent router** — detects one or more intents per message
  (knowledge, calculation, ticket lookup/create/update, restricted record,
  summarize) and emits an ordered multi-step plan. Conversational context is
  carried across turns (e.g. "what about that ticket?" reuses the last ticket).
- **Typed tool registry** — each tool declares parameters, required roles, and
  whether it is sensitive. `GET /tools` exposes the registry for introspection.
- **Executor with retries** — per-step retry (default 2 retries), structured
  `StepResult` (status, attempts, output, error); tool failures are data, not
  crashes, and later steps still run.
- **Tools over synthetic data**
  - `knowledge_search`: BM25 ranking over synthetic policy documents, filtered
    by the requester's role, returning **citations** like `[POL-002 §3.4]`.
  - `calculator`: AST-based arithmetic evaluator — no `eval()`, no names,
    calls, or attributes; exponent size is capped.
  - `ticket_lookup` / `create_ticket` / `update_ticket`: synthetic ticket store.
  - `restricted_record_lookup`: compliance/admin only.
  - `summarize`: extractive summarizer over retrieved passages.
- **Safety in the execution path**
  - Prompt-injection detection (ignore-instructions, reveal-system-prompt,
    policy override, jailbreak, exfiltration patterns) blocks the run before
    planning and records the flag.
  - PII redaction (SSN, card, email, phone) applied to answers, step outputs,
    and audit details.
  - **Human-approval gate**: sensitive tools (`create_ticket`, `update_ticket`)
    pause the run as `pending_approval`; only staff roles (`agent`,
    `compliance`, `admin`) can approve via `POST /approve`, after which
    execution resumes.
  - **RBAC**: restricted tools and restricted documents are denied/filtered by
    role (`viewer` < `agent` < `compliance`/`admin`).
- **Audit log** — every run start, plan, step outcome, denial, approval, and
  finish is appended per session and readable via the API.
- **FastAPI service + CLI demo + pytest suite** (18 tests) + Dockerfile.

## Quickstart

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
pip install pytest httpx        # for tests

python -m app.cli               # end-to-end demo on synthetic data
python -m pytest -q             # test suite
uvicorn app.main:app --reload   # API on http://127.0.0.1:8000
```

Or with Docker:

```bash
docker build -t agentic-ai-workflow-orchestrator .
docker run --rm -p 8000:8000 agentic-ai-workflow-orchestrator
```

## API examples

```bash
curl -s localhost:8000/health

# Cited knowledge answer
curl -s -X POST localhost:8000/run -H 'Content-Type: application/json' -d '{
  "session_id": "demo-1",
  "message": "How do I appeal a benefits decision and request a fair hearing?",
  "role": "viewer"
}'

# Multi-step: summarize policy + calculate
curl -s -X POST localhost:8000/run -H 'Content-Type: application/json' -d '{
  "session_id": "demo-1",
  "message": "Summarize the appeals policy and calculate 1200 * 0.15",
  "role": "viewer"
}'

# Sensitive action pauses for approval
curl -s -X POST localhost:8000/run -H 'Content-Type: application/json' -d '{
  "session_id": "demo-1",
  "message": "Create a ticket for a document upload problem",
  "role": "agent"
}'
# -> {"status": "pending_approval", "run_id": "run-...", ...}

curl -s -X POST localhost:8000/approve -H 'Content-Type: application/json' -d '{
  "run_id": "run-...",
  "approver_role": "agent"
}'

# Audit trail for the session
curl -s localhost:8000/sessions/demo-1/audit
```

Example response (abridged):

```json
{
  "run_id": "run-1a2b3c4d5e6f",
  "session_id": "demo-1",
  "status": "completed",
  "intent": "knowledge",
  "answer": "An applicant who disagrees with a benefits decision may request a fair hearing within 90 days of the notice date. ... [POL-002 §3.4]",
  "citations": ["[POL-002 §3.4]"],
  "steps": [{"tool": "knowledge_search", "status": "succeeded", "attempts": 1}]
}
```

## Plugging in a real LLM / LangChain planner

The planner is an interface (`app/planner.py`). `LLMPlannerAdapter` accepts any
callable `(prompt: str) -> dict` returning
`{"intent": ..., "steps": [{"tool": ..., "arguments": {...}}]}`, and validates
every proposed step against the tool registry — an unknown/hallucinated tool
name is rejected before execution. Wiring a LangChain chat model is therefore
a small, isolated change:

```python
# Illustrative wiring (not a dependency of this repo):
from langchain_openai import AzureChatOpenAI          # or langchain_aws.ChatBedrock
from app.engine import Orchestrator
from app.planner import LLMPlannerAdapter
from app.tools import build_registry

registry = build_registry()
model = AzureChatOpenAI(...)  # deployment, endpoint, credentials from env/secret store

def llm_client(prompt: str) -> dict:
    return model.with_structured_output(PlanSchema).invoke(prompt).model_dump()

orchestrator = Orchestrator(registry=registry,
                            planner=LLMPlannerAdapter(llm_client, registry))
```

The executor, RBAC, approval gate, redaction, and audit log are unchanged —
which is the point: safety properties hold regardless of planner quality.
Each registry tool can likewise be wrapped as a LangChain `StructuredTool`
using its declared name/description/parameters if a LangChain agent executor
is preferred over this engine.

## Production considerations (design)

Implemented here: guardrails in the execution path, approval gate, RBAC,
redaction, retries, structured results, audit log, health endpoint, container
image with healthcheck, deterministic tests.

Designed, not implemented in this portfolio repo:

- **Auth**: derive role/identity from an OIDC/JWT token instead of the request
  body; scope approvals to the approver's team; sign approval actions.
- **State**: move sessions, pending approvals, tickets, and audit events to
  Postgres/Redis with TTLs; make approval resume idempotent across replicas.
- **Observability**: OpenTelemetry traces per step; LangSmith (or equivalent)
  tracing/evals for the LLM planner; alerting on block/deny rates.
- **Evaluation**: golden-set routing accuracy, citation-grounding checks, and
  red-team prompt suites in CI before planner/model changes ship.
- **Deployment**: container on AKS (or ECS) behind an API gateway with rate
  limits, secrets in Key Vault/Secrets Manager, network policies, and
  least-privilege managed identity for any real tool backends.
- **Guardrails at scale**: layer a managed content-safety service and
  model-based injection/PII classifiers over the rule-based checks here.

## Project layout

```
app/
  main.py      FastAPI app (/health, /run, /approve, /sessions/{id}/audit, /tools)
  engine.py    Orchestrator: guardrails -> plan -> execute -> answer + audit
  planner.py   DeterministicPlanner + LLMPlannerAdapter interface
  tools.py     Typed tool registry; BM25 search, safe calculator, tickets, summarizer
  safety.py    Prompt-injection detection, PII redaction
  data.py      Synthetic policy documents and ticket records
  models.py    Pydantic models (Plan, StepResult, RunResult, AuditEvent)
  cli.py       CLI demo (python -m app.cli)
tests/
  test_orchestrator.py   routing, multi-step, citations, calculator safety,
                         injection, approval, RBAC, audit, retries, adapter
  test_api.py            FastAPI endpoints incl. approve flow
```

## Limitations

- In-memory state only (sessions, tickets, audit) — resets on restart.
- Rule-based planner and guardrails: transparent and testable, but narrower
  than an LLM planner / model-based safety classifiers.
- BM25 over a tiny synthetic corpus stands in for a real retrieval stack
  (embeddings/vector DB); the citation contract is the part being demonstrated.
- Roles are request-supplied for demo purposes (see Production considerations).

---

Profile: https://github.com/venkateswararaoganguru-hue
