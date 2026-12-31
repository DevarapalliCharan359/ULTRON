"""Secure Cross-Device Access Architecture Foundation for ULTRON.

Prepares Windows desktop, Android, tablet, and web clients for future sync/remote access
without exposing the local machine publicly:
- Device registration with SHA-256 hashed bearer tokens (raw token returned ONCE on registration).
- HMAC-SHA256 signed expiring session tokens.
- Per-device scoped permissions (`chat`, `read_memory`, `research`, `system_read`, `automation`).
- Instant device revocation.
- Strict localhost / VPN-only binding enforcement (refuses public 0.0.0.0 binds without explicit TLS/VPN).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress
import json
import secrets
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

ALLOWED_SCOPES = frozenset({"chat", "read_memory", "research", "system_read", "automation", "sync"})
ALLOWED_PLATFORMS = frozenset({"windows", "android", "tablet", "web"})


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def _sha256_hex(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def is_safe_bind_host(host: str, *, allow_vpn_private: bool = False) -> tuple[bool, str]:
    """Ensure local API services never expose the machine publicly."""
    h = (host or "").strip().lower()
    if h in {"127.0.0.1", "localhost", "::1"}:
        return True, "localhost-only"
    if allow_vpn_private:
        try:
            ip = ipaddress.ip_address(h)
            if ip.is_private and not ip.is_unspecified:
                return True, "private-vpn-only"
        except ValueError:
            pass
    return False, f"Refused unsafe bind host '{host}'. Use localhost (127.0.0.1) or an authenticated VPN interface."


class CrossDeviceAuthManager:
    """SQLite-backed device registration, scoped permissions, token verification, and signed sessions."""

    def __init__(self, db_path: str | Path, *, signing_secret: str = "") -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._signing_secret = (signing_secret or secrets.token_urlsafe(32)).encode("utf-8")
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=15.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS trusted_devices (
                    device_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    platform TEXT NOT NULL,
                    token_hash TEXT UNIQUE NOT NULL,
                    scopes_json TEXT DEFAULT '["chat"]',
                    revoked INTEGER DEFAULT 0,
                    last_seen_at TEXT DEFAULT '',
                    created_at TEXT NOT NULL
                );
                """
            )

    def register_device(
        self,
        name: str,
        platform: str,
        *,
        scopes: list[str] | None = None,
    ) -> dict[str, Any]:
        """Register a device and return its raw bearer token ONCE (only SHA-256 hash is persisted)."""
        plat = (platform or "").strip().lower()
        if plat not in ALLOWED_PLATFORMS:
            return {"ok": False, "error": f"Unsupported platform '{platform}'. Allowed: {sorted(ALLOWED_PLATFORMS)}"}
        chosen_scopes = sorted({s for s in (scopes or ["chat", "read_memory"]) if s in ALLOWED_SCOPES})
        if not chosen_scopes:
            chosen_scopes = ["chat"]
        device_id = f"dev_{secrets.token_hex(8)}"
        raw_token = f"ult_{secrets.token_urlsafe(32)}"
        token_hash = _sha256_hex(raw_token)
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO trusted_devices(device_id, name, platform, token_hash, scopes_json, revoked, last_seen_at, created_at)
                VALUES (?, ?, ?, ?, ?, 0, ?, ?)
                """,
                (device_id, (name or plat).strip()[:80], plat, token_hash, json.dumps(chosen_scopes), now, now),
            )
        return {
            "ok": True,
            "device_id": device_id,
            "name": (name or plat).strip()[:80],
            "platform": plat,
            "scopes": chosen_scopes,
            "bearer_token": raw_token,
            "note": "Store this token securely on the client; only its SHA-256 hash is stored in ULTRON.",
        }

    def verify_device_token(self, raw_token: str, *, required_scope: str = "") -> dict[str, Any]:
        """Verify a device bearer token and optional permission scope using constant-time comparison."""
        if not raw_token:
            return {"ok": False, "error": "Missing bearer token."}
        digest = _sha256_hex(raw_token)
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM trusted_devices WHERE token_hash=?", (digest,)).fetchone()
            if not row or not hmac.compare_digest(str(row["token_hash"]), digest):
                return {"ok": False, "error": "Invalid device token."}
            if int(row["revoked"]):
                return {"ok": False, "error": "Device token has been revoked."}
            scopes = json.loads(row["scopes_json"] or "[]")
            if required_scope and required_scope not in scopes:
                return {"ok": False, "error": f"Device lacks required scope '{required_scope}'."}
            conn.execute("UPDATE trusted_devices SET last_seen_at=? WHERE device_id=?", (_utc_now(), row["device_id"]))
        return {
            "ok": True,
            "device_id": str(row["device_id"]),
            "name": str(row["name"]),
            "platform": str(row["platform"]),
            "scopes": scopes,
        }

    def issue_session_token(self, device_id: str, scopes: list[str], *, ttl_sec: int = 3600) -> str:
        """Issue an HMAC-SHA256 signed expiring session token."""
        payload = {
            "did": device_id,
            "scopes": sorted({s for s in scopes if s in ALLOWED_SCOPES}),
            "exp": int(time.time()) + max(60, min(86400, int(ttl_sec))),
        }
        b64 = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode("utf-8")).decode("ascii").rstrip("=")
        sig = hmac.new(self._signing_secret, b64.encode("ascii"), hashlib.sha256).hexdigest()
        return f"{b64}.{sig}"

    def verify_session_token(self, token: str, *, required_scope: str = "") -> dict[str, Any]:
        if not token or "." not in token:
            return {"ok": False, "error": "Malformed session token."}
        b64, sig = token.rsplit(".", 1)
        expected = hmac.new(self._signing_secret, b64.encode("ascii"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected):
            return {"ok": False, "error": "Invalid session signature."}
        pad = "=" * ((4 - len(b64) % 4) % 4)
        try:
            payload = json.loads(base64.urlsafe_b64decode(b64 + pad).decode("utf-8"))
        except Exception:
            return {"ok": False, "error": "Corrupt session payload."}
        if int(payload.get("exp") or 0) < int(time.time()):
            return {"ok": False, "error": "Session expired."}
        with self._connect() as conn:
            row = conn.execute("SELECT revoked FROM trusted_devices WHERE device_id=?", (payload.get("did"),)).fetchone()
            if not row or int(row["revoked"]):
                return {"ok": False, "error": "Device revoked or unknown."}
        scopes = payload.get("scopes") or []
        if required_scope and required_scope not in scopes:
            return {"ok": False, "error": f"Session lacks required scope '{required_scope}'."}
        return {"ok": True, "device_id": payload["did"], "scopes": scopes, "exp": payload["exp"]}

    def revoke_device(self, device_id: str) -> dict[str, Any]:
        with self._connect() as conn:
            cur = conn.execute("UPDATE trusted_devices SET revoked=1 WHERE device_id=?", (device_id,))
        return {"ok": cur.rowcount > 0, "device_id": device_id, "revoked": True}

    def list_devices(self) -> list[dict[str, Any]]:
        """List registered devices without ever exposing token hashes or credentials."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT device_id, name, platform, scopes_json, revoked, last_seen_at, created_at FROM trusted_devices ORDER BY created_at DESC"
            ).fetchall()
        return [
            {
                "device_id": str(r["device_id"]),
                "name": str(r["name"]),
                "platform": str(r["platform"]),
                "scopes": json.loads(r["scopes_json"] or "[]"),
                "revoked": bool(r["revoked"]),
                "last_seen_at": str(r["last_seen_at"]),
                "created_at": str(r["created_at"]),
            }
            for r in rows
        ]


class CrossDeviceBridgeServer:
    """Scoped, authenticated localhost/VPN-only HTTP bridge for phone/companion clients.

    Refuses public binds (0.0.0.0), enforces constant-time bearer/session token checks per route scope,
    never exposes token hashes or secrets, and never auto-approves consequential protocols like lockdown.
    """

    def __init__(
        self,
        auth: CrossDeviceAuthManager,
        *,
        host: str = "127.0.0.1",
        port: int = 51792,
        allow_vpn_private: bool = False,
        chat_handler: Any = None,
        status_handler: Any = None,
        memory_search_handler: Any = None,
        protocol_handler: Any = None,
    ) -> None:
        ok_host, reason = is_safe_bind_host(host, allow_vpn_private=allow_vpn_private)
        if not ok_host:
            raise ValueError(reason)
        self.auth = auth
        self.host = host
        self.port = int(port)
        self.bind_mode = reason
        self.chat_handler = chat_handler
        self.status_handler = status_handler
        self.memory_search_handler = memory_search_handler
        self.protocol_handler = protocol_handler
        self._server: Any = None
        self._thread: Any = None

    @property
    def url(self) -> str:
        return f"http://{self.host}:{self.port}"

    def _authenticate(self, auth_header: str, *, required_scope: str) -> dict[str, Any]:
        hdr = (auth_header or "").strip()
        if not hdr.lower().startswith("bearer "):
            return {"ok": False, "error": "Missing Bearer token."}
        tok = hdr[7:].strip()
        if "." in tok:
            return self.auth.verify_session_token(tok, required_scope=required_scope)
        return self.auth.verify_device_token(tok, required_scope=required_scope)

    def start(self) -> str:
        import threading
        import urllib.parse
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        bridge = self

        class _Handler(BaseHTTPRequestHandler):
            def log_message(self, _fmt: str, *_args: Any) -> None:
                return

            def _send_json(self, code: int, payload: dict[str, Any]) -> None:
                body = json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _read_json(self) -> dict[str, Any]:
                try:
                    length = int(self.headers.get("Content-Length") or 0)
                except ValueError:
                    return {}
                if length <= 0 or length > 65536:
                    return {}
                try:
                    data = json.loads(self.rfile.read(length).decode("utf-8"))
                    return data if isinstance(data, dict) else {}
                except Exception:
                    return {}

            def do_GET(self) -> None:
                parsed = urllib.parse.urlparse(self.path)
                path = parsed.path
                if path == "/api/bridge/health":
                    self._send_json(200, {"ok": True, "service": "ultron-bridge", "bind_mode": bridge.bind_mode})
                    return
                if path == "/api/bridge/status":
                    auth_res = bridge._authenticate(self.headers.get("Authorization", ""), required_scope="system_read")
                    if not auth_res.get("ok"):
                        self._send_json(401 if "scope" not in str(auth_res.get("error", "")).lower() else 403, auth_res)
                        return
                    data = bridge.status_handler() if bridge.status_handler else {"ok": True, "devices": len(bridge.auth.list_devices())}
                    self._send_json(200, {**dict(data), "credentials_exposed": False})
                    return
                if path == "/api/bridge/memory/search":
                    auth_res = bridge._authenticate(self.headers.get("Authorization", ""), required_scope="read_memory")
                    if not auth_res.get("ok"):
                        self._send_json(401 if "scope" not in str(auth_res.get("error", "")).lower() else 403, auth_res)
                        return
                    q = (urllib.parse.parse_qs(parsed.query).get("q") or [""])[0].strip()
                    items = bridge.memory_search_handler(q) if bridge.memory_search_handler else []
                    self._send_json(200, {"ok": True, "query": q, "items": list(items)[:25], "credentials_exposed": False})
                    return
                self._send_json(404, {"ok": False, "error": "Not found."})

            def do_POST(self) -> None:
                parsed = urllib.parse.urlparse(self.path)
                path = parsed.path
                if path == "/api/bridge/chat":
                    auth_res = bridge._authenticate(self.headers.get("Authorization", ""), required_scope="chat")
                    if not auth_res.get("ok"):
                        self._send_json(401 if "scope" not in str(auth_res.get("error", "")).lower() else 403, auth_res)
                        return
                    body = self._read_json()
                    msg = str(body.get("message") or "").strip()
                    if not msg:
                        self._send_json(400, {"ok": False, "error": "Missing message."})
                        return
                    if not bridge.chat_handler:
                        self._send_json(503, {"ok": False, "error": "Chat handler not attached."})
                        return
                    res = bridge.chat_handler(msg, auth_res["device_id"])
                    self._send_json(200, {**dict(res), "credentials_exposed": False})
                    return
                if path == "/api/bridge/protocol":
                    auth_res = bridge._authenticate(self.headers.get("Authorization", ""), required_scope="automation")
                    if not auth_res.get("ok"):
                        self._send_json(401 if "scope" not in str(auth_res.get("error", "")).lower() else 403, auth_res)
                        return
                    body = self._read_json()
                    name = str(body.get("name") or "").strip()
                    if not name:
                        self._send_json(400, {"ok": False, "error": "Missing protocol name."})
                        return
                    if not bridge.protocol_handler:
                        self._send_json(503, {"ok": False, "error": "Protocol handler not attached."})
                        return
                    # Remote bridge requests NEVER auto-approve consequential protocols (e.g. lockdown)
                    res = bridge.protocol_handler(name, False)
                    code = 403 if res.get("requires_approval") else (200 if res.get("ok") else 400)
                    self._send_json(code, {**dict(res), "credentials_exposed": False})
                    return
                self._send_json(404, {"ok": False, "error": "Not found."})

        self._server = ThreadingHTTPServer((self.host, self.port), _Handler)
        self.port = int(self._server.server_address[1])
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self.url

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None
