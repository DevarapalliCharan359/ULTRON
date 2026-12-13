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
