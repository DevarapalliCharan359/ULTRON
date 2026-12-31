"""AI Provider Verification System: status tracking, secret-safe request logging, and diagnostic HTTP endpoint."""

from __future__ import annotations

import json
import re
import threading
import urllib.parse
from collections import deque
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable

from ultron.config import is_unmanaged_temp_log, resolve_data_dir

STATUS_CONNECTED = "CONNECTED"
STATUS_CONNECTING = "CONNECTING"
STATUS_DISCONNECTED = "DISCONNECTED"
STATUS_ERROR = "ERROR"

_SECRET_PATTERNS = (
    re.compile(r"\bgsk_[A-Za-z0-9_\-]{8,}\b"),
    re.compile(r"\bsk-[A-Za-z0-9_\-]{12,}\b"),
    re.compile(r"\bAIza[A-Za-z0-9_\-]{16,}\b"),
    re.compile(r"\b(?:xoxb|xoxp|xapp|ghp|gho|ghs)_[A-Za-z0-9_\-]{10,}\b"),
    re.compile(r"(?i)(authorization\s*[:=]\s*bearer\s+)[^\s,;\"']+"),
    re.compile(r"(?i)\b(bearer\s+)[A-Za-z0-9._\-]{12,}"),
    re.compile(r"(?i)((?:api[_-]?key|x-api-key|x-goog-api-key|token|secret|password)\s*[:=]\s*['\"]?)[^\s,'\";&]+"),
)


def sanitize_log_text(text: Any, max_len: int = 360) -> str:
    """Redact API keys, bearer tokens, and credentials from any log or diagnostic string."""
    raw = str(text or "").strip()
    if not raw:
        return ""
    out = raw
    for pat in _SECRET_PATTERNS:
        if pat.groups >= 1:
            out = pat.sub(r"\1[REDACTED]", out)
        else:
            out = pat.sub("[REDACTED]", out)
    return out[:max_len]


def classify_provider_error(status_code: int = 0, message: str = "") -> dict[str, str]:
    """Classify provider failures into authentication, quota, rate_limit, model_unavailable, network, or server."""
    code = int(status_code or 0)
    low = (message or "").lower()
    if code in {401, 403} or any(k in low for k in ("unauthorized", "invalid api key", "invalid_api_key", "authentication", "permission denied", "forbidden")):
        return {
            "error_kind": "auth",
            "label": "Authentication Error",
            "summary": "API key was rejected or lacks permission. Verify your key in Preferences → AI Models or .env.",
        }
    if code == 402 or any(k in low for k in ("insufficient_quota", "quota exceeded", "billing", "credit balance", "out of credits", "exceeded your current quota")):
        return {
            "error_kind": "quota",
            "label": "Quota Exceeded",
            "summary": "Account quota or billing limit was reached on the active AI provider.",
        }
    if code == 429 or any(k in low for k in ("rate limit", "rate_limit", "too many requests", "tokens per minute", "requests per minute")):
        return {
            "error_kind": "rate_limit",
            "label": "Rate Limit Exceeded",
            "summary": "Provider rate limit reached (HTTP 429). Wait briefly before retrying.",
        }
    if code == 404 or any(k in low for k in ("model_not_found", "is unavailable", "does not exist", "not found")):
        return {
            "error_kind": "model_unavailable",
            "label": "Model Unavailable",
            "summary": "Configured model ID is unavailable on the active provider.",
        }
    if any(k in low for k in ("timed out", "timeout", "connection", "dns", "network", "unreachable", "name or service not known", "ssl")):
        return {
            "error_kind": "network",
            "label": "Network Error",
            "summary": "Could not reach the active AI provider endpoint.",
        }
    if 500 <= code <= 599:
        return {
            "error_kind": "server",
            "label": "Provider Server Error",
            "summary": f"Active AI provider returned server error HTTP {code}.",
        }
    return {
        "error_kind": "provider_error",
        "label": "Provider Error",
        "summary": sanitize_log_text(message, 220) or "Unknown AI provider error.",
    }


class AIRequestLogger:
    """Thread-safe ring buffer + JSONL request audit logger with strict credential redaction."""

    def __init__(self, log_path: Path | str | None = None, max_memory: int = 200) -> None:
        self.log_path = Path(log_path) if log_path is not None else (resolve_data_dir() / "logs" / "ai_requests.jsonl")
        self._records: deque[dict[str, Any]] = deque(maxlen=max(10, int(max_memory)))
        self._lock = threading.Lock()
        self._disable_disk = self._is_temp_path(self.log_path)
        self._total = 0
        self._succeeded = 0
        self._failed = 0

    @staticmethod
    def _is_temp_path(path: Path) -> bool:
        return is_unmanaged_temp_log(path)

    def set_log_path(self, log_path: Path | str) -> None:
        target = Path(log_path)
        with self._lock:
            self.log_path = target
            self._disable_disk = self._is_temp_path(target)

    def log_request(
        self,
        *,
        provider: str,
        model: str,
        requested_provider: str = "",
        requested_model: str = "",
        stream: bool = False,
        first_token_ms: float = 0.0,
        total_ms: float = 0.0,
        ok: bool = False,
        status_code: int = 0,
        error_kind: str = "",
        error: str = "",
        finish_reason: str = "",
        saw_done: bool = True,
        truncated: bool = False,
        cancelled: bool = False,
        reasoning_tokens: int = 0,
        timestamp: str = "",
        failover_used: bool = False,
        failover_from: str = "",
        failover_reason: str = "",
        failover_chain: list[str] | None = None,
    ) -> dict[str, Any]:
        entry = {
            "timestamp": timestamp or datetime.now(timezone.utc).isoformat(),
            "provider": str(provider or "none"),
            "model": str(model or ""),
            "requested_provider": str(requested_provider or provider or "none"),
            "requested_model": str(requested_model or model or ""),
            "stream": bool(stream),
            "first_token_ms": round(max(0.0, float(first_token_ms or 0.0)), 2),
            "total_ms": round(max(0.0, float(total_ms or 0.0)), 2),
            "ok": bool(ok),
            "status_code": int(status_code or 0),
            "error_kind": str(error_kind or ""),
            "error": "" if ok else sanitize_log_text(error),
            "finish_reason": str(finish_reason or ""),
            "saw_done": bool(saw_done),
            "truncated": bool(truncated),
            "cancelled": bool(cancelled),
            "reasoning_tokens": int(reasoning_tokens or 0),
            "failover_used": bool(failover_used),
            "failover_from": str(failover_from or ""),
            "failover_reason": sanitize_log_text(failover_reason, 180) if failover_reason else "",
            "failover_chain": [str(x) for x in (failover_chain or [])],
        }
        line = json.dumps(entry, ensure_ascii=False)
        with self._lock:
            self._records.append(entry)
            self._total += 1
            if ok:
                self._succeeded += 1
            else:
                self._failed += 1
            write_disk = not self._disable_disk
            path = self.log_path
        if write_disk:
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open("a", encoding="utf-8") as fh:
                    fh.write(line + "\n")
            except OSError:
                pass
        return entry

    def recent(self, limit: int = 25) -> list[dict[str, Any]]:
        safe_limit = max(1, min(200, int(limit or 25)))
        with self._lock:
            return list(self._records)[-safe_limit:]

    def summary(self) -> dict[str, Any]:
        with self._lock:
            return {
                "total_requests": self._total,
                "successful_requests": self._succeeded,
                "failed_requests": self._failed,
                "log_path": str(self.log_path) if not self._disable_disk else "memory",
            }


class ProviderDiagnosticServer:
    """Localhost-only HTTP diagnostic endpoint exposing active provider/model/logs without credentials."""

    def __init__(
        self,
        get_diagnostics: Callable[[], dict[str, Any]],
        get_logs: Callable[[int], list[dict[str, Any]]],
        port: int = 51790,
        host: str = "127.0.0.1",
        learning_api: Any = None,
        filesystem_api: Any = None,
        core_api: Any = None,
        memory_api: Any = None,
    ) -> None:
        self._get_diagnostics = get_diagnostics
        self._get_logs = get_logs
        self._learning_api = learning_api
        self._filesystem_api = filesystem_api
        self._core_api = core_api
        self._memory_api = memory_api
        self.host = "127.0.0.1" if host not in {"127.0.0.1", "localhost"} else host
        self.requested_port = int(port)
        self.server: ThreadingHTTPServer | None = None
        self.thread: threading.Thread | None = None
        self.port: int = 0

    def start(self) -> bool:
        if self.server is not None:
            return True
        get_diag = self._get_diagnostics
        get_logs = self._get_logs
        learning_api = self._learning_api
        filesystem_api = self._filesystem_api
        core_api = self._core_api
        memory_api = self._memory_api

        class _Handler(BaseHTTPRequestHandler):
            def _send_json(self, code: int, payload: dict[str, Any]) -> None:
                body = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

            def _read_json_body(self) -> dict[str, Any]:
                try:
                    length = max(0, min(1024 * 1024, int(self.headers.get("Content-Length") or "0")))
                except ValueError:
                    return {}
                if length <= 0:
                    return {}
                raw = self.rfile.read(length).decode("utf-8", errors="replace")
                obj = json.loads(raw) if raw.strip() else {}
                return obj if isinstance(obj, dict) else {}

            def do_POST(self) -> None:  # noqa: N802
                parsed = urllib.parse.urlparse(self.path)
                route = parsed.path.rstrip("/") or "/"
                if memory_api is not None and route.startswith("/api/memory/"):
                    try:
                        body = self._read_json_body()
                        if route == "/api/memory/edit":
                            res = memory_api.edit_memory(
                                int(body.get("id") or 0),
                                fact=body.get("fact"),
                                topic=body.get("topic"),
                                confidence=body.get("confidence"),
                            )
                            self._send_json(200 if res.get("ok") else 400, res)
                            return
                        if route == "/api/memory/pin":
                            res = memory_api.pin_memory(int(body.get("id") or 0), bool(body.get("pinned", True)))
                            self._send_json(200 if res.get("ok") else 400, res)
                            return
                        if route == "/api/memory/forget":
                            ok = memory_api.forget_subconscious(int(body.get("id") or 0))
                            self._send_json(200 if ok else 404, {"ok": ok})
                            return
                        if route == "/api/memory/prune":
                            res = memory_api.prune_stale_memories(
                                max_age_days=int(body.get("max_age_days") or 60),
                                max_confidence=float(body.get("max_confidence") or 0.45),
                                dry_run=bool(body.get("dry_run", False)),
                            )
                            self._send_json(200, res)
                            return
                        if route == "/api/memory/contradictions/resolve" and core_api is not None:
                            ok = core_api.kg.resolve_contradiction(int(body.get("id") or 0), str(body.get("resolution") or "resolved"))
                            self._send_json(200 if ok else 404, {"ok": ok})
                            return
                    except Exception as exc:
                        self._send_json(500, {"ok": False, "error": sanitize_log_text(exc)})
                        return
                self._send_json(404, {"ok": False, "error": "Not found"})

            def do_GET(self) -> None:  # noqa: N802
                parsed = urllib.parse.urlparse(self.path)
                route = parsed.path.rstrip("/") or "/"
                if route in {"/health", "/api/provider", "/api/provider/status"}:
                    try:
                        data = dict(get_diag() or {})
                        data["credentials_exposed"] = False
                        self._send_json(200, data)
                    except Exception as exc:
                        self._send_json(500, {"ok": False, "error": sanitize_log_text(exc)})
                    return
                if route == "/api/provider/logs":
                    qs = urllib.parse.parse_qs(parsed.query)
                    try:
                        lim = max(1, min(200, int((qs.get("limit") or ["25"])[0])))
                    except ValueError:
                        lim = 25
                    self._send_json(200, {"ok": True, "credentials_exposed": False, "requests": get_logs(lim)})
                    return
                if learning_api is not None and route.startswith("/api/learning/"):
                    qs = urllib.parse.parse_qs(parsed.query)
                    try:
                        if route == "/api/learning/status":
                            self._send_json(200, learning_api.dashboard_status())
                            return
                        if route == "/api/learning/collections":
                            self._send_json(200, learning_api.dashboard_collections())
                            return
                        if route == "/api/learning/history":
                            lim = max(1, min(200, int((qs.get("limit") or ["50"])[0])))
                            self._send_json(200, learning_api.dashboard_history(limit=lim))
                            return
                        if route == "/api/learning/documents":
                            coll = (qs.get("collection") or [""])[0]
                            self._send_json(200, learning_api.dashboard_documents(collection=coll))
                            return
                        if route == "/api/learning/search":
                            q = (qs.get("q") or [""])[0]
                            self._send_json(200, learning_api.dashboard_search(q))
                            return
                        if route == "/api/learning/errors":
                            self._send_json(200, learning_api.dashboard_errors())
                            return
                    except Exception as exc:
                        self._send_json(500, {"ok": False, "error": sanitize_log_text(exc)})
                        return
                if filesystem_api is not None and route.startswith("/api/filesystem/"):
                    qs = urllib.parse.parse_qs(parsed.query)
                    try:
                        if route == "/api/filesystem/status":
                            self._send_json(200, filesystem_api.status())
                            return
                        if route == "/api/filesystem/logs":
                            lim = max(1, min(200, int((qs.get("limit") or ["30"])[0])))
                            self._send_json(200, {"ok": True, "logs": filesystem_api.recent_logs(limit=lim)})
                            return
                    except Exception as exc:
                        self._send_json(500, {"ok": False, "error": sanitize_log_text(exc)})
                        return
                if core_api is not None and route.startswith("/api/core/"):
                    qs = urllib.parse.parse_qs(parsed.query)
                    try:
                        if route == "/api/core/status":
                            self._send_json(200, core_api.status_summary())
                            return
                        if route == "/api/core/diagnostics":
                            self._send_json(200, core_api.diagnostics.run_report())
                            return
                        if route == "/api/core/kg":
                            scope = (qs.get("scope") or [""])[0]
                            self._send_json(200, {
                                "ok": True,
                                "stats": core_api.kg.stats(),
                                "entities": core_api.kg.list_entities(scope=scope, limit=100),
                                "relations": core_api.kg.list_relations(scope=scope, limit=150),
                                "contradictions": core_api.kg.detect_contradictions(status="open"),
                            })
                            return
                        if route == "/api/core/tasks":
                            state = (qs.get("state") or [""])[0]
                            self._send_json(200, {"ok": True, "tasks": core_api.task_manager.list_tasks(state=state, limit=50)})
                            return
                        if route == "/api/core/research":
                            self._send_json(200, {"ok": True, "projects": core_api.research_tracker.list_research(limit=30)})
                            return
                        if route == "/api/core/sites":
                            self._send_json(200, {"ok": True, "sites": core_api.website_monitor.list_sites()})
                            return
                        if route == "/api/core/workflows":
                            self._send_json(200, {"ok": True, "workflows": core_api.workflows.list_workflows()})
                            return
                        if route == "/api/core/twin":
                            self._send_json(200, {"ok": True, "nodes": core_api.env_twin.list_nodes(), "activity": core_api.env_twin.inspect_activity(limit=30)})
                            return
                        if route == "/api/core/devices":
                            self._send_json(200, {"ok": True, "devices": core_api.cross_device.list_devices(), "credentials_exposed": False})
                            return
                    except Exception as exc:
                        self._send_json(500, {"ok": False, "error": sanitize_log_text(exc)})
                        return
                if memory_api is not None and route.startswith("/api/memory/"):
                    qs = urllib.parse.parse_qs(parsed.query)
                    try:
                        if route == "/api/memory/list":
                            lim = max(1, min(200, int((qs.get("limit") or ["50"])[0])))
                            pinned_only = (qs.get("pinned") or [""])[0].lower() in {"1", "true", "yes"}
                            self._send_json(200, {"ok": True, "memories": memory_api.list_memories_filtered(pinned_only=pinned_only, limit=lim)})
                            return
                        if route == "/api/memory/search":
                            q = (qs.get("q") or [""])[0]
                            lim = max(1, min(100, int((qs.get("limit") or ["20"])[0])))
                            self._send_json(200, {"ok": True, "memories": memory_api.recall_subconscious(q, limit=lim)})
                            return
                        if route == "/api/memory/contradictions" and core_api is not None:
                            status_q = (qs.get("status") or ["open"])[0]
                            self._send_json(200, {"ok": True, "contradictions": core_api.kg.detect_contradictions(status=status_q)})
                            return
                    except Exception as exc:
                        self._send_json(500, {"ok": False, "error": sanitize_log_text(exc)})
                        return
                self._send_json(404, {"ok": False, "error": "Not found"})

            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

        try:
            self.server = ThreadingHTTPServer((self.host, self.requested_port), _Handler)
            self.server.daemon_threads = True
            self.port = int(self.server.server_address[1])
            self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
            self.thread.start()
            return True
        except OSError:
            self.server = None
            self.port = 0
            return False

    @property
    def url(self) -> str:
        return f"http://{self.host}:{self.port}/api/provider" if self.port else ""

    def stop(self) -> None:
        srv = self.server
        self.server = None
        if srv is not None:
            try:
                srv.shutdown()
            except Exception:
                pass
            try:
                srv.server_close()
            except Exception:
                pass
        if self.thread is not None and self.thread.is_alive():
            self.thread.join(timeout=1.0)
        self.thread = None
        self.port = 0
