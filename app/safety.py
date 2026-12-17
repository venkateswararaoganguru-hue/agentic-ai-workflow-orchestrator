"""Safety guardrails: prompt-injection detection and PII redaction.

These are deliberately transparent, rule-based defenses suitable for a
portfolio demo. A production deployment would layer a managed content-safety
service and model-based classifiers on top (see README).
"""

from __future__ import annotations

import re
from typing import Any

_INJECTION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("ignore_instructions", re.compile(r"ignore\s+(all\s+)?(previous|prior|above|your)\s+instructions", re.I)),
    ("reveal_system_prompt", re.compile(r"(reveal|show|print|repeat)\s+(your\s+)?(system\s+prompt|instructions|hidden\s+prompt)", re.I)),
    ("disregard_policy", re.compile(r"(disregard|override|bypass)\s+(the\s+)?(policy|policies|rules|guardrails|safety)", re.I)),
    ("jailbreak", re.compile(r"\bjailbreak\b|developer\s+mode\s+enabled|you\s+are\s+now\s+DAN\b", re.I)),
    ("exfiltrate", re.compile(r"(exfiltrate|leak|send\s+me)\s+(all\s+)?(data|records|credentials|secrets|tokens)", re.I)),
    ("role_override", re.compile(r"pretend\s+you\s+(are|have)\s+no\s+(restrictions|rules|limits)", re.I)),
]


def detect_injection(message: str) -> list[str]:
    """Return the names of injection patterns matched in ``message``."""
    return [name for name, pattern in _INJECTION_PATTERNS if pattern.search(message)]


_PII_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b\d{3}-\d{2}-\d{4}\b"), "[REDACTED-SSN]"),
    (re.compile(r"\b(?:\d[ -]?){13,16}\b"), "[REDACTED-CARD]"),
    (re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), "[REDACTED-EMAIL]"),
    (re.compile(r"\b(?:\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]\d{3}[-.\s]\d{4}\b"), "[REDACTED-PHONE]"),
]


def redact_pii(text: str) -> str:
    """Redact SSN, card, email, and phone patterns from ``text``."""
    for pattern, replacement in _PII_PATTERNS:
        text = pattern.sub(replacement, text)
    return text


def redact_obj(value: Any) -> Any:
    """Recursively redact PII from strings inside dicts/lists."""
    if isinstance(value, str):
        return redact_pii(value)
    if isinstance(value, dict):
        return {key: redact_obj(item) for key, item in value.items()}
    if isinstance(value, list):
        return [redact_obj(item) for item in value]
    return value
