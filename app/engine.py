"""Workflow engine: guardrails -> plan -> execute -> answer, with audit.

Execution semantics:
- Prompt-injection patterns block the run before planning.
- Each step is RBAC-checked against the tool's required roles.
- Sensitive steps pause the run as ``pending_approval`` until ``approve()``
  is called; remaining steps then continue.
- Failed steps retry up to ``max_retries`` times with structured results.
- Every event is appended to a per-session audit log (PII-redacted).
- Session context (e.g. last ticket ID) carries across turns.
"""

from __future__ import annotations

from typing import Any

from .models import (
    AuditEvent,
    Plan,
    RunResult,
    RunStatus,
    StepResult,
    StepStatus,
)
from .planner import DeterministicPlanner, Planner
from .safety import detect_injection, redact_obj, redact_pii
from .tools import ToolRegistry, build_registry

APPROVER_ROLES = {"agent", "compliance", "admin"}


class Orchestrator:
    def __init__(
        self,
        registry: ToolRegistry | None = None,
        planner: Planner | None = None,
        max_retries: int = 2,
    ) -> None:
        self.registry = registry or build_registry()
        self.planner: Planner = planner or DeterministicPlanner()
        self.max_retries = max_retries
        self._sessions: dict[str, dict[str, Any]] = {}
        self._audit: dict[str, list[AuditEvent]] = {}
        self._pending: dict[str, dict[str, Any]] = {}

    # -- session / audit helpers -------------------------------------------
    def _session(self, session_id: str) -> dict[str, Any]:
        return self._sessions.setdefault(session_id, {"turns": [], "context": {}})

    def _log(self, session_id: str, run_id: str, event: str, detail: dict[str, Any]) -> None:
        self._audit.setdefault(session_id, []).append(
            AuditEvent(session_id=session_id, run_id=run_id, event=event, detail=redact_obj(detail))
        )

    def audit(self, session_id: str) -> list[AuditEvent]:
        return list(self._audit.get(session_id, []))

    # -- main entry points ---------------------------------------------------
    def run(self, session_id: str, message: str, role: str = "viewer") -> RunResult:
        session = self._session(session_id)
        result = RunResult(session_id=session_id, status=RunStatus.COMPLETED)
        self._log(session_id, result.run_id, "run_started",
                  {"role": role, "message": redact_pii(message)})

        injection = detect_injection(message)
        if injection:
            result.status = RunStatus.BLOCKED
            result.intent = "blocked"
            result.flags = [f"prompt_injection:{name}" for name in injection]
            result.answer = (
                "This request was blocked by the prompt-injection guardrail "
                f"({', '.join(injection)}). Please rephrase as a normal request."
            )
            self._log(session_id, result.run_id, "run_blocked", {"flags": result.flags})
            session["turns"].append({"role": role, "message": redact_pii(message), "status": "blocked"})
            return result

        plan = self.planner.plan(message, role, session["context"])
        result.plan = plan
        result.intent = plan.intent
        self._log(session_id, result.run_id, "plan_created",
                  {"intent": plan.intent, "tools": [s.tool for s in plan.steps]})
        self._execute(result, plan, start_index=0, role=role, approved=False)
        session["turns"].append({"role": role, "message": redact_pii(message), "status": result.status.value})
        return result

    def approve(self, run_id: str, approver_role: str = "agent") -> RunResult:
        """Resume a run paused at a sensitive step. Approver must be staff."""
        pending = self._pending.get(run_id)
        if pending is None:
            raise KeyError(f"no pending run with id {run_id!r}")
        if approver_role not in APPROVER_ROLES:
            raise PermissionError(f"role {approver_role!r} may not approve sensitive actions")
        result: RunResult = pending["result"]
        plan: Plan = pending["plan"]
        self._log(result.session_id, run_id, "approval_granted", {"approver_role": approver_role})
        del self._pending[run_id]
        # Drop the placeholder pending step result; it is re-executed now.
        result.steps = [s for s in result.steps if s.status != StepStatus.PENDING_APPROVAL]
        self._execute(result, plan, start_index=pending["next_index"],
                      role=pending["role"], approved=True)
        return result

    # -- execution -----------------------------------------------------------
    def _execute(self, result: RunResult, plan: Plan, start_index: int,
                 role: str, approved: bool) -> None:
        session = self._session(result.session_id)
        for index in range(start_index, len(plan.steps)):
            step = plan.steps[index]
            tool = self.registry.get(step.tool)
            if tool is None:
                result.steps.append(StepResult(step_id=step.step_id, tool=step.tool,
                                               status=StepStatus.FAILED,
                                               error=f"unknown tool {step.tool!r}"))
                continue

            if tool.required_roles is not None and role not in tool.required_roles:
                result.steps.append(StepResult(
                    step_id=step.step_id, tool=step.tool, status=StepStatus.DENIED,
                    error=f"role {role!r} may not use {step.tool} "
                          f"(requires {sorted(tool.required_roles)})",
                ))
                self._log(result.session_id, result.run_id, "step_denied",
                          {"tool": step.tool, "role": role})
                continue

            if tool.sensitive and not approved:
                result.steps.append(StepResult(step_id=step.step_id, tool=step.tool,
                                               status=StepStatus.PENDING_APPROVAL))
                result.status = RunStatus.PENDING_APPROVAL
                result.answer = (
                    f"Step '{step.tool}' is a sensitive action and is paused "
                    f"pending human approval (run_id={result.run_id})."
                )
                self._pending[result.run_id] = {
                    "result": result, "plan": plan, "next_index": index,
                    "role": role,
                }
                self._log(result.session_id, result.run_id, "approval_requested",
                          {"tool": step.tool, "arguments": step.arguments})
                return

            arguments = self._resolve_arguments(step.arguments, result)
            step_result = self._run_step(step.step_id, tool.name, tool.handler, arguments)
            result.steps.append(step_result)
            self._log(result.session_id, result.run_id,
                      "step_succeeded" if step_result.status == StepStatus.SUCCEEDED else "step_failed",
                      {"tool": step.tool, "attempts": step_result.attempts,
                       "error": step_result.error})
            if step_result.status == StepStatus.SUCCEEDED:
                self._update_context(session, step.tool, step_result.output)

        self._finalize(result)

    def _resolve_arguments(self, arguments: dict[str, Any], result: RunResult) -> dict[str, Any]:
        """Inject prior step output where a step declares ``from_step_tool``."""
        args = dict(arguments)
        source_tool = args.pop("from_step_tool", None)
        if source_tool and not args.get("text"):
            for prior in reversed(result.steps):
                if prior.tool == source_tool and prior.status == StepStatus.SUCCEEDED:
                    args["text"] = " ".join(
                        hit["text"] for hit in prior.output.get("results", [])
                    )
                    break
        return args

    def _run_step(self, step_id: str, tool_name: str, handler, arguments: dict[str, Any]) -> StepResult:
        last_error: str | None = None
        for attempt in range(1, self.max_retries + 2):
            try:
                output = handler(arguments)
                return StepResult(step_id=step_id, tool=tool_name,
                                  status=StepStatus.SUCCEEDED, attempts=attempt,
                                  output=redact_obj(output))
            except Exception as exc:  # tool errors are data, not crashes
                last_error = f"{type(exc).__name__}: {exc}"
        return StepResult(step_id=step_id, tool=tool_name, status=StepStatus.FAILED,
                          attempts=self.max_retries + 1, error=last_error)

    def _update_context(self, session: dict[str, Any], tool: str, output: dict[str, Any]) -> None:
        context = session["context"]
        ticket = output.get("ticket") if isinstance(output, dict) else None
        if ticket and ticket.get("ticket_id"):
            context["last_ticket_id"] = ticket["ticket_id"]
        if tool == "knowledge_search" and output.get("citations"):
            context["last_citations"] = output["citations"]

    def _finalize(self, result: RunResult) -> None:
        statuses = {s.status for s in result.steps}
        if StepStatus.DENIED in statuses and not (statuses & {StepStatus.SUCCEEDED}):
            result.status = RunStatus.DENIED
        elif StepStatus.FAILED in statuses and not (statuses & {StepStatus.SUCCEEDED}):
            result.status = RunStatus.FAILED
        else:
            result.status = RunStatus.COMPLETED
        result.citations = sorted({
            citation
            for step in result.steps
            for citation in step.output.get("citations", [])
        })
        result.answer = redact_pii(self._compose_answer(result))
        self._log(result.session_id, result.run_id, "run_finished",
                  {"status": result.status.value, "citations": result.citations})

    @staticmethod
    def _compose_answer(result: RunResult) -> str:
        parts: list[str] = []
        for step in result.steps:
            out = step.output
            if step.status == StepStatus.DENIED:
                parts.append(f"Access denied: {step.error}.")
            elif step.status == StepStatus.FAILED:
                parts.append(f"Step '{step.tool}' failed: {step.error}.")
            elif step.tool == "knowledge_search":
                hits = out.get("results", [])
                if hits:
                    top = hits[0]
                    parts.append(f"{top['text']} {top['citation']}")
                else:
                    parts.append("No matching guidance found in the synthetic policy corpus.")
            elif step.tool == "summarize" and out.get("summary"):
                parts.append(f"Summary: {out['summary']}")
            elif step.tool == "calculator":
                parts.append(f"{out['expression']} = {out['result']}.")
            elif step.tool == "ticket_lookup":
                if out.get("found"):
                    t = out["ticket"]
                    parts.append(
                        f"Ticket {t['ticket_id']} is '{t['status']}' "
                        f"({t['subject']}), assigned to {t['assignee']}."
                    )
                else:
                    parts.append(f"Ticket {out['ticket_id']} was not found.")
            elif step.tool == "create_ticket" and out.get("created"):
                t = out["ticket"]
                parts.append(f"Created ticket {t['ticket_id']} ('{t['subject']}'), status '{t['status']}'.")
            elif step.tool == "update_ticket":
                if out.get("updated"):
                    t = out["ticket"]
                    parts.append(f"Ticket {t['ticket_id']} updated to '{t['status']}'.")
                else:
                    parts.append(f"Ticket {out['ticket_id']} was not found; nothing updated.")
            elif step.tool == "restricted_record_lookup":
                if out.get("found"):
                    parts.append(f"Restricted record {out['record']['record_id']}: {out['record']['summary']}")
                else:
                    parts.append(f"Record {out['record_id']} was not found.")
        return " ".join(parts) if parts else "No steps were executed."
