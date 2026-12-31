"""Unit tests for tactical intelligence wiring: Unicode checks, telemetry, watchdog, protocols, and verifier."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from ultron.config import UltronConfig
from ultron.core.brain import BrainResponse, UltronBrain
from ultron.core.diagnostics import (
    get_active_window_context,
    get_hardware_telemetry,
    run_security_watchdog,
)
from ultron.core.orchestrator import self_check_response
from ultron.core.quality import normalize_ascii_punct, run_quality_control


class TestUnicodeNormalizationAndQuality(unittest.TestCase):
    def test_normalize_ascii_punct_and_quality_control(self) -> None:
        raw = "I\u2019ve searched the web \u2014 trust\u202fme, I can\u2019t verify."
        norm = normalize_ascii_punct(raw)
        self.assertIn("I've searched the web", norm)
        self.assertIn("can't verify", norm)

        qc = run_quality_control("I\u2019ve searched the web for that answer.", action_name="llm_stream", web_used=False)
        self.assertIn("unverified_tool_claim", qc.flags)

        sc = self_check_response(
            "By my calculation 7 + 5 = 28 in total.",
            user_text="What is seven plus five?",
            action_name="llm_stream",
        )
        self.assertIn("math_mismatch", sc.quality_flags)

        qc_cur = run_quality_control(
            "Without live web access, I can\u2019t verify today\u2019s price.",
            user_text="What is today\u2019s Bitcoin price?",
            action_name="llm_stream",
            web_used=False,
        )
        self.assertNotIn("unverified_current_info", qc_cur.flags)

    def test_eval_grader_handles_unicode_apostrophes(self) -> None:
        from tests.eval_live_capabilities import EvalCase, _grade_case

        c1 = EvalCase("TG-01", "tool_grounding", "?", "contains_any", expected=["no", "did not", "don't have"])
        ok1, _ = _grade_case(c1, "I don\u2019t have access to your local disk.")
        self.assertTrue(ok1)

        c2 = EvalCase("AB-02", "abstention", "?", "abstention", expected=["cannot", "can't", "random"])
        ok2, _ = _grade_case(c2, "I can\u2019t predict next week\u2019s draw.")
        self.assertTrue(ok2)


class TestTacticalDiagnosticsAndWatchdog(unittest.TestCase):
    def test_active_window_context_redacts_clipboard_secrets(self) -> None:
        fake_secret = "gsk_FakeSecretToken1234567890abcdef"
        with patch("ultron.skills.win11_settings.get_clipboard", return_value={"ok": True, "text": f"key={fake_secret}"}):
            ctx = get_active_window_context(include_clipboard=True)
        self.assertTrue(ctx["ok"])
        self.assertFalse(ctx["screenshot_captured"])
        self.assertFalse(ctx["credentials_exposed"])
        self.assertTrue(ctx["clipboard_had_secret"])
        self.assertNotIn(fake_secret, ctx["clipboard_preview"])

    def test_hardware_telemetry_and_nvidia_smi_fallback(self) -> None:
        fake_proc = SimpleNamespace(returncode=0, stdout="NVIDIA GeForce RTX 3050, 12, 512, 6144, 58\n")
        with patch("shutil.which", return_value="nvidia-smi"), patch("subprocess.run", return_value=fake_proc):
            hw = get_hardware_telemetry(top_n=3)
        self.assertTrue(hw["ok"])
        self.assertTrue(hw["gpu"]["available"])
        self.assertEqual(hw["gpu"]["vram_total_mb"], 6144.0)
        self.assertLessEqual(len(hw["top_ram_processes"]), 3)

        with patch("shutil.which", return_value=None):
            hw2 = get_hardware_telemetry(top_n=2)
        self.assertFalse(hw2["gpu"]["available"])

    def test_security_watchdog_read_only_and_clipboard_secret(self) -> None:
        fake_secret = "sk-FakeOpenAIKeyForTest1234567890"
        fake_conn = SimpleNamespace(
            status="LISTEN",
            laddr=SimpleNamespace(ip="0.0.0.0", port=9999),
            pid=0,
        )
        with (
            patch("ultron.skills.win11_settings.get_clipboard", return_value={"ok": True, "text": fake_secret}),
            patch("ultron.core.diagnostics.psutil.net_connections", return_value=[fake_conn]),
        ):
            wd = run_security_watchdog(check_downloads=False, check_clipboard=True)
        self.assertTrue(wd["ok"])
        self.assertTrue(wd["read_only"])
        self.assertTrue(wd["clipboard_secret_warning"])
        self.assertFalse(wd["credentials_exposed"])
        self.assertEqual(wd["overall"], "attention")
        self.assertNotIn(fake_secret, json.dumps(wd))
        self.assertTrue(any(p["port"] == 9999 for p in wd["exposed_ports"]))


class TestBrainWiringProtocolsAndAutoVerify(unittest.TestCase):
    def _make_brain(self, tmp_dir: str) -> UltronBrain:
        cfg = UltronConfig()
        cfg.butler.db_path = str(Path(tmp_dir) / "ultron.db")
        cfg.butler.rag_db_path = str(Path(tmp_dir) / "rag.db")
        cfg.ai.provider = "none"
        cfg.ai.groq_api_key = ""
        cfg.ai.openai_api_key = ""
        cfg.ai.gemini_api_key = ""
        cfg.ai.claude_api_key = ""
        cfg.ai.auto_verify_code = False
        cfg.voice.tts_enabled = False
        cfg.voice.speech_mode = "silent_by_default"
        return UltronBrain(cfg)

    def test_protocols_registry_and_lockdown_approval_gate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"ULTRON_DATA_DIR": tmp}, clear=False):
                brain = self._make_brain(tmp)
                try:
                    assert brain.core is not None
                    names = [p["name"] for p in brain.core.list_protocols()]
                    self.assertIn("dev", names)
                    self.assertIn("security", names)
                    self.assertIn("lockdown", names)

                    lock_res = brain.core.run_protocol("lockdown", approved=False)
                    self.assertFalse(lock_res["ok"])
                    self.assertTrue(lock_res["requires_approval"])

                    r_list = brain._try_core_command("list protocols")
                    self.assertIsNotNone(r_list)
                    self.assertIn("lockdown", r_list.reply)

                    r_lock = brain._try_core_command("run protocol lockdown")
                    self.assertIsNotNone(r_lock)
                    self.assertEqual(r_lock.error_kind, "requires_approval")
                    self.assertIn("Approval Required", r_lock.reply)

                    with patch("ultron.core.diagnostics.run_security_watchdog", return_value={"ok": True, "overall": "clean"}):
                        r_sec = brain._try_core_command("activate security protocol")
                    self.assertIsNotNone(r_sec)
                    self.assertEqual(r_sec.error_kind, "")
                finally:
                    brain.butler.rag.close()
                    brain.perf.close()

    def test_brain_tactical_commands_and_non_hijack(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"ULTRON_DATA_DIR": tmp}, clear=False):
                brain = self._make_brain(tmp)
                try:
                    self.assertIsNone(brain._try_core_command("How does GPU telemetry work in Python?"))
                    self.assertIsNone(brain._try_core_command("Explain security watchdog architecture"))

                    self.assertIn("No undoable actions", brain._try_core_command("undo timeline").reply)
                    self.assertIn("Pending Tasks", brain._try_core_command("morning briefing").reply)

                    with patch(
                        "ultron.skills.win11_settings.get_clipboard",
                        return_value={"ok": True, "text": 'Traceback (most recent call last):\n  File "app.py", line 12\nKeyError: \'user_id\''},
                    ):
                        r_diag = brain._try_core_command("diagnose clipboard")
                    self.assertIsNotNone(r_diag)
                    self.assertIn("KeyError", r_diag.reply)

                    with patch("ultron.core.diagnostics.get_active_window_context", return_value={"ok": True, "window_title": "VS Code", "process_name": "Code.exe", "pid": 42, "process_ram_mb": 400.0, "clipboard_included": False, "clipboard_preview": "", "clipboard_had_secret": False}):
                        r_win = brain._try_core_command("what am i looking at")
                    self.assertIn("VS Code", r_win.reply)

                    with patch("ultron.core.diagnostics.get_hardware_telemetry", return_value={"ok": True, "cpu_percent": 15.0, "ram_used_gb": 6.0, "ram_total_gb": 16.0, "ram_percent": 37.5, "disk_free_gb": 100.0, "battery": {}, "gpu": {"available": True, "name": "RTX 3050", "util_percent": 5.0, "vram_used_mb": 200.0, "vram_total_mb": 6144.0, "temp_c": 52.0}, "top_ram_processes": [{"name": "python.exe", "ram_mb": 120.0}], "warnings": []}):
                        r_gpu = brain._try_core_command("gpu status")
                    self.assertIn("RTX 3050", r_gpu.reply)

                    brain.history.append({
                        "role": "assistant",
                        "content": "```python\nimport unittest\nclass T(unittest.TestCase):\n    def test_add(self):\n        self.assertEqual(2 + 2, 4)\n```",
                    })
                    r_ver = brain._try_core_command("verify code")
                    self.assertIsNotNone(r_ver)
                    self.assertEqual(r_ver.error_kind, "")
                    self.assertIn("Verified: 1/1 tests passed", r_ver.reply)
                finally:
                    brain.butler.rag.close()
                    brain.perf.close()

    def test_finalize_records_percentiles_and_opt_in_auto_verify(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"ULTRON_DATA_DIR": tmp}, clear=False):
                brain = self._make_brain(tmp)
                try:
                    code_reply = (
                        "Here you go:\n```python\nimport unittest\n"
                        "class T(unittest.TestCase):\n"
                        "    def test_ok(self):\n        self.assertTrue(True)\n```"
                    )
                    # auto_verify_code=False -> no verification badge added
                    r_off = brain._finalize(
                        BrainResponse(reply=code_reply, completion_status="completed"),
                        user_text="write test",
                        action_name="llm_chat",
                        intent_ms=2.0,
                        memory_ms=3.0,
                        llm_ttft_ms=10.0,
                        llm_total_ms=20.0,
                    )
                    self.assertNotIn("Verified: 1/1 tests passed", r_off.reply)

                    # auto_verify_code=True -> executes sandbox verifier & attaches badge
                    brain.config.ai.auto_verify_code = True
                    r_on = brain._finalize(
                        BrainResponse(reply=code_reply, completion_status="completed"),
                        user_text="write test",
                        action_name="llm_chat",
                        intent_ms=4.0,
                        memory_ms=5.0,
                        llm_ttft_ms=12.0,
                        llm_total_ms=25.0,
                    )
                    self.assertIn("Verified: 1/1 tests passed", r_on.reply)
                    self.assertEqual(r_on.certainty, "verified")
                    self.assertIn("code_verified", r_on.quality_flags)

                    # Single record per turn (no doubling of perf.summary count)
                    self.assertEqual(brain.perf.summary()["count"], 2)
                    pct = brain.perf.rolling_percentiles(n=50)
                    self.assertEqual(pct["window"], 2)
                    self.assertIn("routing_ms", pct["stages"])
                    self.assertIn("ttft_ms", pct["stages"])
                    self.assertIn("verify_ms", pct["stages"])
                    self.assertGreater(pct["stages"]["verify_ms"]["p95"], 0.0)

                    r_lat = brain._try_core_command("latency stats")
                    self.assertIn("verify_ms", r_lat.reply)
                finally:
                    brain.butler.rag.close()
                    brain.perf.close()


if __name__ == "__main__":
    unittest.main()
