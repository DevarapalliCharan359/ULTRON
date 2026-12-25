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


if __name__ == "__main__":
    unittest.main()
