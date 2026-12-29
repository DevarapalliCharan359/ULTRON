"""Comprehensive unit tests for P0, P1, and P2 depth, reliability, and intelligence upgrades."""

from __future__ import annotations

import json
import os
import tempfile
import threading
import time
import unittest
import urllib.request
from email.utils import formatdate
from pathlib import Path
from unittest.mock import patch

from ultron.config import AIConfig, resolve_data_dir
from ultron.core.agent_builder import AgentBuilder
from ultron.core.awareness import CalendarAdapter, build_unified_briefing, read_git_workspace_health
from ultron.core.code_verifier import (
    audit_sandbox_ast,
    verify_python_code,
    verify_reply_python_blocks,
)
from ultron.core.diagnostics import diagnose_clipboard_or_screen
from ultron.core.llm_providers import (
    LLMRouter,
    ProviderRatePacer,
    _retry_delay_seconds,
    apply_context_budgets,
    compact_tool_result,
)
from ultron.core.memory import ButlerMemory as MemoryStore
from ultron.core.orchestrator import EventBus
from ultron.core.provider_verify import AIRequestLogger, ProviderDiagnosticServer
from ultron.core.rag import RAGEngine
from ultron.core.runtime_info import RuntimeVersionTracker
from ultron.core.telemetry import PerformanceTracker


class TestP0IsolationAndRuntime(unittest.TestCase):
    def test_ultron_data_dir_override(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"ULTRON_DATA_DIR": tmp}, clear=False):
                self.assertEqual(resolve_data_dir(), Path(tmp).resolve())
                logger = AIRequestLogger()
                entry = logger.log_request(provider="groq", model="test", ok=True, total_ms=12.0)
                self.assertTrue(entry["ok"])
                self.assertTrue((Path(tmp) / "logs" / "ai_requests.jsonl").is_file())

    def test_stale_code_detection_and_event(self) -> None:
        tracker = RuntimeVersionTracker()
        bus = EventBus()
        seen: list[dict] = []
        bus.subscribe(lambda pkt: seen.append(pkt))
        clean = tracker.check_code_status(
            simulated_disk_commit=tracker.running_commit,
            simulated_disk_fingerprint=tracker.running_fingerprint,
        )
        self.assertFalse(clean["code_update_available"])
        stale = tracker.emit_update_if_stale(bus, simulated_disk_commit="deadbee")
        self.assertTrue(stale["code_update_available"])
        self.assertTrue(stale["restart_recommended"])
        self.assertTrue(any(e["event"] == "code_update_available" for e in seen))


class TestP0CodeVerifier(unittest.TestCase):
    def test_valid_code_and_tests_pass(self) -> None:
        code = (
            "import unittest\n"
            "def add(a, b): return a + b\n"
            "class T(unittest.TestCase):\n"
            "    def test_add(self): self.assertEqual(add(2, 3), 5)\n"
        )
        res = verify_python_code(code, timeout_sec=8)
        self.assertTrue(res.executed)
        self.assertTrue(res.ok, res.stderr)
        self.assertEqual(res.badge, "Verified: 1/1 tests passed")

    def test_catches_lru_ttl_eviction_assertion_bug(self) -> None:
        # Exact regression mirroring ULTRON's earlier buggy unit test on capacity-2 LRU+TTL!
        code = (
            "import time, unittest\n"
            "from collections import OrderedDict\n"
            "class LRUCacheTTL:\n"
            "    def __init__(self, cap):\n"
            "        self.cap = max(0, cap)\n"
            "        self.d = OrderedDict()\n"
            "    def put(self, k, v, ttl=None):\n"
            "        if self.cap == 0: return\n"
            "        exp = time.time() + ttl if ttl is not None else None\n"
            "        self.d.pop(k, None); self.d[k] = (v, exp)\n"
            "        while len(self.d) > self.cap: self.d.popitem(last=False)\n"
            "    def get(self, k):\n"
            "        if k not in self.d: return None\n"
            "        v, exp = self.d.pop(k)\n"
            "        if exp is not None and exp <= time.time(): return None\n"
            "        self.d[k] = (v, exp); return v\n"
            "class TestLRU(unittest.TestCase):\n"
            "    def test_buggy_eviction(self):\n"
            "        c = LRUCacheTTL(2)\n"
            "        c.put('a', 1, ttl=0.04)\n"
            "        c.put('b', 2)\n"
            "        time.sleep(0.06)\n"
            "        self.assertIsNone(c.get('a'))\n"
            "        c.put('c', 3)\n"
            "        self.assertIsNone(c.get('b'))\n"  # BUG: 'b' is NOT evicted!
        )
        res = verify_python_code(code, timeout_sec=8)
        self.assertTrue(res.executed)
        self.assertFalse(res.ok)
        self.assertEqual(res.failed, 1)

    def test_blocks_dangerous_imports_and_calls(self) -> None:
        self.assertTrue(audit_sandbox_ast("import subprocess\nsubprocess.run(['dir'])"))
        self.assertTrue(audit_sandbox_ast("import socket\n"))
        self.assertTrue(audit_sandbox_ast("open('/etc/passwd').read()"))
        res = verify_python_code("import urllib.request\n")
        self.assertTrue(res.blocked)
        self.assertFalse(res.executed)

    def test_timeout_kills_infinite_loop(self) -> None:
        res = verify_python_code("while True:\n    pass\n", timeout_sec=1.0)
        self.assertTrue(res.timed_out)
        self.assertFalse(res.ok)

    def test_strips_api_keys_from_subprocess(self) -> None:
        # We cannot import os inside the sandbox, so inspect indirectly via policy + safe helper
        from ultron.core.code_verifier import _build_isolated_env

        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"GROQ_API_KEY": "dummy_secret_value", "OPENAI_API_KEY": "dummy_o"}):
                env = _build_isolated_env(Path(tmp))
                self.assertNotIn("GROQ_API_KEY", env)
                self.assertNotIn("OPENAI_API_KEY", env)
                self.assertEqual(env["USERPROFILE"], tmp)

    def test_execution_disabled_reports_unverified(self) -> None:
        res = verify_reply_python_blocks("```python\nassert 1 == 1\n```", allow_execution=False)
        self.assertFalse(res.executed)
        self.assertFalse(res.verified)
        self.assertIn("Unverified", res.badge)


class TestP0PacingCompactionAndEval(unittest.TestCase):
    def test_retry_after_numeric_and_http_date(self) -> None:
        class _R:
            def __init__(self, h):
                self.headers = h

        self.assertAlmostEqual(_retry_delay_seconds(_R({"Retry-After": "2"}), 0), 2.0, delta=0.1)
        future_hdr = formatdate(time.time() + 3.0, usegmt=True)
        d = _retry_delay_seconds(_R({"Retry-After": future_hdr}), 0)
        self.assertGreater(d, 0.5)
        self.assertLessEqual(d, 8.0)

    def test_rate_pacer_and_compaction_and_context_budgets(self) -> None:
        slept: list[float] = []
        pacer = ProviderRatePacer(rpm=2, tpm=500, max_wait_sec=1.5)
        self.assertEqual(pacer.reserve("groq", 100, sleep_fn=slept.append), 0.0)
        self.assertEqual(pacer.reserve("groq", 100, sleep_fn=slept.append), 0.0)
        w = pacer.reserve("groq", 100, sleep_fn=slept.append)
        self.assertGreater(w, 0.0)
        self.assertTrue(slept)

        big = "\n".join([f"boilerplate repeated line content here" for _ in range(80)] + ["def critical_fn(x): return x * 2", "ERROR: important line 42"])
        comp = compact_tool_result(big, max_chars=500)
        self.assertLessEqual(len(comp), 520)
        self.assertIn("def critical_fn", comp)
        self.assertIn("ERROR: important line 42", comp)

        budgeted = apply_context_budgets({"system": "sys rules", "history": "old " * 200 + "NEWEST_TURN", "rag": "r " * 500}, {"history": 120, "rag": 220})
        self.assertEqual(budgeted["system"], "sys rules")
        self.assertIn("NEWEST_TURN", budgeted["history"])
        self.assertLessEqual(len(budgeted["rag"]), 240)

    def test_401_no_failover_and_429_disclosed_failover(self) -> None:
        cfg = AIConfig(provider="groq", groq_api_key="dummy-g", openai_api_key="dummy-o", allow_provider_fallback=True, failover_chain=["openai"], rate_limit_rpm=0, rate_limit_tpm=0)
        router = LLMRouter(cfg)

        class _Resp:
            def __init__(self, status: int, body: dict, text: str = ""):
                self.status_code = status
                self.ok = 200 <= status < 300
                self.text = text or json.dumps(body)
                self.headers = {"Retry-After": "0"}
                self._body = body

            def json(self):
                return self._body

        with patch.object(router, "_post", return_value=_Resp(401, {}, "unauthorized")) as mp:
            r401 = router.generate("hi")
        self.assertFalse(r401.ok)
        self.assertEqual(mp.call_count, 1)

        with patch.object(
            router,
            "_post",
            side_effect=[
                _Resp(429, {}, "rate limit"),
                _Resp(429, {}, "rate limit"),
                _Resp(200, {"choices": [{"finish_reason": "stop", "message": {"content": "ok via backup"}}]}),
            ],
        ):
            r429 = router.generate("hi")
        self.assertTrue(r429.ok)
        self.assertEqual(r429.provider, "openai")
        self.assertTrue(r429.fallback_from.startswith("groq/"))

    def test_eval_live_capabilities_dry_run_zero_calls(self) -> None:
        from tests.eval_live_capabilities import run_benchmark

        with tempfile.TemporaryDirectory() as tmp:
            rep = run_benchmark(live=False, out_dir=Path(tmp))
            self.assertEqual(rep["mode"], "dry_run")
            self.assertEqual(rep["executed_cases"], 0)
            self.assertGreaterEqual(rep["total_cases"], 25)
            self.assertTrue((Path(tmp) / "live_capabilities_report.json").is_file())


class TestP1RagMemoryParallelAndProfiler(unittest.TestCase):
    def test_rag_fts5_rrf_and_background_embed_batch(self) -> None:
        class _FakeEmbedRouter:
            def embed_texts(self, texts):
                return "transformers", [[1.0 if "cache" in t.lower() else 0.0, 1.0 if "audio" in t.lower() else 0.0] for t in texts]

        with tempfile.TemporaryDirectory() as tmp:
            rag = RAGEngine(Path(tmp) / "rag.db", llm_router=_FakeEmbedRouter())
            rag.add_text_document("cache_doc.py", "def lru_cache_ttl(capacity): thread safe ordered dict expiration", collection="code", compute_embeddings=False)
            rag.add_text_document("audio_doc.py", "def play_audio_pcm(buf): microphone waveform playback", collection="code", compute_embeddings=False)
            self.assertEqual(rag.pending_embedding_count(), 2)
            emb_res = rag.embed_pending_batch(batch_size=10)
            self.assertTrue(emb_res["ok"])
            self.assertEqual(emb_res["embedded"], 2)
            self.assertEqual(rag.pending_embedding_count(), 0)
            hits = rag.query("lru_cache_ttl expiration", top_k=2, collection="code")
            self.assertTrue(hits)
            self.assertEqual(hits[0]["source_path"], "cache_doc.py")
            rag.close()

    def test_memory_control_plane_and_http_api(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            mem = MemoryStore(Path(tmp) / "ultron.db")
            m1 = mem.upsert_subconscious_memory("fact", "project", "Prefers concise engineering reports", confidence=0.35)
            m2 = mem.upsert_subconscious_memory("fact", "pinned_pref", "Always verify code with tests", confidence=0.35)
            mem.pin_memory(int(m2["id"]), True)
            bad_sec = mem.edit_memory(int(m1["id"]), fact="key=" + "gs" + "k_" + "1234567890abcdef123456")
            self.assertFalse(bad_sec["ok"])
            edited = mem.edit_memory(int(m1["id"]), fact="Prefers sharp concise engineering reports")
            self.assertTrue(edited["ok"])
            # Backdate both rows AFTER edit_memory so pruning targets only unpinned low-confidence stale memory
            with mem._connect() as conn:
                conn.execute("UPDATE subconscious_memories SET updated_at = '2025-01-01 00:00:00 UTC'")

            prune = mem.prune_stale_memories(max_age_days=30, max_confidence=0.45)
            self.assertEqual(prune["pruned_count"], 1)
            remaining = mem.list_memories_filtered()
            self.assertEqual(len(remaining), 1)
            self.assertEqual(int(remaining[0]["id"]), int(m2["id"]))

            srv = ProviderDiagnosticServer(lambda: {"ok": True}, lambda _n: [], port=0, memory_api=mem)
            self.assertTrue(srv.start())
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{srv.port}/api/memory/list?pinned=1", timeout=5) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                    self.assertTrue(data["ok"])
                    self.assertEqual(len(data["memories"]), 1)
            finally:
                srv.stop()
                mem.close()

    def test_parallel_read_only_tools_and_sequential_writes(self) -> None:
        cfg = AIConfig(provider="groq", groq_api_key="dummy", rate_limit_rpm=0, rate_limit_tpm=0)
        router = LLMRouter(cfg)
        active = 0
        peak = 0
        lk = threading.Lock()

        def _exec(name, args):
            nonlocal active, peak
            with lk:
                active += 1
                peak = max(peak, active)
            time.sleep(0.08)
            with lk:
                active -= 1
            return {"ok": True, "name": name}

        from ultron.core.llm_providers import LLMResult

        calls = [
            LLMResult(
                ok=True,
                provider="groq",
                model="test",
                tool_calls=[
                    {"id": "1", "function": {"name": "fs_read_file", "arguments": "{}"}},
                    {"id": "2", "function": {"name": "fs_list_dir", "arguments": "{}"}},
                ],
            ),
            LLMResult(ok=True, provider="groq", model="test", text="done"),
        ]
        with patch.object(router, "_call_single", side_effect=calls):
            out = router.generate_with_tools([{"role": "user", "content": "read"}], tools=[], tool_executor=_exec)
        self.assertTrue(out["ok"])
        self.assertGreaterEqual(peak, 2)

        # Write tools MUST run sequentially (peak == 1)
        peak = 0
        calls_w = [
            LLMResult(
                ok=True,
                provider="groq",
                model="test",
                tool_calls=[
                    {"id": "w1", "function": {"name": "fs_create_file", "arguments": "{}"}},
                    {"id": "w2", "function": {"name": "fs_write_file", "arguments": "{}"}},
                ],
            ),
            LLMResult(ok=True, provider="groq", model="test", text="done"),
        ]
        with patch.object(router, "_call_single", side_effect=calls_w):
            out_w = router.generate_with_tools([{"role": "user", "content": "write"}], tools=[], tool_executor=_exec)
        self.assertTrue(out_w["ok"])
        self.assertEqual(peak, 1)

    def test_latency_profiler_percentiles(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pt = PerformanceTracker(Path(tmp) / "perf.jsonl")
            for v in (10, 20, 30, 40, 100):
                pt.record_turn_timing(routing_ms=1.0, recall_ms=2.0, ttft_ms=float(v), total_ms=float(v + 5), provider="groq", model="m")
            p = pt.rolling_percentiles(n=10)
            self.assertEqual(p["window"], 5)
            self.assertEqual(p["stages"]["ttft_ms"]["p50"], 30.0)
            self.assertEqual(p["stages"]["ttft_ms"]["p95"], 100.0)
            pt.close()


class TestP2DiagnosticsBriefingAndUndo(unittest.TestCase):
    def test_diagnose_clipboard_redacts_secrets_and_parses_traceback(self) -> None:
        fake_tok = "gs" + "k_" + "9876543210abcdef123456"
        tb = f'Traceback (most recent call last):\n  File "app.py", line 42, in run\nKeyError: "token={fake_tok}"\n'
        res = diagnose_clipboard_or_screen(clipboard_text=tb)
        self.assertTrue(res["ok"])
        self.assertEqual(res["exception_type"], "KeyError")
        self.assertEqual(res["line"], 42)
        self.assertNotIn(fake_tok, res["redacted_preview"])
        # Screen image without explicit permission blocked
        deny = diagnose_clipboard_or_screen(image_path="missing.png", allow_screen_capture=False)
        self.assertTrue(deny["requires_permission"])

    def test_unified_briefing_and_git_health(self) -> None:
        repo_root = Path(__file__).resolve().parent.parent
        gh = read_git_workspace_health(repo_root)
        self.assertTrue(gh["ok"])
        brief = build_unified_briefing(calendar=CalendarAdapter(), workspace_roots=[repo_root], voice_mode=True)
        self.assertTrue(brief["ok"])
        self.assertIn("Git Workspace Health", brief["text"])
        self.assertTrue(brief["spoken_summary"])

    def test_multi_step_undo_drift_check_and_timeline(self) -> None:
        import hashlib

        with tempfile.TemporaryDirectory() as tmp:
            tp = Path(tmp)
            target = tp / "sample.txt"
            target.write_text("v2", encoding="utf-8")
            sha_v2 = hashlib.sha256(b"v2").hexdigest()
            mem = MemoryStore(tp / "u.db")
            mem.log_action(
                "file_write",
                "Updated sample.txt",
                undo_kind="agent_files",
                undo_payload=[{"path": str(target), "existed": True, "previous_content": "v1", "written_sha256": sha_v2}],
            )
            tl = mem.list_undoable_actions(limit=5)
            self.assertEqual(len(tl), 1)
            prev = AgentBuilder.undo_file_changes_checked(tl[0]["payload"], dry_run=True)
            self.assertTrue(prev["dry_run"])
            self.assertEqual(target.read_text(encoding="utf-8"), "v2")

            # External edit triggers drift refusal
            target.write_text("v3_user_edit", encoding="utf-8")
            refused = AgentBuilder.undo_file_changes_checked(tl[0]["payload"])
            self.assertFalse(refused["ok"])
            self.assertTrue(refused["has_drift"])
            self.assertEqual(target.read_text(encoding="utf-8"), "v3_user_edit")

            # Restore matching sha -> undo succeeds
            target.write_text("v2", encoding="utf-8")
            ok_undo = AgentBuilder.undo_file_changes_checked(tl[0]["payload"])
            self.assertTrue(ok_undo["ok"])
            self.assertEqual(target.read_text(encoding="utf-8"), "v1")
            mem.close()


if __name__ == "__main__":
    unittest.main()
