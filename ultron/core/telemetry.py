"""Stage-level latency telemetry and benchmarking tracker for ULTRON."""

from __future__ import annotations

import json
import queue
import threading
import time
from collections import deque
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ultron.config import is_unmanaged_temp_log, resolve_data_dir


@dataclass
class TurnTelemetry:
    """Measured per-stage timings (in milliseconds) for one conversational turn."""

    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    route_tier: str = "normal"  # fast | normal | deep
    action_name: str = ""
    provider: str = ""
    model_used: str = ""
    fallback_from: str = ""
    prompt_preview: str = ""
    intent_ms: float = 0.0
    memory_ms: float = 0.0
    api_request_start_ms: float = 0.0
    llm_ttft_ms: float = 0.0
    first_text_displayed_ms: float = 0.0
    llm_total_ms: float = 0.0
    speech_gen_start_ms: float = 0.0
    tts_init_ms: float = 0.0
    first_audio_received_ms: float = 0.0
    tts_first_audio_ms: float = 0.0
    first_audio_played_ms: float = 0.0
    tts_total_ms: float = 0.0
    audio_queue_delay_ms: float = 0.0
    self_check_ms: float = 0.0
    verify_ms: float = 0.0
    total_ms: float = 0.0
    quality_score: float = 1.0
    quality_flags: list[str] = field(default_factory=list)
    interrupted: bool = False
    tts_failed: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


_STOP = object()


class PerformanceTracker:
    """Non-blocking JSONL performance logger and in-memory metrics aggregator."""

    def __init__(self, log_path: Path | str | None = None, max_memory: int = 200, max_log_bytes: int = 2 * 1024 * 1024) -> None:
        self.log_path = Path(log_path) if log_path is not None else (resolve_data_dir() / "logs" / "performance.jsonl")
        self.max_log_bytes = max(16 * 1024, int(max_log_bytes))
        self._records: deque[dict[str, Any]] = deque(maxlen=max(10, int(max_memory)))
        self._lock = threading.Lock()
        self._write_queue: queue.Queue[Any] = queue.Queue()
        self._writer_started = False
        self._writer_thread: threading.Thread | None = None
        self._closed = is_unmanaged_temp_log(self.log_path)

    def _ensure_writer(self) -> None:
        if self._writer_started or self._closed:
            return
        with self._lock:
            if self._writer_started or self._closed:
                return
            self._writer_started = True
            self._writer_thread = threading.Thread(target=self._drain_writes, daemon=True)
            self._writer_thread.start()

    def _drain_writes(self) -> None:
        while True:
            line = self._write_queue.get()
            if line is _STOP:
                break
            if line is None:
                continue
            try:
                self.log_path.parent.mkdir(parents=True, exist_ok=True)
                if self.log_path.is_file() and self.log_path.stat().st_size >= self.max_log_bytes:
                    rot = self.log_path.with_suffix(self.log_path.suffix + ".1")
                    if rot.exists():
                        rot.unlink()
                    self.log_path.rename(rot)
                with self.log_path.open("a", encoding="utf-8") as fh:
                    fh.write(str(line) + "\n")
            except OSError:
                pass

    def close(self) -> None:
        """Flush pending telemetry lines and stop background writer cleanly."""
        with self._lock:
            self._closed = True
            started = self._writer_started
            th = self._writer_thread
        if started:
            try:
                self._write_queue.put_nowait(_STOP)
            except Exception:
                pass
            if th is not None and th.is_alive():
                th.join(timeout=1.5)

    def record(self, telemetry: TurnTelemetry) -> dict[str, Any]:
        """Record a turn telemetry snapshot in memory and queue background disk logging."""
        data = telemetry.to_dict()
        with self._lock:
            self._records.append(data)
            closed = self._closed
        if not closed:
            self._ensure_writer()
            try:
                self._write_queue.put_nowait(json.dumps(data, ensure_ascii=False))
            except Exception:
                pass
        return data

    def recent(self, limit: int = 20) -> list[dict[str, Any]]:
        safe_limit = max(1, min(200, int(limit)))
        with self._lock:
            return list(self._records)[-safe_limit:]

    def summary(self) -> dict[str, Any]:
        """Compute aggregate averages across recorded turns and route tiers."""
        with self._lock:
            items = list(self._records)
        if not items:
            return {"count": 0, "avg_total_ms": 0.0, "avg_llm_ttft_ms": 0.0, "avg_tts_first_audio_ms": 0.0, "by_tier": {}}

        def _avg(rows: list[dict[str, Any]], key: str) -> float:
            vals = [float(r.get(key) or 0.0) for r in rows if float(r.get(key) or 0.0) > 0.0]
            return round(sum(vals) / len(vals), 2) if vals else 0.0

        by_tier: dict[str, dict[str, Any]] = {}
        for tier in ("fast", "normal", "coding", "deep"):
            sub = [r for r in items if r.get("route_tier") == tier]
            if sub:
                by_tier[tier] = {
                    "count": len(sub),
                    "avg_total_ms": round(sum(float(r.get("total_ms") or 0.0) for r in sub) / len(sub), 2),
                    "avg_llm_ttft_ms": _avg(sub, "llm_ttft_ms"),
                    "avg_tts_first_audio_ms": _avg(sub, "tts_first_audio_ms"),
                }

        return {
            "count": len(items),
            "avg_total_ms": round(sum(float(r.get("total_ms") or 0.0) for r in items) / len(items), 2),
            "avg_llm_ttft_ms": _avg(items, "llm_ttft_ms"),
            "avg_tts_first_audio_ms": _avg(items, "tts_first_audio_ms"),
            "by_tier": by_tier,
        }

    def report(self) -> dict[str, Any]:
        """Generate a diagnostic performance report with automatic bottleneck detection."""
        s = self.summary()
        with self._lock:
            items = list(self._records)
        bottlenecks: list[str] = []
        if items:
            mem_vals = [float(r.get("memory_ms") or 0.0) for r in items if float(r.get("memory_ms") or 0.0) > 0]
            ttft_vals = [float(r.get("llm_ttft_ms") or 0.0) for r in items if float(r.get("llm_ttft_ms") or 0.0) > 0]
            tts_vals = [float(r.get("tts_first_audio_ms") or 0.0) for r in items if float(r.get("tts_first_audio_ms") or 0.0) > 0]
            if mem_vals and (sum(mem_vals) / len(mem_vals)) > 120.0:
                bottlenecks.append(f"Memory/RAG retrieval averaging {sum(mem_vals) / len(mem_vals):.1f}ms (>120ms target)")
            if ttft_vals and (sum(ttft_vals) / len(ttft_vals)) > 900.0:
                bottlenecks.append(f"LLM first-token latency averaging {sum(ttft_vals) / len(ttft_vals):.1f}ms (>900ms target)")
            if tts_vals and (sum(tts_vals) / len(tts_vals)) > 800.0:
                bottlenecks.append(f"TTS first-audio averaging {sum(tts_vals) / len(tts_vals):.1f}ms (>800ms target)")
            tts_fails = sum(1 for r in items if r.get("tts_failed"))
            if tts_fails:
                bottlenecks.append(f"{tts_fails} turn(s) experienced TTS fallback/failure")
        return {**s, "bottlenecks": bottlenecks}


    def record_turn_timing(
        self,
        *,
        routing_ms: float = 0.0,
        recall_ms: float = 0.0,
        tool_ms: float = 0.0,
        ttft_ms: float = 0.0,
        stream_ms: float = 0.0,
        self_check_ms: float = 0.0,
        verify_ms: float = 0.0,
        total_ms: float = 0.0,
        provider: str = "",
        model: str = "",
        route_tier: str = "normal",
        truncated: bool = False,
        failover_used: bool = False,
    ) -> dict[str, Any]:
        """Record a secret-free, prompt-free per-stage latency snapshot for rolling p50/p95 profiling."""
        entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "route_tier": str(route_tier or "normal"),
            "provider": str(provider or ""),
            "model": str(model or ""),
            "routing_ms": round(max(0.0, float(routing_ms or 0.0)), 2),
            "recall_ms": round(max(0.0, float(recall_ms or 0.0)), 2),
            "tool_ms": round(max(0.0, float(tool_ms or 0.0)), 2),
            "ttft_ms": round(max(0.0, float(ttft_ms or 0.0)), 2),
            "stream_ms": round(max(0.0, float(stream_ms or 0.0)), 2),
            "self_check_ms": round(max(0.0, float(self_check_ms or 0.0)), 2),
            "verify_ms": round(max(0.0, float(verify_ms or 0.0)), 2),
            "total_ms": round(max(0.0, float(total_ms or 0.0)), 2),
            "truncated": bool(truncated),
            "failover_used": bool(failover_used),
        }
        with self._lock:
            self._records.append(entry)
            closed = self._closed
        if not closed:
            self._ensure_writer()
            try:
                self._write_queue.put_nowait(json.dumps(entry, ensure_ascii=False))
            except Exception:
                pass
        return entry

    def rolling_percentiles(self, n: int = 50) -> dict[str, Any]:
        """Compute p50 and p95 per pipeline stage over the latest N recorded turns."""
        safe_n = max(1, min(200, int(n or 50)))
        with self._lock:
            items = list(self._records)[-safe_n:]
        aliases = {
            "routing_ms": ("routing_ms", "intent_ms"),
            "recall_ms": ("recall_ms", "memory_ms"),
            "tool_ms": ("tool_ms",),
            "ttft_ms": ("ttft_ms", "llm_ttft_ms"),
            "stream_ms": ("stream_ms", "llm_total_ms"),
            "self_check_ms": ("self_check_ms",),
            "verify_ms": ("verify_ms",),
            "total_ms": ("total_ms",),
        }
        out: dict[str, dict[str, float]] = {}
        for st, keys in aliases.items():
            vals: list[float] = []
            for r in items:
                val = None
                for k in keys:
                    if k in r:
                        val = float(r.get(k) or 0.0)
                        break
                if val is not None:
                    vals.append(val)
            if not vals:
                continue
            vals.sort()
            p50_idx = min(len(vals) - 1, int(round(0.50 * (len(vals) - 1))))
            p95_idx = min(len(vals) - 1, int(round(0.95 * (len(vals) - 1))))
            out[st] = {"p50": round(vals[p50_idx], 2), "p95": round(vals[p95_idx], 2), "count": float(len(vals))}
        return {"window": len(items), "stages": out}


class StageTimer:
    """Lightweight context/helper for measuring elapsed stage milliseconds."""

    def __init__(self) -> None:
        self._start = time.perf_counter()

    def ms(self) -> float:
        return round((time.perf_counter() - self._start) * 1000.0, 2)
