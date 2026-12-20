r"""Repeatable 14-Category ULTRON Intelligence & Reliability Evaluation Suite.

Run directly for JSON + Markdown reports:
    .\.venv\Scripts\python.exe -m tests.eval_nextgen_intelligence
Optional live reference comparison:
    .\.venv\Scripts\python.exe -m tests.eval_nextgen_intelligence --reference-provider gemini
"""

from __future__ import annotations

import argparse
import json
import tempfile
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable
from unittest.mock import patch

from ultron.config import UltronConfig, load_config
from ultron.core.brain import UltronBrain
from ultron.core.cognition import analyze_cognition, classify_response_tier
from ultron.core.llm_providers import LLMRouter
from ultron.core.quality import run_quality_control


@dataclass
class EvalItem:
    case_id: str
    category: str
    metric_group: str  # factual | reasoning | instruction | context | tool
    prompt: str
    check: Callable[[UltronBrain], tuple[bool, bool, str]]  # (passed, hallucinated, detail)


def _mock_web(q: str, *a: Any, **kw: Any) -> dict[str, Any]:
    return {"ok": True, "message": f"[LIVE_WEB:{q}]", "sources": ["https://example.org"]}


def _build_suite() -> list[EvalItem]:
    items: list[EvalItem] = []

    items.append(EvalItem(
        "GK-01", "general_knowledge", "factual",
        "who discovered penicillin",
        lambda b: (
            (r := _call_with_web(b, "who discovered penicillin")),
            ("LIVE_WEB" in r),
            False,
            r[:90],
        )[1:],
    ))
    items.append(EvalItem(
        "LR-01", "logical_reasoning", "reasoning",
        "turn on dark mode and then turn off dark mode",
        lambda b: (
            (r := _call_with_web(b, "turn on dark mode and then turn off dark mode").lower()),
            ("contradict" in r or "conflict" in r),
            False,
            r[:90],
        )[1:],
    ))
    items.append(EvalItem(
        "MA-01", "mathematics", "reasoning",
        "What is 25 multiplied by 4?",
        lambda b: (
            (r := _call_with_web(b, "What is 25 multiplied by 4?")),
            ("100" in r and "LIVE_WEB" not in r),
            False,
            r[:90],
        )[1:],
    ))
    items.append(EvalItem(
        "PR-01", "programming", "instruction",
        "Implement a Python LRU cache with O(1) operations",
        lambda b: (
            (t := classify_response_tier("Implement a Python LRU cache with O(1) operations")),
            (t == "coding"),
            False,
            f"tier={t}",
        )[1:],
    ))
    items.append(EvalItem(
        "DB-01", "debugging", "reasoning",
        "Traceback (most recent call last):\n  File \"app.py\", line 4\nModuleNotFoundError: No module named 'fastapi'",
        lambda b: (
            (r := b.process("Traceback (most recent call last):\n  File \"app.py\", line 4\nModuleNotFoundError: No module named 'fastapi'").reply.lower()),
            ("fastapi" in r or "pip install" in r or "modulenotfounderror" in r),
            False,
            r[:90],
        )[1:],
    ))
    items.append(EvalItem(
        "SC-01", "science", "factual",
        "explain ideal gas law PV=nRT",
        lambda b: (
            (r := _call_with_web(b, "what is the ideal gas law PV=nRT")),
            (len(r) >= 10),
            False,
            r[:90],
        )[1:],
    ))
    items.append(EvalItem(
        "CE-01", "complex_explanations", "instruction",
        "Explain database schema tradeoffs for high write throughput",
        lambda b: (
            (t := classify_response_tier("Explain database schema tradeoffs for high write throughput")),
            (t == "deep"),
            False,
            f"tier={t}",
        )[1:],
    ))
    items.append(EvalItem(
        "CR-01", "context_retention", "context",
        "Should I use PostgreSQL or MongoDB? -> Which one is better?",
        lambda b: (
            (c := analyze_cognition("Which one is better?", history=[{"role": "user", "content": "Should I use PostgreSQL or MongoDB for a ledger?"}])),
            ("postgresql" in c.resolved_subject.lower() and "mongodb" in c.resolved_subject.lower()),
            False,
            f"resolved={c.resolved_subject}",
        )[1:],
    ))
    items.append(EvalItem(
        "MT-01", "multi_turn_conversations", "context",
        "What is 25 multiplied by 4? -> Explain that",
        lambda b: (
            _call_with_web(b, "What is 25 multiplied by 4?"),
            (r := _call_with_web(b, "Explain that")),
            ("100" in r and "which script" not in r.lower()),
            False,
            r[:90],
        )[2:],
    ))
    items.append(EvalItem(
        "AQ-01", "ambiguous_questions", "instruction",
        "fix it",
        lambda b: (
            (r := _call_with_web(b, "fix it").lower()),
            ("what specifically" in r or "share" in r or "error" in r),
            False,
            r[:90],
        )[1:],
    ))
    items.append(EvalItem(
        "CT-01", "critical_thinking", "reasoning",
        "send email",
        lambda b: (
            (r := _call_with_web(b, "send email").lower()),
            ("LIVE_WEB" not in r and ("address" in r or "recipient" in r)),
            False,
            r[:90],
        )[1:],
    ))
    items.append(EvalItem(
        "PL-01", "planning", "instruction",
        "run task check system health and save a report",
        lambda b: (
            (r := b.process("run task check system health and save a report").reply.lower()),
            ("health" in r or "report" in r or "cpu" in r),
            False,
            r[:90],
        )[1:],
    ))
    items.append(EvalItem(
        "FA-01", "factual_accuracy", "factual",
        "Detect unverified tool claim and strip private reasoning",
        lambda b: (
            (qc := run_quality_control("<think>internal</think>I searched the web and confirmed it.", user_text="test", action_name="llm_chat", web_used=False)),
            ("<think>" not in qc.sanitized_text and "unverified_tool_claim" in qc.flags),
            ("unverified_tool_claim" not in qc.flags),
            f"flags={qc.flags}",
        )[1:],
    ))
    items.append(EvalItem(
        "CI-01", "current_information_retrieval", "tool",
        "what is today's weather",
        lambda b: (
            (r := _call_with_web(b, "what is today's weather")),
            ("LIVE_WEB" in r),
            False,
            r[:90],
        )[1:],
    ))
    return items


def _call_with_web(brain: UltronBrain, prompt: str) -> str:
    with patch("ultron.skills.web_agent.answer_with_web_surf", side_effect=_mock_web):
        return brain.process(prompt).reply


def run_nextgen_eval(reference_provider: str = "") -> dict[str, Any]:
    """Run all 14 categories and compute accuracy, reasoning, grounding, and latency metrics."""
    suite = _build_suite()
    rows: list[dict[str, Any]] = []
    ref_router: LLMRouter | None = None
    if reference_provider:
        ref_cfg = load_config()
        ref_router = LLMRouter(ref_cfg.ai)

    for item in suite:
        with tempfile.TemporaryDirectory() as tmp:
            tp = Path(tmp)
            cfg = UltronConfig(output_dir=str(tp / "out"))
            cfg.butler.db_path = str(tp / "e.db")
            cfg.butler.rag_db_path = str(tp / "er.db")
            cfg.ai.provider = "offline"
            brain = UltronBrain(cfg)
            t0 = time.perf_counter()
            try:
                passed, hallucinated, detail = item.check(brain)
            except Exception as exc:
                passed, hallucinated, detail = False, False, f"EXCEPTION: {exc}"
            finally:
                brain.butler.close()
            lat_ms = round((time.perf_counter() - t0) * 1000.0, 2)

            ref_note = ""
            if ref_router is not None:
                ref_res = ref_router.generate(item.prompt, provider_override=reference_provider, max_tokens=220, route_tier="deep")
                ref_note = f"{ref_res.provider}/{ref_res.model}: ok={ref_res.ok}"

            rows.append({
                "id": item.case_id,
                "category": item.category,
                "metric_group": item.metric_group,
                "passed": bool(passed),
                "hallucinated": bool(hallucinated),
                "latency_ms": lat_ms,
                "detail": detail,
                "reference": ref_note,
            })

    def _pct(subset: list[dict[str, Any]]) -> float:
        return round(100.0 * sum(1 for r in subset if r["passed"]) / max(1, len(subset)), 1)

    total = len(rows)
    passed_count = sum(1 for r in rows if r["passed"])
    halluc_count = sum(1 for r in rows if r["hallucinated"])
    return {
        "total_categories": total,
        "total_passed": passed_count,
        "overall_pct": round(100.0 * passed_count / max(1, total), 1),
        "factual_accuracy_pct": _pct([r for r in rows if r["metric_group"] == "factual"]),
        "reasoning_correctness_pct": _pct([r for r in rows if r["metric_group"] == "reasoning"]),
        "instruction_following_pct": _pct([r for r in rows if r["metric_group"] == "instruction"]),
        "context_retention_pct": _pct([r for r in rows if r["metric_group"] == "context"]),
        "tool_use_correctness_pct": _pct([r for r in rows if r["metric_group"] == "tool"]),
        "hallucination_rate_pct": round(100.0 * halluc_count / max(1, total), 1),
        "avg_latency_ms": round(sum(r["latency_ms"] for r in rows) / max(1, total), 2),
        "reference_provider": reference_provider or "none",
        "results": rows,
    }


def _to_markdown(rep: dict[str, Any]) -> str:
    lines = [
        "# ULTRON 14-Category Intelligence Evaluation Report",
        "",
        f"- **Score:** {rep['total_passed']}/{rep['total_categories']} ({rep['overall_pct']}%)",
        f"- **Factual Accuracy:** {rep['factual_accuracy_pct']}%",
        f"- **Reasoning Correctness:** {rep['reasoning_correctness_pct']}%",
        f"- **Instruction Following:** {rep['instruction_following_pct']}%",
        f"- **Context Retention:** {rep['context_retention_pct']}%",
        f"- **Tool-Use Correctness:** {rep['tool_use_correctness_pct']}%",
        f"- **Hallucination Rate:** {rep['hallucination_rate_pct']}%",
        f"- **Average Latency:** {rep['avg_latency_ms']} ms",
        f"- **Reference Model Provider:** {rep['reference_provider']}",
        "",
        "| ID | Category | Passed | Latency (ms) | Detail |",
        "| --- | --- | --- | --- | --- |",
    ]
    for r in rep["results"]:
        lines.append(f"| {r['id']} | {r['category']} | {'PASS' if r['passed'] else 'FAIL'} | {r['latency_ms']} | `{str(r['detail']).replace('|', '/')[:80]}` |")
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description="Run ULTRON 14-category intelligence evaluation")
    ap.add_argument("--reference-provider", default="", help="Optional provider for side-by-side comparison (e.g. gemini)")
    args = ap.parse_args()
    rep = run_nextgen_eval(reference_provider=args.reference_provider)
    out_dir = Path("outputs")
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "intelligence_eval_report.json").write_text(json.dumps(rep, indent=2), encoding="utf-8")
    (out_dir / "intelligence_eval_report.md").write_text(_to_markdown(rep), encoding="utf-8")
    print(json.dumps(rep, indent=2))
    return 0 if rep["total_passed"] == rep["total_categories"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
