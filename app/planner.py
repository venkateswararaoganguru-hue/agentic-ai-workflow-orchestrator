"""Planners: turn a user message into a multi-step tool plan.

The default planner is deterministic and rule-based — no live LLM is required
or claimed. ``LLMPlannerAdapter`` defines the provider-agnostic seam where a
real LLM planner (LangChain with Azure OpenAI, Amazon Bedrock, etc.) plugs in:
it takes any callable that returns a plan dict, validates every step against
the tool registry, and rejects unknown tools before execution.
"""

from __future__ import annotations

import re
from typing import Any, Callable, Protocol

from .models import Plan, PlanStep
from .tools import ToolRegistry

_TICKET_ID = re.compile(r"\bT-\d{3,}\b", re.I)
_RECORD_ID = re.compile(r"\bCASE-\d{3,}\b", re.I)
# An arithmetic-looking substring: digits with at least one operator.
_EXPRESSION = re.compile(r"\(?\s*-?\d+(?:\.\d+)?(?:\s*(?:\*\*|[-+*/%])\s*\(?\s*-?\d+(?:\.\d+)?\)?)+")
_STATUS_WORDS = ("open", "in_progress", "in progress", "resolved", "closed")


class Planner(Protocol):
    def plan(self, message: str, role: str, context: dict[str, Any]) -> Plan:
        ...


class DeterministicPlanner:
    """Keyword/intent router producing an ordered multi-step plan.

    Multiple intents in one message (e.g. "search the appeals policy and
    calculate 15% ...") produce multiple steps, executed in plan order.
    """

    name = "deterministic"

    def plan(self, message: str, role: str, context: dict[str, Any]) -> Plan:
        text = message.strip()
        lowered = text.lower()
        steps: list[PlanStep] = []
        intents: list[str] = []

        ticket_match = _TICKET_ID.search(text)
        ticket_id = ticket_match.group(0).upper() if ticket_match else None
        # Conversational context: "what about that ticket?" reuses the last ID.
        if ticket_id is None and "that ticket" in lowered and context.get("last_ticket_id"):
            ticket_id = str(context["last_ticket_id"])

        wants_create = bool(re.search(r"\b(create|open|raise|file)\b[^.]*\bticket\b", lowered))
        wants_update = bool(re.search(r"\b(update|mark|set|change)\b[^.]*\bticket\b", lowered)) or (
            ticket_id is not None and any(f"to {s}" in lowered for s in _STATUS_WORDS)
        )
        wants_restricted = "restricted record" in lowered or "confidential case" in lowered
        wants_ticket = ticket_id is not None and not (wants_create or wants_update)
        expression_match = _EXPRESSION.search(text)
        wants_calc = bool(re.search(r"\b(calculate|compute|what is|how much is)\b", lowered)) and bool(expression_match)
        wants_knowledge = bool(re.search(
            r"\b(policy|policies|eligibility|appeal|benefits|hearing|verification|"
            r"escalation|procedure|guidance|search|find|explain|how do|how does)\b",
            lowered,
        )) and not wants_restricted
        wants_summary = bool(re.search(r"\b(summarize|summarise|summary)\b", lowered))

        if wants_restricted:
            record_match = _RECORD_ID.search(text)
            steps.append(PlanStep(
                tool="restricted_record_lookup",
                arguments={"record_id": record_match.group(0).upper() if record_match else "CASE-9001"},
                reason="message asks for a restricted record",
            ))
            intents.append("restricted_lookup")

        if wants_knowledge:
            steps.append(PlanStep(
                tool="knowledge_search",
                arguments={"query": text, "role": role, "top_k": 3},
                reason="message asks about policy/guidance",
            ))
            intents.append("knowledge")

        if wants_calc and expression_match:
            steps.append(PlanStep(
                tool="calculator",
                arguments={"expression": expression_match.group(0).strip()},
                reason="message contains an arithmetic expression",
            ))
            intents.append("calculation")

        if wants_ticket and ticket_id:
            steps.append(PlanStep(
                tool="ticket_lookup",
                arguments={"ticket_id": ticket_id},
                reason="message references a ticket ID",
            ))
            intents.append("ticket_lookup")

        if wants_create:
            subject = re.sub(r".*?\bticket\b\s*(for|about|to)?\s*", "", text, flags=re.I).strip(" .:") or text
            steps.append(PlanStep(
                tool="create_ticket",
                arguments={"subject": subject[:200]},
                reason="message asks to create a ticket (sensitive)",
            ))
            intents.append("create_ticket")

        if wants_update and ticket_id:
            status = next((s.replace(" ", "_") for s in _STATUS_WORDS if s in lowered), "resolved")
            steps.append(PlanStep(
                tool="update_ticket",
                arguments={"ticket_id": ticket_id, "status": status},
                reason="message asks to update a ticket (sensitive)",
            ))
            intents.append("update_ticket")

        if wants_summary and wants_knowledge:
            # Summarize the retrieved passages; the engine injects the text
            # from the knowledge_search step output at execution time.
            steps.append(PlanStep(
                tool="summarize",
                arguments={"text": "", "query": text, "from_step_tool": "knowledge_search"},
                reason="message asks for a summary of the retrieved guidance",
            ))
            intents.append("summarize")

        if not steps:
            # Fallback: treat as a knowledge question so the user still gets a
            # cited answer (or an honest "no matching guidance").
            steps.append(PlanStep(
                tool="knowledge_search",
                arguments={"query": text, "role": role, "top_k": 3},
                reason="no specific intent matched; defaulting to knowledge search",
            ))
            intents.append("knowledge_fallback")

        return Plan(intent="+".join(intents), steps=steps)


class LLMPlannerAdapter:
    """Provider-agnostic adapter for an LLM-backed planner.

    ``client`` is any callable ``(prompt: str) -> dict`` returning
    ``{"intent": str, "steps": [{"tool": str, "arguments": {...}}]}``.
    In production that callable would wrap a LangChain chat model
    (Azure OpenAI / Bedrock / OpenAI) with structured output. The adapter
    validates the plan against the registry and refuses unknown tools, so a
    hallucinated tool name can never reach the executor.
    """

    name = "llm-adapter"

    def __init__(self, client: Callable[[str], dict[str, Any]], registry: ToolRegistry) -> None:
        self._client = client
        self._registry = registry

    def _prompt(self, message: str, role: str) -> str:
        tools = "\n".join(f"- {t['name']}: {t['description']}" for t in self._registry.describe())
        return (
            "You are a workflow planner. Choose tools to satisfy the request.\n"
            f"Available tools:\n{tools}\n"
            f"Requester role: {role}\nRequest: {message}\n"
            'Reply with JSON: {"intent": "...", "steps": [{"tool": "...", "arguments": {}}]}'
        )

    def plan(self, message: str, role: str, context: dict[str, Any]) -> Plan:
        raw = self._client(self._prompt(message, role))
        steps: list[PlanStep] = []
        for item in raw.get("steps", []):
            tool_name = str(item.get("tool", ""))
            if self._registry.get(tool_name) is None:
                raise ValueError(f"LLM planner proposed unknown tool: {tool_name!r}")
            steps.append(PlanStep(
                tool=tool_name,
                arguments=dict(item.get("arguments", {})),
                reason="proposed by LLM planner",
            ))
        if not steps:
            raise ValueError("LLM planner returned an empty plan")
        return Plan(intent=str(raw.get("intent", "llm")), steps=steps)
