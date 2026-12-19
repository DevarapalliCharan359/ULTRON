"""Stage-level latency telemetry and benchmarking tracker for ULTRON."""

from __future__ import annotations

import json
import queue
import tempfile
import threading
import time
from collections import deque
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ultron.config import CONFIG_DIR


@dataclass
class TurnTelemetry:
    """Measured per-stage timings (in milliseconds) for one conversational turn."""

    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    route_tier: str = "normal"  # fast | normal | deep
    action_name: str = ""
    provider: str = ""
    prompt_preview: str = ""
    intent_ms: float = 0.0
    memory_ms: float = 0.0
    llm_ttft_ms: float = 0.0
    llm_total_ms: float = 0.0
    tts_init_ms: float = 0.0
    tts_first_audio_ms: float = 0.0
    tts_total_ms: float = 0.0
    audio_queue_delay_ms: float = 0.0
    total_ms: float = 0.0
    interrupted: bool = False
    tts_failed: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


_STOP = object()


class PerformanceTracker:
    """Non-blocking JSONL performance logger and in-memory metrics aggregator."""

    def __init__(self, log_path: Path | str | None = None, max_memory: int = 200) -> None:
        self.log_path = Path(log_path) if log_path is not None else (CONFIG_DIR / "performance.jsonl")
        self._records: deque[dict[str, Any]] = deque(maxlen=max(10, int(max_memory)))
        self._lock = threading.Lock()
        self._write_queue: queue.Queue[Any] = queue.Queue()
        self._writer_started = False
        self._writer_thread: threading.Thread | None = None
        temp_root = str(Path(tempfile.gettempdir()).resolve()).lower()
        self._closed = str(self.log_path.resolve()).lower().startswith(temp_root)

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
        for tier in ("fast", "normal", "deep"):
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


class StageTimer:
    """Lightweight context/helper for measuring elapsed stage milliseconds."""

    def __init__(self) -> None:
        self._start = time.perf_counter()

    def ms(self) -> float:
        return round((time.perf_counter() - self._start) * 1000.0, 2)
