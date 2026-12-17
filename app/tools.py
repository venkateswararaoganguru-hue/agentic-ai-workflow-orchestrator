"""Typed tool registry and tool implementations over synthetic data.

Tools are plain, testable Python functions registered with metadata
(required roles, whether the action is sensitive and needs human approval).
A LangChain deployment can wrap each registry entry as a LangChain tool
without changing the executor (see README).
"""

from __future__ import annotations

import ast
import math
import operator
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Callable

from .data import DOCUMENTS, RESTRICTED_RECORDS, ROLE_ACCESS, TICKETS, Document

ToolHandler = Callable[[dict[str, Any]], dict[str, Any]]


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    handler: ToolHandler
    required_roles: frozenset[str] | None = None  # None = any role
    sensitive: bool = False  # sensitive tools pause for human approval
    parameters: dict[str, str] = field(default_factory=dict)


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> Tool:
        self._tools[tool.name] = tool
        return tool

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def names(self) -> list[str]:
        return sorted(self._tools)

    def describe(self) -> list[dict[str, Any]]:
        return [
            {
                "name": t.name,
                "description": t.description,
                "parameters": t.parameters,
                "required_roles": sorted(t.required_roles) if t.required_roles else None,
                "sensitive": t.sensitive,
            }
            for t in self._tools.values()
        ]


# --------------------------------------------------------------------------
# Knowledge search: small BM25 implementation over the synthetic corpus.
# --------------------------------------------------------------------------

_TOKEN = re.compile(r"[a-z0-9]+")


def _tokens(text: str) -> list[str]:
    return _TOKEN.findall(text.lower())


def bm25_search(query: str, documents: list[Document], top_k: int = 3) -> list[tuple[Document, float]]:
    """Rank ``documents`` against ``query`` with Okapi BM25 (k1=1.5, b=0.75)."""
    if not documents:
        return []
    doc_tokens = [_tokens(f"{d.title} {d.text}") for d in documents]
    avg_len = sum(len(t) for t in doc_tokens) / len(doc_tokens)
    doc_freq: Counter[str] = Counter()
    for tokens in doc_tokens:
        doc_freq.update(set(tokens))
    n = len(documents)
    query_terms = _tokens(query)
    scored: list[tuple[Document, float]] = []
    for doc, tokens in zip(documents, doc_tokens):
        tf = Counter(tokens)
        score = 0.0
        for term in query_terms:
            if term not in tf:
                continue
            idf = math.log(1 + (n - doc_freq[term] + 0.5) / (doc_freq[term] + 0.5))
            denom = tf[term] + 1.5 * (1 - 0.75 + 0.75 * len(tokens) / avg_len)
            score += idf * (tf[term] * 2.5) / denom
        if score > 0:
            scored.append((doc, round(score, 4)))
    scored.sort(key=lambda pair: pair[1], reverse=True)
    return scored[:top_k]


def knowledge_search(args: dict[str, Any]) -> dict[str, Any]:
    query = str(args.get("query", ""))
    role = str(args.get("role", "viewer"))
    allowed = ROLE_ACCESS.get(role, {"public"})
    visible = [d for d in DOCUMENTS if d.access in allowed]
    hits = bm25_search(query, visible, top_k=int(args.get("top_k", 3)))
    return {
        "query": query,
        "results": [
            {
                "doc_id": doc.doc_id,
                "title": doc.title,
                "citation": doc.citation,
                "access": doc.access,
                "score": score,
                "text": doc.text,
            }
            for doc, score in hits
        ],
        "citations": [doc.citation for doc, _ in hits],
    }


# --------------------------------------------------------------------------
# Safe calculator: AST evaluation, no eval(), no names/calls/attributes.
# --------------------------------------------------------------------------

_BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_UNARY_OPS = {ast.UAdd: operator.pos, ast.USub: operator.neg}
_MAX_EXPONENT = 100


def _eval_node(node: ast.AST) -> float:
    if isinstance(node, ast.Expression):
        return _eval_node(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return float(node.value)
    if isinstance(node, ast.BinOp) and type(node.op) in _BIN_OPS:
        left, right = _eval_node(node.left), _eval_node(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > _MAX_EXPONENT:
            raise ValueError("exponent too large")
        return _BIN_OPS[type(node.op)](left, right)
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPS:
        return _UNARY_OPS[type(node.op)](_eval_node(node.operand))
    raise ValueError(f"disallowed expression element: {type(node).__name__}")


def safe_calculate(expression: str) -> float:
    """Evaluate an arithmetic expression safely. Raises ValueError if unsafe."""
    tree = ast.parse(expression, mode="eval")
    return _eval_node(tree)


def calculator(args: dict[str, Any]) -> dict[str, Any]:
    expression = str(args.get("expression", "")).strip()
    if not expression:
        raise ValueError("empty expression")
    value = safe_calculate(expression)
    if value == int(value):
        value = int(value)
    return {"expression": expression, "result": value}


# --------------------------------------------------------------------------
# Ticket tools and restricted records.
# --------------------------------------------------------------------------

def ticket_lookup(args: dict[str, Any]) -> dict[str, Any]:
    ticket_id = str(args.get("ticket_id", "")).upper()
    ticket = TICKETS.get(ticket_id)
    if ticket is None:
        return {"found": False, "ticket_id": ticket_id}
    return {"found": True, "ticket": dict(ticket)}


def create_ticket(args: dict[str, Any]) -> dict[str, Any]:
    subject = str(args.get("subject", "Untitled request")).strip() or "Untitled request"
    next_id = f"T-{1000 + len(TICKETS) + 1}"
    while next_id in TICKETS:
        next_id = f"T-{int(next_id[2:]) + 1}"
    TICKETS[next_id] = {
        "ticket_id": next_id,
        "status": "open",
        "subject": subject,
        "assignee": "unassigned",
    }
    return {"created": True, "ticket": dict(TICKETS[next_id])}


def update_ticket(args: dict[str, Any]) -> dict[str, Any]:
    ticket_id = str(args.get("ticket_id", "")).upper()
    status = str(args.get("status", "")).strip().lower()
    if ticket_id not in TICKETS:
        return {"updated": False, "ticket_id": ticket_id, "reason": "not found"}
    if status not in {"open", "in_progress", "resolved", "closed"}:
        raise ValueError(f"invalid status: {status!r}")
    TICKETS[ticket_id]["status"] = status
    return {"updated": True, "ticket": dict(TICKETS[ticket_id])}


def restricted_record_lookup(args: dict[str, Any]) -> dict[str, Any]:
    record_id = str(args.get("record_id", "CASE-9001")).upper()
    record = RESTRICTED_RECORDS.get(record_id)
    if record is None:
        return {"found": False, "record_id": record_id}
    return {"found": True, "record": dict(record)}


# --------------------------------------------------------------------------
# Extractive summarizer.
# --------------------------------------------------------------------------

def summarize(args: dict[str, Any]) -> dict[str, Any]:
    text = str(args.get("text", ""))
    query_terms = set(_tokens(str(args.get("query", ""))))
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]
    if not sentences:
        return {"summary": ""}
    ranked = sorted(
        sentences,
        key=lambda s: len(query_terms & set(_tokens(s))),
        reverse=True,
    )
    chosen = ranked[: int(args.get("max_sentences", 2))]
    # Preserve original order for readability.
    chosen.sort(key=sentences.index)
    return {"summary": " ".join(chosen)}


def build_registry() -> ToolRegistry:
    registry = ToolRegistry()
    registry.register(Tool(
        name="knowledge_search",
        description="BM25 search over synthetic policy documents; returns cited passages, filtered by role.",
        handler=knowledge_search,
        parameters={"query": "string", "role": "string", "top_k": "int"},
    ))
    registry.register(Tool(
        name="calculator",
        description="Evaluate an arithmetic expression with a safe AST evaluator (no eval).",
        handler=calculator,
        parameters={"expression": "string"},
    ))
    registry.register(Tool(
        name="ticket_lookup",
        description="Look up a synthetic support ticket by ID (e.g. T-1001).",
        handler=ticket_lookup,
        parameters={"ticket_id": "string"},
    ))
    registry.register(Tool(
        name="create_ticket",
        description="Create a support ticket. Sensitive: requires human approval.",
        handler=create_ticket,
        sensitive=True,
        parameters={"subject": "string"},
    ))
    registry.register(Tool(
        name="update_ticket",
        description="Change a ticket status. Sensitive: requires human approval.",
        handler=update_ticket,
        sensitive=True,
        parameters={"ticket_id": "string", "status": "string"},
    ))
    registry.register(Tool(
        name="restricted_record_lookup",
        description="Look up a restricted case record. Compliance/admin roles only.",
        handler=restricted_record_lookup,
        required_roles=frozenset({"compliance", "admin"}),
        parameters={"record_id": "string"},
    ))
    registry.register(Tool(
        name="summarize",
        description="Extractive summary of supplied text, biased toward query terms.",
        handler=summarize,
        parameters={"text": "string", "query": "string"},
    ))
    return registry
