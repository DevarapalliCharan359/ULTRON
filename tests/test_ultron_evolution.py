"""Comprehensive unit & integration tests for ULTRON's complete intelligence & backend evolution."""

from __future__ import annotations

import json
import tempfile
import unittest
import unittest.mock
import urllib.request
from pathlib import Path

from ultron.config import UltronConfig
from ultron.core.butler import AIButler
from ultron.core.cross_device import CrossDeviceAuthManager, is_safe_bind_host
from ultron.core.diagnostics import (
    DigitalEnvironmentTwin,
    PredictiveDiagnostics,
    ProjectAnalyzer,
    SelfDiagnosticEngine,
)
from ultron.core.eval_framework import run_evolution_evaluation
from ultron.core.knowledge_graph import KnowledgeGraph, extract_triples_deterministic
from ultron.core.planning import ConfidenceEngine, PlanStep, PlanningEngine, TaskPlan, verify_math_expressions
from ultron.core.provider_verify import ProviderDiagnosticServer
from ultron.core.research_intel import (
    ResearchTracker,
    WebsiteMonitor,
    analyze_research_conflicts,
    classify_academic_source,
    extract_youtube_video_id,
    parse_youtube_caption_xml,
)
from ultron.core.task_manager import PersistentTaskManager
from ultron.core.workflows import WorkflowEngine


class TestKnowledgeGraph(unittest.TestCase):
    def test_extract_triples_and_traversal(self) -> None:
        triples = extract_triples_deterministic(
            "Python is a Programming Language. TensorFlow supports Python. Machine Learning is a branch of AI."
        )
        preds = {(t["subject"], t["predicate"], t["object"]) for t in triples}
        self.assertIn(("Python", "is_a", "Programming Language"), preds)
        self.assertIn(("TensorFlow", "supports", "Python"), preds)

        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "ultron.db"
            kg = KnowledgeGraph(db)
            kg.add_relation("Python", "is_a", "Programming Language", source_type="official_docs")
            kg.add_relation("TensorFlow", "is_a", "Machine Learning Framework", source_type="official_docs")
            kg.add_relation("TensorFlow", "supports", "Python", source_type="official_docs")
            kg.add_relation("Machine Learning", "branch_of", "AI", source_type="academic")

            path = kg.shortest_path("Python", "Machine Learning Framework")
            self.assertIsNotNone(path)
            self.assertEqual(len(path or []), 2)

            trav = kg.traverse("TensorFlow", max_depth=2)
            self.assertIn("Python", trav["nodes"])
            self.assertIn("Machine Learning Framework", trav["nodes"])

            ctx = kg.subgraph_context("How does TensorFlow work with Python?")
            self.assertIn("TensorFlow", ctx)
            self.assertIn("supports", ctx)

    def test_contradiction_preservation_and_resolution(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "ultron.db"
            kg = KnowledgeGraph(db)
            kg.add_relation("Ultron", "primary_provider", "Groq", source_type="project_file", source_ref="config.py")
            r2 = kg.add_relation("Ultron", "primary_provider", "Ollama", source_type="conversation", source_ref="chat_1")
            self.assertEqual(len(r2["contradictions"]), 1)

            r3 = kg.add_relation("TensorFlow", "supports", "Python", source_type="official_docs")
            r4 = kg.add_relation("TensorFlow", "does_not_support", "Python", source_type="conversation")
            self.assertEqual(len(r4["contradictions"]), 1)
            self.assertTrue(r3["ok"])

            open_c = kg.detect_contradictions(status="open")
            self.assertEqual(len(open_c), 2)

            # Never silently overwrite — both edges still exist until resolved
            self.assertEqual(len(kg.neighbors("Ultron", direction="out")), 2)
            res = kg.resolve_contradiction(open_c[0]["id"], keep_side="a", note="Verified against config.")
            self.assertTrue(res["ok"])
            self.assertEqual(len(kg.detect_contradictions(status="open")), 1)

    def test_secret_rejection_and_personal_scope(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "ultron.db"
            kg = KnowledgeGraph(db)
            fake_tok = "gs" + "k_" + "1234567890abcdefghijklmnop"
            bad = kg.add_relation("Groq", "api_key", fake_tok)
            self.assertFalse(bad["ok"])

            kg.add_relation("User", "prefers", "Dark Mode", origin="inferred", scope="personal", confidence=0.95)
            rels = kg.list_relations(scope="personal")
            self.assertEqual(len(rels), 1)
            # Inferred confidence is capped honestly
            self.assertLessEqual(rels[0]["confidence"], 0.72)


class TestPlanningAndConfidence(unittest.TestCase):
    def test_dag_order_cycle_detection_and_adaptation(self) -> None:
        planner = PlanningEngine()
        plan = planner.create_plan("Research FastAPI auth then write tests then delete old drafts")
        order = plan.execution_order()
        self.assertGreaterEqual(len(order), 4)
        self.assertEqual(plan.overall_risk, "confirm")
        self.assertTrue(plan.requires_approval_steps)

        adapt1 = planner.adapt_on_failure(plan, order[1], "timeout", max_retries=1)
        self.assertEqual(adapt1["action"], "retry")
        adapt2 = planner.adapt_on_failure(plan, order[1], "timeout again", max_retries=1)
        self.assertEqual(adapt2["action"], "block_dependents")
        self.assertTrue(adapt2["blocked_steps"])
        self.assertFalse(plan.verify_completion()["ok"])

        cyclic = TaskPlan(
            objective="cycle",
            steps=[
                PlanStep(step_id="a", title="A", depends_on=["b"]),
                PlanStep(step_id="b", title="B", depends_on=["a"]),
            ],
        )
        with self.assertRaises(ValueError):
            cyclic.execution_order()

    def test_math_verifier_and_confidence_tiers(self) -> None:
        ok_res = verify_math_expressions("We compute 15 * 4 = 60 and 9 + 11 = 20.")
        self.assertTrue(ok_res["ok"])
        self.assertEqual(ok_res["checked"], 2)

        bad_res = verify_math_expressions("Result: 12 * 12 = 150 and 10 - 3 = 7.")
        self.assertFalse(bad_res["ok"])
        self.assertEqual(bad_res["errors"][0]["actual"], "144")

        # Chained/compound expressions must NOT trigger false positives (e.g. 7+5=28 inside 4·7+5 = 28+5 = 33)
        chained_ok = verify_math_expressions("Verification: 4(10-3)+5 = 4·7+5 = 28+5 = 33 ✓. Also 10 - 2 * 3 = 4 and 2 * 3 + 4 = 10.")
        self.assertTrue(chained_ok["ok"], chained_ok)
        from ultron.core.orchestrator import self_check_response

        sc_chain = self_check_response("Verification: 4(10-3)+5 = 4·7+5 = 28+5 = 33 ✓.")
        self.assertTrue(sc_chain.passed, sc_chain.issues)
        self.assertNotIn("math_mismatch", sc_chain.quality_flags)
        sc_bad = self_check_response("Result: 12 * 12 = 150.")
        self.assertFalse(sc_bad.passed)
        self.assertIn("math_mismatch", sc_bad.quality_flags)

        # Fenced Python code blocks with blank lines between methods must keep exact indentation
        from ultron.core.quality import deduplicate_paragraphs

        bt = "`" * 3
        code_block = (
            f"{bt}python\n"
            "class LRUCacheTTL:\n"
            "    __slots__ = ('_cap',)\n\n"
            "    def __init__(self, cap: int):\n"
            "        self._cap = cap\n\n"
            "    def get(self, key):\n"
            "        return None\n"
            f"{bt}"
        )
        # Case 1: no duplicate prose -> verbatim preservation
        clean_doc = f"Overview.\n\n{code_block}\n\nDone."
        out1, rem1 = deduplicate_paragraphs(clean_doc)
        self.assertFalse(rem1)
        self.assertEqual(out1, clean_doc)
        self.assertIn("\n\n    def __init__(", out1)
        self.assertIn("\n\n    def get(", out1)
        # Case 2: duplicate prose paragraph removed -> code indentation STILL preserved verbatim
        dup_para = "This repeated summary sentence should be collapsed once."
        dup_doc = f"{dup_para}\n\n{dup_para}\n\n{code_block}\n\n{dup_para}"
        out2, rem2 = deduplicate_paragraphs(dup_doc)
        self.assertTrue(rem2)
        self.assertEqual(out2.count(dup_para), 2)  # before & after fence are non-adjacent
        self.assertIn("\n\n    def __init__(", out2)
        self.assertIn("\n\n    def get(", out2)
        # Case 3: inline triple-backtick mention on one line must not start a fence
        inline_doc = f"Use {bt}code{bt} carefully.\n\n{dup_para}\n\n{dup_para}"
        out3, rem3 = deduplicate_paragraphs(inline_doc)
        self.assertTrue(rem3)
        self.assertEqual(out3.count(dup_para), 1)
        # Case 4: CRLF line endings with fenced block and duplicate prose
        crlf_doc = dup_doc.replace("\n", "\r\n")
        out4, rem4 = deduplicate_paragraphs(crlf_doc)
        self.assertTrue(rem4)
        self.assertIn("    def __init__(", out4)
        self.assertIn("    def get(", out4)
        # Case 5: unclosed fence during streaming keeps indentation intact
        unclosed = f"{bt}python\nclass Streamed:\n\n    def run(self):\n        pass"
        out5, rem5 = deduplicate_paragraphs(unclosed)
        self.assertFalse(rem5)
        self.assertEqual(out5, unclosed)

        ce = ConfidenceEngine()
        self.assertEqual(ce.assess(deterministic_verified=True).tier, "verified")
        self.assertEqual(ce.assess(authoritative_sources=2).tier, "verified")
        self.assertEqual(ce.assess(project_grounded=True).tier, "strongly_supported")
        self.assertEqual(ce.assess().tier, "reasonable_assumption")
        self.assertEqual(ce.assess(has_conflicts=True, total_sources=2).tier, "uncertain")
        self.assertEqual(ce.assess(missing_evidence=True).tier, "unknown")


class TestPersistentTaskManager(unittest.TestCase):
    def test_restart_persistence_idempotency_and_approval(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "ultron.db"
            planner = PlanningEngine()
            plan = planner.create_plan("Check diagnostics then delete obsolete temp files")

            tm1 = PersistentTaskManager(db)
            created = tm1.create_task("Cleanup workflow", plan)
            tid = created["task_id"]
            self.assertEqual(created["state"], "pending")

            r1 = tm1.record_step_result(tid, "s1", ok=True, result="context loaded")
            self.assertTrue(r1["ok"])
            dup = tm1.record_step_result(tid, "s1", ok=True, result="context loaded again")
            self.assertTrue(dup["duplicate_skipped"])

            tm1.pause_task(tid, "Waiting for user")

            # Simulate full app restart by instantiating a brand-new manager over the same DB
            tm2 = PersistentTaskManager(db)
            loaded = tm2.get_task(tid)
            self.assertIsNotNone(loaded)
            self.assertEqual(loaded["state"], "paused")
            self.assertIn("s1", loaded["completed_steps"])

            resumed = tm2.resume_task(tid)
            self.assertTrue(resumed["ok"])
            tm2.record_step_result(tid, "s2", ok=True, result="diagnostics ok")

            # Step s3 has confirm risk -> must halt awaiting approval
            gate = tm2.record_step_result(tid, "s3", ok=True, result="should not run")
            self.assertFalse(gate["ok"])
            self.assertTrue(gate["requires_approval"])

            recheck = tm2.resume_task(tid)
            self.assertTrue(recheck["requires_approval"])

            tm2.grant_approval(tid, "s3")
            done3 = tm2.record_step_result(tid, "s3", ok=True, result="deleted safely")
            self.assertTrue(done3["ok"])
            tm2.record_step_result(tid, "s4", ok=True, result="verified")
            prog = tm2.progress_report(tid)
            self.assertEqual(prog["state"], "completed")
            self.assertEqual(prog["progress_pct"], 100.0)


class TestDiagnosticsAndEnvironmentTwin(unittest.TestCase):
    def test_project_analyzer_and_predictive_diagnostics(self) -> None:
        repo_root = Path(__file__).resolve().parent.parent
        pa = ProjectAnalyzer()
        info = pa.inspect_project(repo_root, max_files=120)
        self.assertTrue(info["ok"])
        self.assertGreater(info["file_count"], 10)
        self.assertIn(".py", info["extensions"])
        self.assertTrue(info["git"]["is_git"])

        pred = PredictiveDiagnostics().analyze(
            api_logs=[{"ok": False, "status_code": 429, "error_kind": "rate_limit"}] * 3,
            memory_pressure_pct=86.5,
            disk_free_gb=12.0,
        )
        self.assertGreaterEqual(len(pred["potential_risks"]), 3)

    def test_environment_twin_and_activity_privacy(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "ultron.db"
            twin = DigitalEnvironmentTwin(db, activity_enabled=True)
            self.assertTrue(twin.refresh_hardware_node()["ok"])
            fake_tok = "gs" + "k_" + "1234567890abcdefghij"
            bad = twin.upsert_node("secret:test", "config", "Bad", {"api_key": fake_tok})
            self.assertFalse(bad["ok"])

            twin.log_activity("project", "Edited knowledge_graph.py", project_name="ultron")
            acts = twin.inspect_activity(limit=10)
            self.assertEqual(len(acts), 1)
            twin.clear_activity()
            self.assertEqual(len(twin.inspect_activity(limit=10)), 0)


class TestResearchIntel(unittest.TestCase):
    def test_conflicts_academic_and_youtube_parsers(self) -> None:
        c = analyze_research_conflicts([
            {"title": "Bench A", "snippet": "Framework supports async streaming with 120ms latency.", "url": "https://docs.python.org/3/", "reliability": 0.95},
            {"title": "Bench B", "snippet": "Framework does not support async streaming with 340ms latency.", "url": "https://reddit.com/r/dev", "reliability": 0.55},
        ])
        self.assertTrue(c["has_conflicts"])

        self.assertEqual(classify_academic_source("https://arxiv.org/abs/2501.00001")["publication_type"], "preprint")
        self.assertEqual(classify_academic_source("https://www.nature.com/articles/s41586-025-1")["publication_type"], "peer_reviewed")

        self.assertEqual(extract_youtube_video_id("https://www.youtube.com/watch?v=dQw4w9WgXcQ"), "dQw4w9WgXcQ")
        self.assertEqual(extract_youtube_video_id("https://youtu.be/dQw4w9WgXcQ"), "dQw4w9WgXcQ")
        segs = parse_youtube_caption_xml('<transcript><text start="1.5" dur="2.0">Hello &amp; world</text></transcript>')
        self.assertEqual(segs[0]["text"], "Hello & world")

    def test_website_monitor_and_research_tracker(self) -> None:
        cfg = UltronConfig()
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "ultron.db"
            wm = WebsiteMonitor(db, cfg.web)
            # SSRF guard must block localhost
            blocked = wm.add_site("http://127.0.0.1:8080/secret", label="local")
            self.assertFalse(blocked["ok"])

            with unittest.mock.patch("ultron.skills.web_agent.validate_url", return_value=(True, "https://example.com/docs", "")):
                added = wm.add_site("https://example.com/docs", label="Docs")
            self.assertTrue(added["ok"])
            sid = added["site"]["id"]
            b1 = wm.evaluate_snapshot(sid, "Version 1.0\nStable release")
            self.assertFalse(b1["changed"])
            b2 = wm.evaluate_snapshot(sid, "Version 1.1\nNew feature")
            self.assertTrue(b2["changed"])
            self.assertIn("Version 1.1", b2["diff"])
            wm.set_paused(sid, True)
            self.assertTrue(wm.check_site(sid).get("paused"))
            self.assertTrue(wm.delete_site(sid)["ok"])

            rt = ResearchTracker(db)
            rec = rt.create_research("Groq tool calling latency")
            rid = rec["research_id"]
            rt.append_progress(
                rid,
                queries=["groq tool calling docs"],
                sources=[{"title": "Groq Docs", "url": "https://console.groq.com/docs/tool-use"}],
                findings=["Supports OpenAI-compatible function calling."],
                unresolved=["Compare streaming latency under load."],
                conclusions="Ready for production routing.",
            )
            md = rt.render_report(rid)
            self.assertIn("Groq Docs", md)
            self.assertIn("Unresolved Questions", md)


class TestWorkflowsAndCrossDevice(unittest.TestCase):
    def test_workflow_lifecycle_and_approval_gate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            wf = WorkflowEngine(Path(tmp) / "ultron.db")
            wf.register_handler("ping", lambda p: {"ok": True, "echo": p.get("msg")})
            rec = wf.create_workflow("Ping WF", "ping", condition={"ready": True}, params={"msg": "hi"}, requires_approval=True)
            wid = rec["workflow_id"]

            self.assertTrue(wf.run_workflow(wid, approved=False)["requires_approval"])
            self.assertTrue(wf.run_workflow(wid, approved=True, context={"ready": False})["skipped"])
            ran = wf.run_workflow(wid, approved=True, context={"ready": True})
            self.assertTrue(ran["ok"])
            self.assertEqual(ran["result"]["echo"], "hi")
            wf.set_state(wid, "paused")
            self.assertFalse(wf.run_workflow(wid, approved=True)["ok"])

    def test_cross_device_auth_scopes_sessions_and_bind_guard(self) -> None:
        self.assertTrue(is_safe_bind_host("127.0.0.1")[0])
        self.assertFalse(is_safe_bind_host("0.0.0.0")[0])
        self.assertTrue(is_safe_bind_host("10.8.0.2", allow_vpn_private=True)[0])
        self.assertFalse(is_safe_bind_host("8.8.8.8", allow_vpn_private=True)[0])

        with tempfile.TemporaryDirectory() as tmp:
            auth = CrossDeviceAuthManager(Path(tmp) / "ultron.db")
            reg = auth.register_device("Phone", "android", scopes=["chat", "read_memory"])
            self.assertTrue(reg["ok"])
            tok = reg["bearer_token"]
            self.assertTrue(auth.verify_device_token(tok, required_scope="chat")["ok"])
            self.assertFalse(auth.verify_device_token(tok, required_scope="automation")["ok"])

            sess = auth.issue_session_token(reg["device_id"], ["chat"], ttl_sec=600)
            self.assertTrue(auth.verify_session_token(sess, required_scope="chat")["ok"])
            self.assertFalse(auth.verify_session_token(sess + "tampered")["ok"])

            # Never exposes bearer tokens or hashes in device listings
            listing = auth.list_devices()
            self.assertNotIn("token_hash", listing[0])
            self.assertNotIn("bearer_token", listing[0])

            auth.revoke_device(reg["device_id"])
            self.assertFalse(auth.verify_device_token(tok)["ok"])
            self.assertFalse(auth.verify_session_token(sess)["ok"])


class TestUltronCoreIntegrationAndApi(unittest.TestCase):
    def test_butler_core_end_to_end_and_http_api(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = UltronConfig()
            cfg.butler.db_path = str(Path(tmp) / "ultron.db")
            cfg.butler.rag_db_path = str(Path(tmp) / "rag.db")
            butler = AIButler(cfg)
            try:
                # LearningEngine automatically feeds KnowledgeGraph
                lres = butler.learning.learn_text(
                    "FastAPI supports Python. ULTRON uses Groq.",
                    title="Stack notes",
                    topic="architecture",
                    source_type="user_taught",
                    compute_embeddings=False,
                )
                self.assertTrue(lres["ok"])
                self.assertGreaterEqual(lres.get("kg_relations_added", 0), 1)
                self.assertGreaterEqual(butler.core.kg.stats()["relations"], 1)

                # Central orchestration & persistence
                packet = butler.core.plan_and_route(
                    "Research Python asyncio then write tests then delete obsolete temp logs",
                    has_active_project=True,
                    create_task=True,
                )
                self.assertTrue(packet.persisted_task_id)
                self.assertTrue(packet.requires_approval)
                self.assertIn("thinking", packet.events_emitted)

                # Output verification
                v = butler.core.verify_output("25 * 4 = 100 is exact.", user_text="Calculate 25 * 4")
                self.assertTrue(v["passed"])
                self.assertEqual(v["confidence"]["tier"], "verified")

                # Localhost read-only /api/core/* contract for Codex
                srv = ProviderDiagnosticServer(
                    get_diagnostics=lambda: {"status": "CONNECTED"},
                    get_logs=lambda n: [],
                    port=0,
                    core_api=butler.core,
                )
                self.assertTrue(srv.start())
                try:
                    base = f"http://127.0.0.1:{srv.port}"
                    for ep in ("/api/core/status", "/api/core/diagnostics", "/api/core/kg", "/api/core/tasks", "/api/core/devices"):
                        with urllib.request.urlopen(base + ep, timeout=5) as resp:
                            data = json.loads(resp.read().decode("utf-8"))
                            self.assertEqual(resp.status, 200)
                            self.assertTrue(data["ok"])
                finally:
                    srv.stop()
            finally:
                butler.close()

    def test_evolution_evaluation_framework(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            rep = run_evolution_evaluation(report_dir=tmp)
            self.assertEqual(rep["passed"], rep["total"])
            self.assertFalse(rep["auto_deploy_enabled"])
            self.assertTrue((Path(tmp) / "evolution_eval_report.json").is_file())
            self.assertTrue((Path(tmp) / "evolution_eval_report.md").is_file())

    def test_brain_core_commands_url_guard_and_shared_wiring(self) -> None:
        from ultron.core.awareness import EnvironmentAwareness
        from ultron.core.brain import UltronBrain
        from ultron.core.filesystem_tool import extract_windows_paths

        self.assertEqual(extract_windows_paths('parse "https://example.com/search?q=ultron"'), [])
        self.assertEqual(extract_windows_paths("visit https://example.com/a/b"), [])
        self.assertEqual(
            extract_windows_paths(r"access C:\Users\DEVARAPALLI CHARAN\Desktop\Charan\Ai Projects\ultron\main and learn about yourself."),
            [r"C:\Users\DEVARAPALLI CHARAN\Desktop\Charan\Ai Projects\ultron\main"],
        )

        with tempfile.TemporaryDirectory() as tmp:
            from ultron.config import UltronConfig

            tp = Path(tmp)
            cfg = UltronConfig(output_dir=str(tp / "out"))
            cfg.butler.db_path = str(tp / "ultron.db")
            cfg.butler.rag_db_path = str(tp / "rag.db")
            cfg.ai.provider = "groq"
            cfg.ai.groq_model = "openai/gpt-oss-120b"
            cfg.web.enabled = False
            brain = UltronBrain(cfg)
            try:
                # Shared live references (no duplicate EventBus / missing filesystem_tool / request_logger)
                self.assertIs(brain.core.events, brain.events)
                self.assertIs(brain.core.filesystem_tool, brain.fs)
                self.assertIs(brain.core.diagnostics.filesystem_tool, brain.fs)
                self.assertIs(brain.core.diagnostics.request_logger, brain.butler.llm.request_logger)

                # Real active model ID reported in status_summary
                st = brain.core.status_summary()
                self.assertEqual(st["provider"], "groq")
                self.assertEqual(st["model"], "openai/gpt-oss-120b")
                self.assertFalse(st["local_models_enabled"])

                # awareness.py calls min_hits=2 without silently throwing
                aw = EnvironmentAwareness(memory=brain.butler.memory)
                brain.butler.memory.record_episode("tool", "disk error", "timeout", ok=False)
                brain.butler.memory.record_episode("tool", "disk error", "timeout", ok=False)
                snap = aw.snapshot()
                self.assertGreaterEqual(len(snap["recurring_errors"]), 1)

                # End-to-end UltronBrain core commands
                self.assertIn("ULTRON CORE Status", brain.process("core status").reply)
                self.assertIn("Self-Diagnostic Report", brain.process("run diagnostics").reply)
                self.assertIn("Persistent Knowledge Graph", brain.process("knowledge graph").reply)
                brain.core.kg.ingest_text("TensorFlow is a machine learning framework. TensorFlow supports Python.")
                self.assertIn("TensorFlow", brain.process("kg query TensorFlow").reply)
                self.assertIn("Execution Plan:", brain.process("create plan to audit database and write report").reply)
                self.assertIn("Persistent Tasks", brain.process("persistent tasks").reply) if brain.core.task_manager.list_tasks() else self.assertIn("No persistent tasks", brain.process("persistent tasks").reply)
                self.assertIn("Digital Environment Twin", brain.process("environment twin").reply)
                self.assertIn("Recorded Activity", brain.process("activity log").reply)
                self.assertIn("Cleared", brain.process("clear activity").reply)
                self.assertIn("Monitored Websites", brain.process("monitored sites").reply)
                self.assertIn("Tracked Research Projects", brain.process("research tracker").reply)
                self.assertIn("Workflows", brain.process("workflows").reply)
                self.assertIn("Trusted Devices", brain.process("trusted devices").reply)
                self.assertIn("ULTRON Evolution Evaluation:", brain.process("run evolution eval").reply)
            finally:
                brain.butler.close()

    def test_researching_events_safe_writes_failover_and_calendar(self) -> None:
        from datetime import datetime, timedelta, timezone
        from unittest.mock import patch
        from ultron.config import UltronConfig
        from ultron.core.awareness import CalendarAdapter, EnvironmentAwareness, ProactiveMonitor
        from ultron.core.brain import UltronBrain
        from ultron.core.llm_providers import LLMRouter
        from ultron.core.orchestrator import EventBus
        from ultron.core.research import ResearchEngine
        from ultron.core.research_intel import WebsiteMonitor

        # 1. researching EventBus emission & clean transition back to thinking/idle
        bus = EventBus()
        seen_events: list[str] = []
        bus.subscribe(lambda pkt: seen_events.append(pkt["event"]))
        bus.emit("thinking", source="test")
        with tempfile.TemporaryDirectory() as tmp:
            tp = Path(tmp)
            cfg = UltronConfig(output_dir=str(tp / "out"))
            cfg.butler.db_path = str(tp / "u.db")
            cfg.butler.rag_db_path = str(tp / "r.db")
            cfg.web.enabled = True
            cfg.ai.provider = "offline"
            re_eng = ResearchEngine(cfg.web, events=bus)
            fake_search = {
                "ok": True,
                "results": [
                    {"title": "Python Docs", "url": "https://docs.python.org/3/", "snippet": "Official Python docs 3.15."},
                    {"title": "ArXiv Paper", "url": "https://arxiv.org/abs/2501.00001", "snippet": "Research preprint study."},
                ],
            }
            with patch("ultron.skills.web_agent.web_search", return_value=fake_search):
                deep = re_eng.deep_research("Python 3.15 docs")
            self.assertTrue(deep["ok"])
            self.assertIn("researching", seen_events)
            self.assertEqual(seen_events[-1], "thinking")
            self.assertEqual(deep["sources"][1]["academic"]["publication_type"], "preprint")

            # WebsiteMonitor emits researching -> restores idle on error
            bus.emit("idle", source="test")
            seen_events.clear()
            wm = WebsiteMonitor(tp / "u.db", cfg.web, events=bus)
            added = wm.add_site("https://example.com")
            self.assertTrue(added["ok"])
            with patch("ultron.core.research_intel.web_agent.validate_url", return_value=(True, "https://example.com", "")), patch(
                "ultron.core.research_intel.requests.get", side_effect=RuntimeError("offline")
            ):
                chk = wm.check_site(int(added["site"]["id"]))
            self.assertFalse(chk["ok"])
            self.assertEqual(seen_events, ["researching", "idle"])

            # 2. Permission-gated write tools: stage -> diff -> secret guard -> TOCTOU -> atomic write -> undo
            proj = tp / "ws"
            proj.mkdir()
            target_file = proj / "hello.txt"
            cfg.filesystem.allowed_directories = [str(proj)]
            cfg.require_confirmation = False
            b = UltronBrain(cfg)
            try:
                # Planning regex must NOT hijack casual "how do I plan..." questions
                self.assertIsNone(b._try_core_command("How do I plan a weekend trip?"))
                self.assertIsNotNone(b._try_core_command("create plan to check logs"))

                # LLM dispatch cannot bypass confirmation even if confirmed=True is passed
                staged = b.fs.dispatch("fs_create_file", {"path": str(target_file), "content": "line one\n", "confirmed": True})
                self.assertFalse(staged["ok"])
                self.assertTrue(staged["requires_confirmation"])
                self.assertFalse(target_file.exists())
                self.assertIn("+line one", staged["diff_preview"])

                # Secret literal blocked from staging
                fake_tok = "gs" + "k_" + "998877665544332211aabb"
                sec_block = b.fs.stage_create_file(str(proj / "bad.txt"), f"KEY={fake_tok}")
                self.assertEqual(sec_block["error_kind"], "secret_blocked")

                # Approve staged create -> file exists + audit entry recorded
                tok = staged["approval_token"]
                applied = b.fs.approve_pending_write(tok)
                self.assertTrue(applied["ok"])
                self.assertEqual(target_file.read_text(encoding="utf-8"), "line one\n")
                # Replay rejected
                self.assertFalse(b.fs.approve_pending_write(tok)["ok"])

                # Stage patch -> modify externally -> TOCTOU rejected
                patched = b.fs.stage_patch_file(str(target_file), "line one", "line two")
                self.assertTrue(patched["requires_confirmation"])
                target_file.write_text("externally modified\n", encoding="utf-8")
                self.assertEqual(b.fs.approve_pending_write(patched["approval_token"])["error_kind"], "file_changed")

                # Stage overwrite -> approve -> undo last action reverts cleanly
                ow = b.fs.stage_write_file(str(target_file), "final version\n")
                self.assertTrue(b.fs.approve_pending_write(ow["approval_token"])["ok"])
                self.assertEqual(target_file.read_text(encoding="utf-8"), "final version\n")
                undo_res = b.process("undo last action")
                self.assertEqual(target_file.read_text(encoding="utf-8"), "externally modified\n")

                # Reject pending write discards cleanly
                rej = b.fs.stage_create_file(str(proj / "skip.txt"), "skip")
                self.assertTrue(b.fs.reject_pending_write(rej["approval_token"])["ok"])
                self.assertFalse((proj / "skip.txt").exists())

                # Unified context + AutonomousTaskRunner -> PersistentTaskManager mirror
                b.core.kg.ingest_text("ULTRON uses Groq. Groq is a cloud provider.")
                uctx = b.butler.retrieve_unified_context("Groq cloud", want_rag=False, want_sub=False, want_archive=False, want_learn=True)
                self.assertIn("Groq", uctx["learn"])
                g_res = b.butler.task_runner.run_goal("check system health")
                self.assertIn("run_id", g_res)
                self.assertTrue(any(t["task_id"] == g_res["run_id"] for t in b.core.task_manager.list_tasks()))
            finally:
                b.butler.close()

            # 3. Opt-in disclosed provider failover (default OFF; ON triggers on 429/404, NOT 401)
            cfg_fb = UltronConfig(output_dir=str(tp / "out"))
            cfg_fb.ai.provider = "groq"
            cfg_fb.ai.groq_api_key = "dummy-g"
            cfg_fb.ai.openai_api_key = "dummy-o"
            cfg_fb.ai.allow_provider_fallback = False
            cfg_fb.ai.failover_chain = ["openai"]
            router_off = LLMRouter(cfg_fb.ai)
            self.assertEqual(router_off._candidate_order("groq"), ["groq"])

            cfg_fb.ai.allow_provider_fallback = True
            router_on = LLMRouter(cfg_fb.ai)
            self.assertEqual(router_on._candidate_order("groq"), ["groq", "openai"])

            class _Resp:
                def __init__(self, status: int, body: dict[str, Any], text: str = "") -> None:
                    self.status_code = status
                    self.ok = 200 <= status < 300
                    self.text = text or json.dumps(body)
                    self.headers = {}
                    self._body = body

                def json(self) -> dict[str, Any]:
                    return self._body

            with patch.object(
                router_on,
                "_post",
                side_effect=[
                    _Resp(429, {}, "rate limit"),
                    _Resp(429, {}, "rate limit"),
                    _Resp(200, {"choices": [{"finish_reason": "stop", "message": {"content": "Failover reply"}}]}),
                ],
            ):
                res_fb = router_on.generate("hello failover")
            self.assertTrue(res_fb.ok)
            self.assertEqual(res_fb.provider, "openai")
            self.assertTrue(res_fb.fallback_from.startswith("groq/"))
            self.assertIn("429", res_fb.failover_reason)
            self.assertTrue(router_on.last_request_meta["failover_used"])
            self.assertTrue(router_on.get_diagnostics()["failover_used"])

            # HTTP 401 auth error must NOT fail over even when allow_provider_fallback=True
            with patch.object(router_on, "_post", return_value=_Resp(401, {}, "unauthorized")) as mp_auth:
                res_401 = router_on.generate("auth check")
            self.assertFalse(res_401.ok)
            self.assertEqual(mp_auth.call_count, 1)

            # 4. CalendarAdapter real RFC 5545 .ics parsing + briefing + ProactiveMonitor
            future_dt = (datetime.now(timezone.utc) + timedelta(hours=3)).strftime("%Y%m%dT%H%M%SZ")
            ics_file = tp / "cal.ics"
            ics_file.write_text(
                f"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nBEGIN:VEVENT\r\nSUMMARY:ULTRON Architecture\r\n Review\r\nDTSTART:{future_dt}\r\nLOCATION:Lab\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n",
                encoding="utf-8",
            )
            cal = CalendarAdapter(provider="ics", ics_path=str(ics_file))
            self.assertTrue(cal.status()["connected"])
            evs = cal.list_upcoming_events(limit=5, days_ahead=2)
            self.assertTrue(evs["ok"])
            self.assertEqual(evs["events"][0]["summary"], "ULTRON ArchitectureReview")
            pm = ProactiveMonitor(EnvironmentAwareness(), enabled=True, calendar=cal)
            self.assertTrue(any(a["kind"] == "calendar" for a in pm.evaluate()))
            # Google Calendar without env token reports honest auth_missing without exposing secret
            cal_g = CalendarAdapter(provider="google_calendar", google_token_env="ULTRON_NONEXISTENT_CAL_TOK")
            self.assertEqual(cal_g.status()["status"], "auth_missing")


if __name__ == "__main__":
    unittest.main()
