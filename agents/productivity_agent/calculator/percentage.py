"""percentage.py - percentage maths."""
import json
import math
from typing import Literal

from langchain_core.tools import tool

Operation = Literal[
    "percent_of", "what_percent", "percent_change", "increase", "decrease",
    "original_before_increase", "original_before_decrease",
]


def _r(x: float) -> float:
    return round(x, 4)


def _checked(result: float, formula: str) -> tuple[float, str]:
    if not math.isfinite(result):
        raise ValueError("Percentage result is not finite.")
    return result, formula


def compute(operation: str, a: float, b: float) -> tuple[float, str]:
    """Returns (result, formula)."""
    if any(isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) for value in (a, b)):
        raise ValueError("Percentage inputs must be finite numbers.")
    if operation == "percent_of":
        return _checked(a * b / 100, f"{a}% of {b} = {a} * {b} / 100")
    if operation == "what_percent":
        if b == 0:
            raise ValueError("The whole cannot be zero.")
        return _checked(a / b * 100, f"{a} / {b} * 100")
    if operation == "percent_change":
        if a == 0:
            raise ValueError("The old value cannot be zero.")
        return _checked((b - a) / abs(a) * 100, f"({b} - {a}) / |{a}| * 100")
    if operation == "increase":
        if b < 0:
            raise ValueError("Increase percentage cannot be negative.")
        return _checked(a * (1 + b / 100), f"{a} * (1 + {b}/100)")
    if operation == "decrease":
        if not 0 <= b <= 100:
            raise ValueError("Decrease percentage must be between 0 and 100.")
        return _checked(a * (1 - b / 100), f"{a} * (1 - {b}/100)")
    if operation == "original_before_increase":
        if b <= -100:
            raise ValueError("Percent increase must be greater than -100.")
        return _checked(a / (1 + b / 100), f"{a} / (1 + {b}/100)")
    if operation == "original_before_decrease":
        if b >= 100:
            raise ValueError("Percent decrease must be less than 100 to recover the original value.")
        return _checked(a / (1 - b / 100), f"{a} / (1 - {b}/100)")
    else:
        raise ValueError(f"Unknown operation: {operation}")


@tool
def percentage(operation: Operation, a: float, b: float) -> str:
    """Percentage calculations. Meaning of a and b per operation:
    - percent_of: a = percentage, b = value            -> a% of b
    - what_percent: a = part, b = whole                -> a is what % of b
    - percent_change: a = old value, b = new value     -> % change from a to b
    - increase: a = value, b = percent                 -> a increased by b%
    - decrease: a = value, b = percent                 -> a decreased by b%
    - original_before_increase: a = final value, b = percent increase applied -> original value
    - original_before_decrease: a = final value, b = percent decrease applied -> original value"""
    result, formula = compute(operation, a, b)
    return json.dumps({"operation": operation, "result": _r(result), "formula": formula})
