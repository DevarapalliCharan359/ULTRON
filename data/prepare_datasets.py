"""Validate, deduplicate, sanitize, and inspect ULTRON dataset JSONL files across data/*."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ultron.core.safety import assess_conversational_safety
from ultron.core.subconscious import _looks_like_secret

DATA_SUBDIRS = (
    "conversational",
    "emotional_intelligence",
    "reasoning",
    "instruction_following",
    "speech",
    "evaluation",
)


def validate_jsonl_file(path: Path) -> dict[str, Any]:
    """Validate records in a JSONL file for schema, duplicates, secrets, and integrity."""
    seen_hashes: set[str] = set()
    valid = 0
    duplicates = 0
    flagged_secrets = 0
    errors: list[str] = []

    for lineno, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError as exc:
            errors.append(f"{path.name}:{lineno}: invalid JSON ({exc})")
            continue
        if not isinstance(obj, dict):
            errors.append(f"{path.name}:{lineno}: record must be a JSON object")
            continue
        serialized = json.dumps(obj, sort_keys=True, ensure_ascii=False)
        if _looks_like_secret(serialized):
            flagged_secrets += 1
            errors.append(f"{path.name}:{lineno}: rejected secret/token pattern")
            continue
        digest = hashlib.sha256(serialized.encode("utf-8")).hexdigest()
        if digest in seen_hashes:
            duplicates += 1
            continue
        seen_hashes.add(digest)
        valid += 1

    return {
        "file": str(path),
        "valid_records": valid,
        "duplicates": duplicates,
        "flagged_secrets": flagged_secrets,
        "errors": errors,
        "ok": len(errors) == 0,
    }


def validate_all_data_dirs(data_dir: Path | None = None) -> dict[str, Any]:
    """Ensure all 6 dataset directories exist and validate all JSONL files inside them."""
    base = data_dir or (ROOT / "data")
    reports: list[dict[str, Any]] = []
    missing_dirs: list[str] = []

    for sub in DATA_SUBDIRS:
        sub_path = base / sub
        if not sub_path.is_dir():
            missing_dirs.append(sub)
            continue
        for jsonl in sorted(sub_path.glob("*.jsonl")):
            reports.append(validate_jsonl_file(jsonl))

    all_ok = (not missing_dirs) and all(r["ok"] for r in reports)
    # Also verify safety detector behaves cleanly during dataset prep sanity checks
    _ = assess_conversational_safety("hello")
    return {
        "ok": all_ok,
        "missing_dirs": missing_dirs,
        "files_checked": len(reports),
        "total_valid_records": sum(r["valid_records"] for r in reports),
        "reports": reports,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate and prepare ULTRON datasets.")
    parser.add_argument("--validate", action="store_true", help="Validate all JSONL fixtures in data/*.")
    args = parser.parse_args()
    summary = validate_all_data_dirs()
    print(json.dumps(summary, indent=2))
    return 0 if summary["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
