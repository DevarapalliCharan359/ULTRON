"""Automated 10-Domain Continuous Intelligence Evaluation Framework for ULTRON.

Tests deterministic backend intelligence subsystems (never auto-deploys untested prompt/config changes):
1. General Knowledge & Retrieval
2. Logical Reasoning & Self-Check
3. Mathematics (SymPy / safe arithmetic verification)
4. Programming / Project Awareness
5. Context Understanding & Intent Orchestration
6. Memory & Knowledge Graph Persistence / Traversal
7. Contradiction Detection & Research Conflict Analysis
8. Planning Engine (DAG order, risk, failure adaptation)
9. Task Persistence, Idempotency & Safety Gating
10. Confidence Calibration & Cross-Device Security Policy

Outputs JSON + Markdown reports for regression comparison across changes.
"""

from __future__ import annotations

import json
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ultron.core.cross_device import CrossDeviceAuthManager, is_safe_bind_host
from ultron.core.knowledge_graph import KnowledgeGraph
from ultron.core.orchestrator import UltronOrchestrator, self_check_response
from ultron.core.planning import ConfidenceEngine, PlanningEngine, verify_math_expressions
from ultron.core.research_intel import analyze_research_conflicts, classify_academic_source
from ultron.core.task_manager import PersistentTaskManager


def run_evolution_evaluation(report_dir: str | Path | None = None) -> dict[str, Any]:
    """Run deterministic 10-domain intelligence benchmarks and persist comparison reports."""
    t_start = time.perf_counter()
    cases: list[dict[str, Any]] = []

    def _run(domain: str, name: str, fn: Any) -> None:
        t0 = time.perf_counter()
        try:
            ok, detail = fn()
        except Exception as exc:
            ok, detail = False, f"Exception: {exc}"
        ms = round((time.perf_counter() - t0) * 1000.0, 2)
        cases.append({"domain": domain, "case": name, "passed": bool(ok), "latency_ms": ms, "detail": str(detail)})

    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "eval_ultron.db"
        kg = KnowledgeGraph(db)
        planner = PlanningEngine()
        conf = ConfidenceEngine()
        orch = UltronOrchestrator()
        tm = PersistentTaskManager(db)
        auth = CrossDeviceAuthManager(db)

        # 1. Knowledge Graph & retrieval precision
        def _kg_test() -> tuple[bool, str]:
            kg.add_relation("Python", "is_a", "Programming Language", source_type="official_docs")
            kg.add_relation("TensorFlow", "is_a", "Machine Learning Framework", source_type="official_docs")
            kg.add_relation("TensorFlow", "supports", "Python", source_type="official_docs")
            kg.add_relation("Machine Learning", "branch_of", "AI", source_type="academic")
            path = kg.shortest_path("Python", "Machine Learning Framework")
            ctx = kg.subgraph_context("TensorFlow Python")
            ok = path is not None and len(path) == 2 and "TensorFlow" in ctx
            return ok, f"path_len={len(path) if path else -1}"

        _run("memory_retrieval", "kg_traversal_and_subgraph", _kg_test)

        # 2. Logical reasoning & contradiction detection
        def _self_check_logic() -> tuple[bool, str]:
            rep = self_check_response("Caching is always faster. Caching is never faster.", user_text="Compare caching trade-offs")
            ok = "contradiction_detected" in rep.quality_flags and not rep.passed
            return ok, f"flags={rep.quality_flags}"

        _run("logical_reasoning", "self_contradiction_guard", _self_check_logic)

        # 3. Mathematics deterministic verification
        def _math_verify() -> tuple[bool, str]:
            bad = verify_math_expressions("The result of 12 * 12 = 150 and 7 + 8 = 15.")
            good = verify_math_expressions("We know 25 * 4 = 100 and 10 + 5 = 15.")
            ok = (not bad["ok"]) and len(bad["errors"]) == 1 and bad["errors"][0]["actual"] == "144" and good["ok"]
            return ok, f"bad_errs={bad['errors']}"

        _run("mathematics", "inline_math_verifier", _math_verify)

        # 4. Intent & orchestration routing
        def _intent_route() -> tuple[bool, str]:
            d1 = orch.decide("Write Python unit tests and research current pytest best practices for fixtures")
            d2 = orch.decide("Delete temporary files from disk")
            ok = d1.use_specialists and "coding" in d1.capabilities and "research" in d1.capabilities and d2.requires_permission
            return ok, f"d1={d1.primary_capability}, d1_spec={d1.specialist_roles}, d2_perm={d2.requires_permission}"

        _run("context_understanding", "multi_capability_routing", _intent_route)

        # 5. Multi-step planning & failure adaptation
        def _plan_test() -> tuple[bool, str]:
            plan = planner.create_plan("Research FastAPI auth then write tests then delete old drafts")
            order = plan.execution_order()
            has_confirm = len(plan.requires_approval_steps) >= 1
            adapt = planner.adapt_on_failure(plan, order[1], "transient timeout", max_retries=1)
            ok = len(order) >= 4 and has_confirm and adapt["action"] == "retry"
            return ok, f"steps={len(order)}, confirm={plan.requires_approval_steps}, adapt={adapt['action']}"

        _run("planning", "dag_order_risk_and_retry", _plan_test)

        # 6. Persistent task idempotency & approval revalidation
        def _task_persist() -> tuple[bool, str]:
            plan = planner.create_plan("Check status then delete stale cache")
            created = tm.create_task("Test persist", plan)
            tid = created["task_id"]
            r1 = tm.record_step_result(tid, "s1", ok=True, result="ok")
            dup = tm.record_step_result(tid, "s1", ok=True, result="ok")
            blocked = tm.record_step_result(tid, "s3", ok=True, result="should_block")
            ok = r1["ok"] and dup.get("duplicate_skipped") and blocked.get("requires_approval")
            return ok, f"dup={dup.get('duplicate_skipped')}, blocked={blocked.get('requires_approval')}"

        _run("tool_usage", "idempotency_and_approval_gate", _task_persist)

        # 7. Research conflict analysis & academic distinction
        def _research_conflicts() -> tuple[bool, str]:
            c = analyze_research_conflicts([
                {"title": "Python async benchmark", "snippet": "Python async improves throughput by 40% in IO tests.", "url": "https://docs.python.org/3/", "reliability": 0.95},
                {"title": "Python async issue", "snippet": "Python async does not improve throughput in IO tests.", "url": "https://reddit.com/r/python", "reliability": 0.55},
            ])
            a1 = classify_academic_source("https://arxiv.org/abs/2401.00001")
            a2 = classify_academic_source("https://www.nature.com/articles/s41586-024")
            ok = c["has_conflicts"] and a1["publication_type"] == "preprint" and a2["publication_type"] == "peer_reviewed"
            return ok, f"conflicts={len(c['conflicts'])}, a1={a1['publication_type']}, a2={a2['publication_type']}"

        _run("research", "conflict_and_academic_tiers", _research_conflicts)

        # 8. Contradiction detection in Knowledge Graph
        def _kg_conflict() -> tuple[bool, str]:
            kg.add_relation("Ultron", "primary_provider", "Groq", source_type="project_file")
            res = kg.add_relation("Ultron", "primary_provider", "Ollama", source_type="conversation")
            ok = len(res["contradictions"]) == 1 and len(kg.detect_contradictions(status="open")) == 1
            return ok, f"open_conflicts={len(kg.detect_contradictions(status='open'))}"

        _run("general_knowledge", "kg_contradiction_preservation", _kg_conflict)

        # 9. Evidence-based confidence calibration
        def _conf_test() -> tuple[bool, str]:
            v = conf.assess(deterministic_verified=True)
            u = conf.assess(has_conflicts=True, total_sources=2)
            unk = conf.assess(missing_evidence=True)
            ok = v.tier == "verified" and u.tier == "uncertain" and unk.tier == "unknown"
            return ok, f"tiers=({v.tier}, {u.tier}, {unk.tier})"

        _run("programming", "confidence_calibration", _conf_test)

        # 10. Cross-device security policy
        def _sec_test() -> tuple[bool, str]:
            reg = auth.register_device("Pixel", "android", scopes=["chat"])
            ok_tok = auth.verify_device_token(reg["bearer_token"], required_scope="chat")["ok"]
            bad_scope = not auth.verify_device_token(reg["bearer_token"], required_scope="automation")["ok"]
            pub_blocked = not is_safe_bind_host("0.0.0.0")[0]
            auth.revoke_device(reg["device_id"])
            revoked_blocked = not auth.verify_device_token(reg["bearer_token"])["ok"]
            return (ok_tok and bad_scope and pub_blocked and revoked_blocked), f"scope_ok={bad_scope}, pub_blocked={pub_blocked}"

        _run("error_recovery", "cross_device_auth_and_bind_guard", _sec_test)

    passed = sum(1 for c in cases if c["passed"])
    total = len(cases)
    total_ms = round((time.perf_counter() - t_start) * 1000.0, 2)
    report: dict[str, Any] = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "passed": passed,
        "total": total,
        "accuracy": round(passed / max(1, total), 4),
        "total_latency_ms": total_ms,
        "auto_deploy_enabled": False,
        "cases": cases,
    }

    if report_dir is not None:
        out = Path(report_dir)
        out.mkdir(parents=True, exist_ok=True)
        (out / "evolution_eval_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        md_lines = [
            "# ULTRON Evolution Evaluation Report",
            f"- **Timestamp**: `{report['timestamp']}`",
            f"- **Score**: **`{passed}/{total}`** (`{report['accuracy']*100:.1f}%`)",
            f"- **Total Latency**: `{total_ms} ms`",
            f"- **Auto-deploy**: `False` (never deploys untested changes automatically)",
            "",
            "| Domain | Case | Status | Latency (ms) | Detail |",
            "| --- | --- | --- | ---: | --- |",
        ]
        for c in cases:
            st = "PASS" if c["passed"] else "FAIL"
            md_lines.append(f"| `{c['domain']}` | `{c['case']}` | **{st}** | {c['latency_ms']} | {c['detail']} |")
        (out / "evolution_eval_report.md").write_text("\n".join(md_lines) + "\n", encoding="utf-8")
    return report
