"""Lightweight Model Context Protocol (MCP) JSON-RPC 2.0 client for ULTRON (stdio & HTTP)."""

from __future__ import annotations

import json
import os
import subprocess
from typing import Any

import requests

from ultron.config import MCPConfig, WebConfig


def _rpc_stdio(
    command: str,
    args: list[str] | None,
    env_extra: dict[str, str] | None,
    method: str,
    params: dict[str, Any] | None = None,
    timeout: int = 12,
) -> dict[str, Any]:
    if not str(command or "").strip():
        return {"error": {"message": "MCP stdio command cannot be empty."}}
    timeout = max(1, min(60, int(timeout)))
    env = os.environ.copy()
    if env_extra:
        env.update({str(k): str(v) for k, v in env_extra.items()})

    init_req = json.dumps(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "ULTRON", "version": "2.0.0"},
            },
        }
    )
    init_notif = json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}})
    call_req = json.dumps({"jsonrpc": "2.0", "id": 2, "method": method, "params": params or {}})
    stdin_payload = f"{init_req}\n{init_notif}\n{call_req}\n"

    proc = None
    try:
        proc = subprocess.run(
            [command, *(args or [])],
            input=stdin_payload,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"error": {"message": f"Failed to run MCP stdio server `{command}`: {exc}"}}
    init_err: dict[str, Any] | None = None
    for line in reversed(proc.stdout.splitlines()):
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
            if isinstance(obj, dict):
                if obj.get("id") == 2:
                    return obj
                if obj.get("id") == 1 and "error" in obj and init_err is None:
                    init_err = obj
        except ValueError:
            continue
    if init_err is not None:
        return init_err
    err_txt = (proc.stderr or proc.stdout or "No JSON-RPC response").strip()
    return {"error": {"message": err_txt[:400]}}


def _rpc_http(
    url: str,
    headers: dict[str, str] | None,
    method: str,
    params: dict[str, Any] | None,
    web_cfg: WebConfig,
) -> dict[str, Any]:
    from ultron.skills.web_agent import validate_url

    ok, safe_url, err = validate_url(url, web_cfg)
    if not ok:
        return {"error": {"message": err}}
    req_headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if headers:
        req_headers.update({str(k): str(v) for k, v in headers.items()})
    try:
        resp = requests.post(
            safe_url,
            headers=req_headers,
            json={"jsonrpc": "2.0", "id": 2, "method": method, "params": params or {}},
            timeout=15,
            verify=True,
            allow_redirects=False,
        )
        if not resp.ok:
            return {"error": {"message": f"HTTP {resp.status_code}: {resp.text[:300]}"}}
        parsed = resp.json()
        if not isinstance(parsed, dict):
            return {"error": {"message": "MCP HTTP response must be a JSON object."}}
        return parsed
    except (requests.RequestException, ValueError) as exc:
        return {"error": {"message": f"MCP HTTP transport error: {exc}"}}


def _dispatch_rpc(
    mcp_cfg: MCPConfig,
    server_name: str,
    method: str,
    params: dict[str, Any] | None = None,
    web_cfg: WebConfig | None = None,
) -> dict[str, Any]:
    if not mcp_cfg.enabled:
        return {"error": {"message": "MCP support is disabled in ULTRON Settings."}}
    spec = mcp_cfg.servers.get(server_name)
    if not isinstance(spec, dict):
        return {"error": {"message": f"Unknown MCP server '{server_name}'. Configure it in Settings or `add mcp server ...`."}}
    if spec.get("url"):
        return _rpc_http(str(spec["url"]), spec.get("headers"), method, params, web_cfg or WebConfig())
    if spec.get("command"):
        return _rpc_stdio(
            str(spec["command"]),
            list(spec.get("args") or []),
            spec.get("env"),
            method,
            params,
        )
    return {"error": {"message": f"MCP server '{server_name}' has neither 'command' nor 'url'."}}


def list_mcp_servers(mcp_cfg: MCPConfig) -> dict[str, Any]:
    """Return configured MCP servers."""
    items = []
    for name, spec in mcp_cfg.servers.items():
        if not isinstance(spec, dict):
            continue
        target = spec.get("url") or " ".join([str(spec.get("command", "")), *list(spec.get("args") or [])]).strip()
        items.append({"name": name, "transport": "http" if spec.get("url") else "stdio", "target": target})
    if not items:
        return {
            "ok": True,
            "servers": [],
            "message": (
                "No MCP servers configured yet.\n"
                "Add one via `add mcp server <name> <command or https://url>` or in Settings -> MCP Servers."
            ),
        }
    lines = [f"- **{it['name']}** ({it['transport']}): `{it['target']}`" for it in items]
    return {"ok": True, "servers": items, "message": "**Configured MCP Servers:**\n" + "\n".join(lines)}


def _err_msg(err: Any) -> str:
    return str(err.get("message", err)) if isinstance(err, dict) else str(err)


def list_mcp_tools(mcp_cfg: MCPConfig, server_name: str, web_cfg: WebConfig | None = None) -> dict[str, Any]:
    """Discover available tools exposed by an MCP server."""
    if mcp_cfg is None or not server_name or not isinstance(server_name, str) or not server_name.strip():
        return {"ok": False, "tools": [], "message": "MCP config and server name are required."}
    res = _dispatch_rpc(mcp_cfg, server_name, "tools/list", {}, web_cfg=web_cfg)
    if "error" in res:
        msg = _err_msg(res["error"])
        return {"ok": False, "tools": [], "message": f"MCP `{server_name}` tools/list failed: {msg}"}
    result = res.get("result") or {}
    tools = result.get("tools", []) if isinstance(result, dict) else []
    if not tools:
        return {"ok": True, "tools": [], "message": f"MCP server `{server_name}` exposed no tools."}
    lines = [f"- **{t.get('name')}**: {t.get('description', '')[:120]}" for t in tools[:30]]
    return {"ok": True, "tools": tools, "message": f"**MCP Tools on `{server_name}`:**\n" + "\n".join(lines)}


def call_mcp_tool(
    mcp_cfg: MCPConfig,
    server_name: str,
    tool_name: str,
    arguments: dict[str, Any] | None = None,
    web_cfg: WebConfig | None = None,
) -> dict[str, Any]:
    """Invoke a tool on an MCP server and extract human-readable content."""
    if mcp_cfg is None or not server_name or not isinstance(server_name, str) or not server_name.strip() or not tool_name or not isinstance(tool_name, str) or not tool_name.strip():
        return {"ok": False, "message": "MCP config, server name, and tool name are required."}
    res = _dispatch_rpc(
        mcp_cfg,
        server_name,
        "tools/call",
        {"name": tool_name, "arguments": arguments or {}},
        web_cfg=web_cfg,
    )
    if "error" in res:
        msg = _err_msg(res["error"])
        return {"ok": False, "message": f"MCP tool `{server_name}.{tool_name}` failed: {msg}"}
    raw_result = res.get("result")
    result = raw_result if isinstance(raw_result, dict) else {}
    blocks = result.get("content", []) or []
    texts = [
        str(b.get("text", ""))
        for b in blocks
        if isinstance(b, dict) and b.get("type") == "text"
    ]
    body = "\n".join(texts).strip() or json.dumps(raw_result if raw_result is not None else result, indent=2)
    return {
        "ok": not bool(result.get("isError")),
        "result": raw_result if raw_result is not None else result,
        "message": f"**[MCP: {server_name}.{tool_name}]**\n\n{body}",
    }
