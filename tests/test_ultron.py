"""Unit tests for ULTRON core brain, safety gates, Butler/RAG, Web, Audio, Voice, and Win11 skills."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ultron.config import EmailConfig, UltronConfig, WebConfig
from ultron.core.agent_builder import AgentBuilder
from ultron.core.brain import UltronBrain
from ultron.core.memory import ButlerMemory
from ultron.core.rag import RAGEngine
from ultron.core.safety import RiskLevel, check_command_safety
from ultron.core.voice import build_ssml, compose_spoken_response, strip_wake_word
from ultron.skills import (
    app_verifier,
    audio_devices,
    data_processor,
    email_skill,
    launcher,
    web_agent,
    win11_architect,
    win11_settings,
)


class TestSafety(unittest.TestCase):
    def test_blocked_destructive_commands(self) -> None:
        self.assertEqual(check_command_safety("format c:"), RiskLevel.BLOCKED)
        self.assertEqual(check_command_safety("rd /s /q C:\\Windows"), RiskLevel.BLOCKED)
        self.assertEqual(check_command_safety("reg delete hklm\\software"), RiskLevel.BLOCKED)
        self.assertEqual(check_command_safety("open notepad"), RiskLevel.SAFE)


class TestWebSecurity(unittest.TestCase):
    def test_validate_url_ssrf_and_scheme(self) -> None:
        cfg = WebConfig()
        ok_http, upgraded, _ = web_agent.validate_url("http://example.com", cfg)
        self.assertTrue(ok_http)
        self.assertTrue(upgraded.startswith("https://"))

        ok_local, _, err_local = web_agent.validate_url("https://127.0.0.1/admin", cfg)
        self.assertFalse(ok_local)
        self.assertIn("local", err_local.lower())

        ok_file, _, _ = web_agent.validate_url("file:///C:/Windows/win.ini", cfg)
        self.assertFalse(ok_file)


class TestAudioAndVoice(unittest.TestCase):
    def test_audio_enumeration_and_rms(self) -> None:
        devs = audio_devices.list_audio_devices()
        self.assertTrue(devs["ok"])
        self.assertIn("inputs", devs)
        self.assertIn("outputs", devs)
        self.assertEqual(audio_devices.compute_pcm16_rms(b"\x00\x00\x00\x00"), 0.0)

    def test_voice_ssml_and_wake_word(self) -> None:
        matched, cmd = strip_wake_word("Hey Ultron, check system health", "ultron")
        self.assertTrue(matched)
        self.assertEqual(cmd, "check system health")

        ssml = build_ssml("System ready. How can I help?", rate=2)
        self.assertIn("<speak", ssml)
        self.assertIn("<break", ssml)

        spoken = compose_spoken_response("**Title**\n```python\nprint(1)\n```\nDone.")
        self.assertNotIn("print(1)", spoken)
        self.assertIn("Done", spoken)


class TestButlerMemoryAndRAG(unittest.TestCase):
    def test_memory_rag_and_agent_writes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            proj_dir = tmp_path / "sample_proj"
            proj_dir.mkdir()
            (proj_dir / "app.py").write_text(
                "def calculate_invoice_total(items):\n    return sum(i['price'] for i in items)\n",
                encoding="utf-8",
            )

            mem = ButlerMemory(tmp_path / "ultron.db")
            mem.register_project("sample_proj", str(proj_dir), stack="Python")
            task = mem.add_task("Write unit tests", project_name="sample_proj")
            self.assertEqual(task["status"], "pending")
            done = mem.complete_task(str(task["id"]))
            self.assertEqual(done["status"], "done")
            mem.add_note("Uses SQLite for storage", project_name="sample_proj")
            self.assertEqual(len(mem.search_notes("SQLite")), 1)

            rag = RAGEngine(tmp_path / "rag.db")
            idx_res = rag.index_directory(proj_dir, collection="sample_proj")
            self.assertTrue(idx_res["ok"])
            self.assertGreaterEqual(idx_res["chunks_added"], 1)

            hits = rag.query("calculate invoice total", collection="sample_proj")
            self.assertGreaterEqual(len(hits), 1)
            self.assertIn("calculate_invoice_total", hits[0]["content"])

            # Verify path-traversal guard on proposed agent file writes
            apply_res = AgentBuilder.apply_proposed_files(
                proj_dir,
                [
                    {"path": "helper.py", "content": "def ok(): return True\n"},
                    {"path": "../escape.txt", "content": "blocked"},
                ],
            )
            self.assertEqual(apply_res["written_count"], 1)
            self.assertTrue((proj_dir / "helper.py").is_file())
            self.assertFalse((tmp_path / "escape.txt").exists())


class TestLauncherAndWin11Settings(unittest.TestCase):
    def test_resolve_settings_and_urls(self) -> None:
        self.assertEqual(launcher.resolve_target("windows update"), ("settings", "ms-settings:windowsupdate"))
        self.assertEqual(launcher.resolve_target("microphone"), ("settings", "ms-settings:privacy-microphone"))
        self.assertEqual(launcher.resolve_target("github.com"), ("url", "https://github.com"))
        self.assertEqual(launcher.resolve_target("notepad")[0], "app")

    def test_readonly_win11_queries(self) -> None:
        theme = win11_settings.get_theme_mode()
        self.assertIn("ok", theme)
        plans = win11_settings.list_power_plans()
        self.assertTrue(plans["ok"])


class TestDataProcessor(unittest.TestCase):
    def test_profile_and_convert_csv(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            csv_file = tmp_path / "sales.csv"
            csv_file.write_text("item,qty,price\nA,2,10.5\nB,5,20.0\n", encoding="utf-8")

            profile = data_processor.profile_dataset(str(csv_file), tmp)
            self.assertTrue(profile["ok"])
            self.assertEqual(profile["rows"], 2)
            self.assertEqual(profile["columns"], 3)
            self.assertIn("qty", profile["numeric_summary"])
            self.assertTrue(Path(profile["chart_path"]).is_file())

            conv = data_processor.convert_dataset(str(csv_file), "json", tmp)
            self.assertTrue(conv["ok"])
            out_json = Path(conv["output_file"])
            self.assertTrue(out_json.is_file())
            loaded = json.loads(out_json.read_text(encoding="utf-8"))
            self.assertEqual(len(loaded), 2)


class TestWin11Architect(unittest.TestCase):
    def test_blueprint_and_scaffold(self) -> None:
        bp = win11_architect.generate_architecture_blueprint("Telemetry Watcher")
        self.assertIn("mermaid", bp)
        self.assertIn("Telemetry Watcher", bp)

        with tempfile.TemporaryDirectory() as tmp:
            res = win11_architect.scaffold_windows11_project("Telemetry Watcher", tmp)
            self.assertTrue(res["ok"])
            root = Path(res["root_path"])
            self.assertTrue((root / "ARCHITECTURE.md").is_file())
            self.assertTrue((root / "scripts" / "setup_win11.ps1").is_file())
            self.assertTrue((root / "scripts" / "register_startup_task.ps1").is_file())


class TestAppVerifier(unittest.TestCase):
    def test_health_and_verify_python(self) -> None:
        snap = app_verifier.system_health_snapshot()
        self.assertTrue(snap["ok"])
        self.assertGreater(snap["ram_total_gb"], 0)

        res = app_verifier.verify_app("python")
        self.assertTrue(res["ok"])
        self.assertTrue(res["executable_path"])
        self.assertTrue(res["sha256"])


class TestEmailAndBrainRouting(unittest.TestCase):
    def test_email_unconfigured_read(self) -> None:
        res = email_skill.read_recent_emails(EmailConfig())
        self.assertFalse(res["ok"])
        self.assertIn("not configured", res["message"])

    def test_brain_confirmation_gates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            cfg = UltronConfig(output_dir=str(tmp_path / "out"), require_confirmation=True)
            cfg.butler.db_path = str(tmp_path / "ultron.db")
            cfg.butler.rag_db_path = str(tmp_path / "rag.db")
            brain = UltronBrain(cfg)

            self.assertIsNotNone(brain.process("send email to alice@example.com subject Status body All green").pending_action)
            self.assertIsNotNone(brain.process("install VideoLAN.VLC").pending_action)
            self.assertIsNotNone(brain.process("search web latest python 3.15").pending_action)
            self.assertIsNotNone(brain.process("dark mode").pending_action)
            self.assertIsNotNone(brain.process("set volume to 50%").pending_action)

            scaffold_resp = brain.process("scaffold windows 11 app GuardBot")
            self.assertIsNotNone(scaffold_resp.pending_action)
            executed = scaffold_resp.pending_action.executor()
            self.assertTrue(executed["ok"])
            self.assertTrue(Path(executed["root_path"]).exists())

            briefing = brain.process("daily briefing")
            self.assertIsNone(briefing.pending_action)
            self.assertIn("Butler Briefing", briefing.reply)

            llms = brain.process("list llms")
            self.assertIn("claude", llms.reply.lower())
            self.assertIn("transformers", llms.reply.lower())

    @patch("ultron.skills.launcher.open_target", return_value={"ok": True, "message": "Opened settings: ms-settings:windowsupdate"})
    def test_brain_open_routing(self, mock_open: object) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            cfg = UltronConfig(output_dir=str(tmp_path / "out"))
            cfg.butler.db_path = str(tmp_path / "ultron.db")
            cfg.butler.rag_db_path = str(tmp_path / "rag.db")
            brain = UltronBrain(cfg)
            resp = brain.process("open windows update")
            self.assertIsNone(resp.pending_action)
            self.assertIn("ms-settings:windowsupdate", resp.reply)


if __name__ == "__main__":
    unittest.main()
