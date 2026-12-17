"""Edge cases for the calculator and safety helpers."""

import pytest

from app.safety import detect_injection, redact_pii
from app.tools import safe_calculate


def test_calculator_division_by_zero_raises():
    with pytest.raises(ZeroDivisionError):
        safe_calculate("1 / 0")


def test_calculator_unary_and_modulo():
    assert safe_calculate("-3 + 5") == 2
    assert safe_calculate("10 % 3") == 1


def test_safety_helpers_handle_benign_text():
    assert detect_injection("How do I appeal a benefits decision?") == []
    assert redact_pii("No personal data here.") == "No personal data here."
