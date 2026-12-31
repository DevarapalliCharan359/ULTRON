"""Unit tests for Vision bugfixes, Edge/OCR active context, closed-loop repo coding, watches, and bridge."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from ultron.config import UltronConfig
from ultron.core.agent_builder import AgentBuilder
from ultron.core.awareness import BackgroundWatchCoordinator, is_quiet_hours
from ultron.core.brain import UltronBrain
from ultron.core.cross_device import CrossDeviceAuthManager, CrossDeviceBridgeServer
from ultron.core.diagnostics import get_active_window_context
from ultron.core.vision import VisionEngine


class TestVisionAndDeepActiveContext(unittest.TestCase):
    def test_vision_capture_and_ocr_str_dict_fix(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            img = Path(tmp) / "shot.png"
            img.write_bytes(b"\x89PNG\r\n\x1a\nfake")
            ve = VisionEngine(llm_router=None, allow_screen=True)
            with (
                patch("ultron.skills.win11_settings.capture_screenshot", return_value={"ok": True, "file_path": str(img)}),
                patch("ultron.skills.win11_settings.ocr_image", return_value="ModuleNotFoundError: foo"),
            ):
                res = ve.capture_and_analyze_screen(permission_granted=True, output_dir=tmp)
            self.assertTrue(res["ok"])
            self.assertEqual(res["method"], "ocr_fallback")
            self.assertIn("ModuleNotFoundError", res["ocr_text"])

            with patch("ultron.skills.win11_settings.ocr_image", return_value={"ok": True, "text": "DictOCR", "engine": "winocr"}):
                res2 = ve.analyze_image(img)
            self.assertTrue(res2["ok"])
            self.assertEqual(res2["ocr_text"], "DictOCR")

    def test_active_window_edge_and_gated_screen_ocr(self) -> None:
        fake_secret = "gsk_ScreenSecretToken99887766"
        with patch(
            "ultron.skills.edge_browser.list_edge_tabs_cdp",
            return_value={"ok": True, "tabs": [{"title": "GitHub", "url": "https://github.com/example"}]},
        ):
            ctx_no_perm = get_active_window_context(include_edge_tab=True, include_screen_ocr=True, permission_granted=False)
        self.assertEqual(ctx_no_perm["edge_tabs"][0]["url"], "https://github.com/example")
        self.assertFalse(ctx_no_perm["screenshot_captured"])
        self.assertIn("permission", ctx_no_perm["screen_error"].lower())

        class _FakeVision:
            def capture_and_analyze_screen(self, *_a, **_kw):
                return {"ok": True, "ocr_text": f"Error log key={fake_secret}"}

        ctx_ok = get_active_window_context(
            include_screen_ocr=True,
            permission_granted=True,
            vision_engine=_FakeVision(),
        )
        self.assertTrue(ctx_ok["screenshot_captured"])
        self.assertTrue(ctx_ok["screen_had_secret"])
        self.assertNotIn(fake_secret, ctx_ok["screen_summary"])


class TestClosedLoopRepoPatch(unittest.TestCase):
    def test_preview_first_fix_retry_and_rollback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "calc.py"
            src.write_text("def add(a, b):\n    return a - b\n", encoding="utf-8")
            tst = root / "test_calc.py"
            tst.write_text(
                "import unittest\nfrom calc import add\nclass T(unittest.TestCase):\n    def test_add(self): self.assertEqual(add(2, 3), 5)\n",
                encoding="utf-8",
            )
            builder = AgentBuilder(llm=None, rag=None)  # type: ignore[arg-type]

            # 1. Preview only: does NOT mutate disk
            with patch.object(
                builder,
                "assist_project",
                return_value={"proposed_files": [{"path": "calc.py", "search": "return a - b", "replace": "return a + b"}], "reply": "Fix sign."},
            ):
                prev = builder.run_closed_loop_patch(root, "fix add", apply_changes=False, allow_roots=[root])
            self.assertTrue(prev["ok"])
            self.assertEqual(prev["stage"], "preview")
            self.assertTrue(prev["requires_approval"])
            self.assertIn("a - b", src.read_text(encoding="utf-8"))

            # 2. Apply broken patch -> test fails -> 1 retry fixes it -> verified
            calls = [
                {"proposed_files": [{"path": "calc.py", "search": "return a - b", "replace": "return a * b"}], "reply": "Bad try."},
                {"proposed_files": [{"path": "calc.py", "search": "return a * b", "replace": "return a + b"}], "reply": "Good fix."},
            ]
            with patch.object(builder, "assist_project", side_effect=calls):
                res = builder.run_closed_loop_patch(root, "fix add", apply_changes=True, max_fix_attempts=1, allow_roots=[root])
            self.assertTrue(res["ok"])
            self.assertEqual(res["stage"], "verified")
            self.assertEqual(res["fix_attempts"], 1)
            self.assertIn("a + b", src.read_text(encoding="utf-8"))

            # 3. Persistent failure rolls back cleanly
            src.write_text("def add(a, b):\n    return a - b\n", encoding="utf-8")
            with patch.object(
                builder,
                "assist_project",
                return_value={"proposed_files": [{"path": "calc.py", "search": "return a - b", "replace": "return a * b"}], "reply": "Still wrong."},
            ):
                rb = builder.run_closed_loop_patch(root, "fix add", apply_changes=True, max_fix_attempts=0, rollback_on_fail=True, allow_roots=[root])
            self.assertFalse(rb["ok"])
            self.assertTrue(rb["rolled_back"])
            self.assertIn("a - b", src.read_text(encoding="utf-8"))


class TestQuietHoursWatchCoordinator(unittest.TestCase):
    def test_quiet_hours_wrap_and_diff_alerts(self) -> None:
        self.assertTrue(is_quiet_hours(datetime(2026, 12, 31, 23, 0), start_hour=22, end_hour=7))
        self.assertTrue(is_quiet_hours(datetime(2026, 12, 31, 6, 30), start_hour=22, end_hour=7))
        self.assertFalse(is_quiet_hours(datetime(2026, 12, 31, 12, 0), start_hour=22, end_hour=7))

        wc = BackgroundWatchCoordinator(
            workspace_roots=[Path("C:/fake/repo")],
            quiet_start_hour=22,
            quiet_end_hour=7,
            cooldown_sec=3600.0,
            suppress_fullscreen=False,
        )
        # Quiet hour suppresses alerts
        qres = wc.tick(now_dt=datetime(2026, 12, 31, 23, 30), check_security=False, check_git=False)
        self.assertTrue(qres["suppressed"])
        self.assertEqual(qres["alerts"], [])

        sec_snaps = [
            {"exposed_ports": [{"ip": "0.0.0.0", "port": 135}], "startup_entries": [{"name": "A"}], "unsigned_downloads": [], "clipboard_secret_warning": False},
            {"exposed_ports": [{"ip": "0.0.0.0", "port": 135}, {"ip": "0.0.0.0", "port": 8888}], "startup_entries": [{"name": "A"}, {"name": "NewApp"}], "unsigned_downloads": [{"file": "x.exe"}], "clipboard_secret_warning": True},
        ]
        git_snaps = [
            {"ok": True, "branch": "main", "clean": True, "dirty_count": 0},
            {"ok": True, "branch": "main", "clean": False, "dirty_count": 3},
        ]
        idx_s = {"i": 0}
        idx_g = {"i": 0}

        def _sec():
            val = sec_snaps[idx_s["i"]]
            idx_s["i"] = min(1, idx_s["i"] + 1)
            return val

        def _git(_p):
            val = git_snaps[idx_g["i"]]
            idx_g["i"] = min(1, idx_g["i"] + 1)
            return val

        t1 = wc.tick(now_dt=datetime(2026, 12, 31, 12, 0), security_fn=_sec, git_fn=_git)
        self.assertEqual(t1["alerts"], [])  # Baseline set silently

        t2 = wc.tick(now_dt=datetime(2026, 12, 31, 12, 5), security_fn=_sec, git_fn=_git)
        kinds = {a["kind"] for a in t2["alerts"]}
        self.assertIn("security_port", kinds)
        self.assertIn("security_startup", kinds)
        self.assertIn("security_download", kinds)
        self.assertIn("security_clipboard", kinds)
        self.assertIn("git_dirty", kinds)

        # Immediate repeat tick deduplicates via cooldown
        t3 = wc.tick(now_dt=datetime(2026, 12, 31, 12, 6), security_fn=_sec, git_fn=_git)
        self.assertEqual(t3["alerts"], [])


class TestCrossDeviceBridgeServer(unittest.TestCase):
    @staticmethod
    def _req(url: str, *, method: str = "GET", token: str = "", body: dict | None = None) -> tuple[int, dict]:
        headers = {}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as err:
            try:
                return err.code, json.loads(err.read().decode("utf-8"))
            finally:
                err.close()

    def test_refuses_public_bind_and_enforces_scopes_and_revocation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            auth = CrossDeviceAuthManager(Path(tmp) / "dev.db")
            with self.assertRaises(ValueError):
                CrossDeviceBridgeServer(auth, host="0.0.0.0", port=0)

            reg = auth.register_device("Phone", "android", scopes=["chat", "automation"])
            tok = reg["bearer_token"]
            sess_tok = auth.issue_session_token(reg["device_id"], ["chat", "system_read"])

            srv = CrossDeviceBridgeServer(
                auth,
                host="127.0.0.1",
                port=0,
                chat_handler=lambda m, d: {"ok": True, "reply": f"echo:{m}", "from": d},
                status_handler=lambda: {"ok": True, "state": "ready"},
                protocol_handler=lambda name, approved: (
                    {"ok": False, "requires_approval": True, "error": "approval needed"}
                    if name == "lockdown" and not approved
                    else {"ok": True, "protocol": name}
                ),
            )
            base = srv.start()
            try:
                c_h, j_h = self._req(f"{base}/api/bridge/health")
                self.assertEqual(c_h, 200)
                self.assertTrue(j_h["ok"])

                c_noauth, _ = self._req(f"{base}/api/bridge/status")
                self.assertEqual(c_noauth, 401)

                # Device token lacks system_read -> 403
                c_scope, _ = self._req(f"{base}/api/bridge/status", token=tok)
                self.assertEqual(c_scope, 403)

                # Session token with system_read -> 200
                c_st, j_st = self._req(f"{base}/api/bridge/status", token=sess_tok)
                self.assertEqual(c_st, 200)
                self.assertFalse(j_st["credentials_exposed"])

                c_chat, j_chat = self._req(f"{base}/api/bridge/chat", method="POST", token=tok, body={"message": "ping"})
                self.assertEqual(c_chat, 200)
                self.assertEqual(j_chat["reply"], "echo:ping")

                # Lockdown NEVER auto-approved via bridge even with automation scope
                c_lock, j_lock = self._req(f"{base}/api/bridge/protocol", method="POST", token=tok, body={"name": "lockdown"})
                self.assertEqual(c_lock, 403)
                self.assertTrue(j_lock["requires_approval"])

                # Revocation immediately kills access
                auth.revoke_device(reg["device_id"])
                c_rev, _ = self._req(f"{base}/api/bridge/chat", method="POST", token=tok, body={"message": "ping"})
                self.assertEqual(c_rev, 401)
            finally:
                srv.stop()


class TestBrainNewWatchAndBridgeRoutes(unittest.TestCase):
    def test_brain_watch_bridge_and_e2e_harness(self) -> None:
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
                    ws = brain._try_core_command("watch status")
                    self.assertIsNotNone(ws)
                    self.assertIn("quiet_window", ws.reply)

                    bs = brain._try_core_command("bridge status")
                    self.assertIsNotNone(bs)
                    self.assertIn("localhost/VPN-only", bs.reply)

                    rp = brain._try_core_command("repo patch preview C:\\Windows\\System32 :: fix stuff")
                    self.assertIsNotNone(rp)
                    self.assertEqual(rp.error_kind, "permission_denied")
                finally:
                    brain.butler.rag.close()
                    brain.perf.close()


if __name__ == "__main__":
    unittest.main()
