"""Unit tests for SymPy exact solver, domain calibration, temporal KG, sleep consolidation, playbooks, and critic loop."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from ultron.config import UltronConfig
from ultron.core.brain import UltronBrain
from ultron.core.knowledge_graph import KnowledgeGraph
from ultron.core.memory import ButlerMemory
from ultron.core.orchestrator import run_critic_verify_pass
from ultron.core.planning import DomainCalibrationTracker, solve_exact_math_problem


class TestSymbolicSolverAndCalibration(unittest.TestCase):
    def test_exact_sympy_solver_equations_systems_calculus_and_sandbox(self) -> None:
        r_eq = solve_exact_math_problem("4(x - 3) + 5 = 33")
        self.assertTrue(r_eq["ok"])
        self.assertEqual(r_eq["solutions"], ["10"])

        r_q = solve_exact_math_problem("x^2 - 5x + 6 = 0")
        self.assertTrue(r_q["ok"])
        self.assertEqual(r_q["solutions"], ["2", "3"])

        r_sys = solve_exact_math_problem("x + y = 10; x - y = 4")
        self.assertTrue(r_sys["ok"])
        self.assertEqual(r_sys["solutions"], [{"x": "7", "y": "3"}])

        r_comb = solve_exact_math_problem("C(10, 3) + 3!")
        self.assertTrue(r_comb["ok"])
        self.assertEqual(r_comb["result"], "126")

        r_diff = solve_exact_math_problem("derivative of x^3 + 2x")
        self.assertTrue(r_diff["ok"])
        self.assertEqual(r_diff["result"], "3*x**2 + 2")

        r_int = solve_exact_math_problem("integral of 3x^2")
        self.assertTrue(r_int["ok"])
        self.assertEqual(r_int["result"], "x**3 + C")

        # Unsafe Python expressions must be rejected
        r_bad = solve_exact_math_problem("__import__('os').system('echo hi')")
        self.assertFalse(r_bad["ok"])

    def test_domain_calibration_tracker_flags_weak_domain(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cal = DomainCalibrationTracker(Path(tmp) / "u.db")
            cal.record_outcome("coding", ok=True, source="verify")
            cal.record_outcome("coding", ok=True, source="verify")
            cal.record_outcome("wmi", ok=False, source="correction")
            cal.record_outcome("wmi", ok=False, source="correction")
            cal.record_outcome("wmi", ok=True, source="verify")
            sm = cal.summary()
            self.assertIn("wmi", sm["weak_domains"])
            self.assertNotIn("coding", sm["weak_domains"])
            self.assertEqual(sm["domains"]["coding"]["accuracy_pct"], 100.0)


class TestTemporalKnowledgeGraphAndSleepCycle(unittest.TestCase):
    def test_temporal_supersede_and_sleep_consolidation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "ultron.db"
            mem = ButlerMemory(db)
            kg = KnowledgeGraph(db)

            r1 = kg.upsert_temporal_relation("ULTRON", "uses_provider", "Ollama")
            r2 = kg.upsert_temporal_relation("ULTRON", "uses_provider", "Groq")
            self.assertTrue(r1["ok"] and r2["ok"])
            self.assertIn(r1["id"], r2["superseded_ids"])

            tl = kg.relation_timeline("ULTRON", "uses_provider")
            self.assertEqual(len(tl), 2)
            self.assertFalse(tl[0]["active"])
            self.assertEqual(tl[0]["superseded_by"], r2["id"])
            self.assertTrue(tl[1]["active"])

            # Insert duplicate subconscious memories + 1 secret memory + 1 chat message
            mem.log_message("user", "Permanent archive message", session_id="s1")
            mem.upsert_subconscious_memory("fact", "stack", "ULTRON uses Python.", confidence=0.9)
            import sqlite3
            from contextlib import closing
            with closing(sqlite3.connect(str(db))) as conn:
                conn.execute(
                    "INSERT INTO subconscious_memories(kind, topic, fact, confidence, hits, pinned, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    ("fact", "stack", "ULTRON uses Python.", 0.6, 2, 1, "2026-12-01 00:00:00 UTC", "2026-12-01 00:00:00 UTC"),
                )
                conn.execute(
                    "INSERT INTO subconscious_memories(kind, topic, fact, confidence, hits, pinned, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    ("fact", "leak", "GROQ_API_KEY=gsk_FakeSecretKeyValue123456", 0.99, 1, 0, "2026-12-01 00:00:00 UTC", "2026-12-01 00:00:00 UTC"),
                )
                conn.commit()

            cres = kg.consolidate_memory(mem)
            self.assertEqual(cres["duplicates_merged"], 1)
            self.assertGreaterEqual(cres["secrets_skipped"], 1)
            self.assertEqual(cres["archive_deleted"], 0)
            kept = mem.list_memories_filtered(topic="stack", limit=10)
            self.assertEqual(len(kept), 1)
            self.assertEqual(int(kept[0]["pinned"]), 1)
            self.assertGreaterEqual(float(kept[0]["confidence"]), 0.9)


class TestCriticLoopPlaybooksAndBrainCommands(unittest.TestCase):
    def test_critic_verify_pass_catches_math_and_code_bug_and_revises(self) -> None:
        class _FakeLLM:
            def __init__(self) -> None:
                self.calls = 0

            def generate(self, *_a, **_kw):
                self.calls += 1
                if self.calls == 1:
                    return SimpleNamespace(
                        ok=True,
                        text='{"pass": false, "defects": ["Off-by-one bug returns a - b instead of a + b"], "fix_instructions": "Use + operator."}',
                    )
                return SimpleNamespace(
                    ok=True,
                    text="Fixed:\n```python\ndef add(a, b): return a + b\nassert add(2, 3) == 5\n```\nAnd 7 + 5 = 12.",
                )

        bad_draft = "```python\ndef add(a, b): return a - b\nassert add(2, 3) == 5\n```\nSo 7 + 5 = 28."
        res = run_critic_verify_pass(
            bad_draft,
            user_text="Write add(a,b) and compute 7+5",
            llm_router=_FakeLLM(),
            allow_code_exec=True,
        )
        self.assertTrue(res["critic_ran"])
        self.assertTrue(res["revised"])
        self.assertTrue(res["critic_passed"])
        self.assertIn("a + b", res["final_text"])

    def test_playbooks_and_brain_mental_commands(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"ULTRON_DATA_DIR": tmp}, clear=False):
                cfg = UltronConfig()
                cfg.butler.db_path = str(Path(tmp) / "ultron.db")
                cfg.butler.rag_db_path = str(Path(tmp) / "rag.db")
                cfg.ai.provider = "none"
                cfg.ai.groq_api_key = ""
                cfg.voice.tts_enabled = False
                brain = UltronBrain(cfg)
                try:
                    # Secret blocked in playbook
                    bad_pb = brain.butler.learning.save_playbook("auth", "use gsk_FakeSecretKey999999999")
                    self.assertFalse(bad_pb["ok"])

                    r_save = brain._try_core_command("save playbook WinError 145 temp cleanup => Disable background log writers for unmanaged temp paths")
                    self.assertIn("Saved verified playbook", r_save.reply)

                    r_list = brain._try_core_command("playbooks WinError 145")
                    self.assertIn("background log writers", r_list.reply)

                    r_sym = brain._try_core_command("solve exact 4(x - 3) + 5 = 33")
                    self.assertIn("x = 10", r_sym.reply)

                    r_con = brain._try_core_command("consolidate memory")
                    self.assertIn("archive_deleted: 0", r_con.reply)

                    assert brain.core is not None
                    brain.core.kg.upsert_temporal_relation("App", "backend", "Flask")
                    brain.core.kg.upsert_temporal_relation("App", "backend", "FastAPI")
                    r_tl = brain._try_core_command("kg timeline App")
                    self.assertIn("ACTIVE", r_tl.reply)
                    self.assertIn("superseded", r_tl.reply)

                    r_cal = brain._try_core_command("metacognition stats")
                    self.assertIn("No empirical domain outcomes", r_cal.reply)

                    brain.history = [
                        {"role": "user", "content": "Compute 7 + 5"},
                        {"role": "assistant", "content": "It is 7 + 5 = 28."},
                    ]
                    r_cr = brain._try_core_command("critic check")
                    self.assertIn("DEFECTS FOUND", r_cr.reply)
                finally:
                    brain.butler.rag.close()
                    brain.perf.close()


if __name__ == "__main__":
    unittest.main()
