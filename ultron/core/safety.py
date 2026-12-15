"""Safety classification and pending-action gate for ULTRON."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Callable


class RiskLevel(str, Enum):
    """Execution risk classification for a requested action."""

    SAFE = "safe"
    CONFIRM = "confirm"
    BLOCKED = "blocked"


BLOCKED_PATTERNS = [
    r"\bformat\s+[a-z]:",
    r"\bdel\s+/[sqf]+\s+[a-z]:\\",
    r"\brd\s+/s\s+/q\s+[a-z]:\\",
    r"remove-item\s+.*-recurse.*[a-z]:\\(windows|users|program files)",
    r"remove-item\s+.*[a-z]:\\(windows|users|program files)\b.*(-recurse|-force)",
    r"\bbcdedit\b",
    r"\bdiskpart\b",
    r"\bcipher\s+/w",
    r"\breg\s+delete\s+hklm\\",
    r"\bvssadmin\s+delete\s+shadows\b",
    r"\brm\s+(?:-[a-z]*[r][a-z]*\b|--recursive\b)[^\n]*(?<!\w)(?:/(?:etc|usr|bin|boot|var|lib)?\*?(?:\s|$)|~/?(?:\s|$)|[a-z]:\\)",
]


@dataclass
class PendingAction:
    """Action awaiting explicit user confirmation."""

    action_id: str
    title: str
    description: str
    risk: RiskLevel
    executor: Callable[[], dict[str, Any]]
    metadata: dict[str, Any] = field(default_factory=dict)


def check_command_safety(text: str) -> RiskLevel:
    """Return BLOCKED for destructive commands and CONFIRM for obfuscated encoded shells."""
    lowered = text.lower()
    unquoted = lowered.replace("'", "").replace('"', "")
    for candidate in (lowered, unquoted):
        for pattern in BLOCKED_PATTERNS:
            if re.search(pattern, candidate):
                return RiskLevel.BLOCKED
    if re.search(r"\b(?:powershell|pwsh)\b[^\n]*\s-(?:encodedcommand|enc)\b", unquoted):
        return RiskLevel.CONFIRM
    return RiskLevel.SAFE


def is_within_dir(target: Path, parent: Path) -> bool:
    """Return True if target resolves inside parent directory."""
    try:
        target.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def eval_safe_math(expr: str) -> float | None:
    """Safely evaluate arithmetic expressions (including sqrt and bounded exponents) via AST."""
    import ast
    import math
    import operator

    if not isinstance(expr, str) or not expr.strip():
        return None

    ops = {
        ast.Add: operator.add,
        ast.Sub: operator.sub,
        ast.Mult: operator.mul,
        ast.Div: operator.truediv,
        ast.FloorDiv: operator.floordiv,
        ast.Mod: operator.mod,
        ast.Pow: operator.pow,
    }
    unary_ops = {ast.UAdd: operator.pos, ast.USub: operator.neg}

    def _eval(node: ast.AST) -> float:
        if isinstance(node, ast.Expression):
            return _eval(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            val = float(node.value)
            if not math.isfinite(val):
                raise ValueError("Non-finite number")
            return val
        if isinstance(node, ast.UnaryOp) and type(node.op) in unary_ops:
            return float(unary_ops[type(node.op)](_eval(node.operand)))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "sqrt" and len(node.args) == 1:
            val = _eval(node.args[0])
            if val < 0:
                raise ValueError("Negative sqrt")
            return float(math.sqrt(val))
        if isinstance(node, ast.BinOp) and type(node.op) in ops:
            left = _eval(node.left)
            right = _eval(node.right)
            if isinstance(node.op, ast.Pow) and (abs(right) > 100 or (abs(left) > 1e6 and abs(right) > 20)):
                raise ValueError("Exponent too large")
            out = float(ops[type(node.op)](left, right))
            if not math.isfinite(out):
                raise ValueError("Non-finite result")
            return out
        raise ValueError("Unsupported math expression")

    try:
        tree = ast.parse(expr.strip(), mode="eval")
        return _eval(tree)
    except Exception:
        return None
