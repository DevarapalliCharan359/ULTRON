"""Secure internet access skill for ULTRON: TLS-verified search, page extraction, and downloads."""

from __future__ import annotations

import hashlib
import ipaddress
import re
import socket
import urllib.parse
from pathlib import Path
from typing import Any

import requests
from bs4 import BeautifulSoup

from ultron.config import WebConfig

DEFAULT_HEADERS = {
    "User-Agent": "ULTRON-Win11-Assistant/2.0 (+https://localhost)",
    "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8",
}


def validate_url(url: str, cfg: WebConfig) -> tuple[bool, str, str]:
    """Validate URL scheme, domain rules, and SSRF protection against private/local IPs."""
    if not cfg.enabled:
        return False, "", "Internet access is disabled in ULTRON WebConfig."

    raw = url.strip().strip('"').strip("'")
    if not raw:
        return False, "", "Empty URL."
    if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", raw):
        raw = f"https://{raw}"

    parsed = urllib.parse.urlparse(raw)
    scheme = parsed.scheme.lower()
    if scheme not in {"http", "https"}:
        return False, "", f"Blocked unsupported URL scheme '{scheme}'."
    if cfg.https_only and scheme == "http":
        parsed = parsed._replace(scheme="https")
        raw = urllib.parse.urlunparse(parsed)

    host = (parsed.hostname or "").strip().lower()
    if not host:
        return False, "", "URL has no valid hostname."

    if cfg.blocked_domains and any(host == d.lower() or host.endswith("." + d.lower()) for d in cfg.blocked_domains):
        return False, "", f"Domain '{host}' is blocked by WebConfig."
    if cfg.allowed_domains and not any(host == d.lower() or host.endswith("." + d.lower()) for d in cfg.allowed_domains):
        return False, "", f"Domain '{host}' is not in WebConfig.allowed_domains."

    if not cfg.allow_private_network:
        if host in {"localhost", "127.0.0.1", "::1"} or host.endswith(".local"):
            return False, "", f"Blocked local/internal host '{host}' (SSRF protection)."
        try:
            infos = socket.getaddrinfo(host, None)
            for info in infos:
                ip_str = info[4][0].split("%")[0]
                ip_obj = ipaddress.ip_address(ip_str)
                if (
                    ip_obj.is_private
                    or ip_obj.is_loopback
                    or ip_obj.is_link_local
                    or ip_obj.is_multicast
                    or ip_obj.is_reserved
                    or ip_obj.is_unspecified
                ):
                    return False, "", f"Blocked non-public IP address ({ip_str}) for '{host}'."
        except OSError as exc:
            return False, "", f"DNS resolution failed for '{host}': {exc}"

    return True, raw, ""


def web_search(query: str, cfg: WebConfig, max_results: int = 5) -> dict[str, Any]:
    """Perform a TLS-verified web search via DuckDuckGo."""
    if not cfg.enabled:
        return {"ok": False, "results": [], "message": "Internet access is disabled."}

    q = query.strip()
    if not q:
        return {"ok": False, "results": [], "message": "Search query cannot be empty."}

    ok, search_url, err = validate_url("https://html.duckduckgo.com/html/", cfg)
    if not ok:
        return {"ok": False, "results": [], "message": err}

    results: list[dict[str, str]] = []
    try:
        resp = requests.post(
            search_url,
            data={"q": q},
            headers=DEFAULT_HEADERS,
            timeout=cfg.timeout_sec,
            verify=True,
        )
        if resp.ok:
            soup = BeautifulSoup(resp.text, "html.parser")
            for item in soup.select(".result")[: max_results * 2]:
                a = item.select_one(".result__a")
                snip = item.select_one(".result__snippet")
                if not a:
                    continue
                href = str(a.get("href", ""))
                # Decode DuckDuckGo redirect uddg parameter if present
                if "uddg=" in href:
                    qs = urllib.parse.parse_qs(urllib.parse.urlparse(href).query)
                    if qs.get("uddg"):
                        href = qs["uddg"][0]
                results.append(
                    {
                        "title": a.get_text(" ", strip=True),
                        "url": href,
                        "snippet": snip.get_text(" ", strip=True) if snip else "",
                    }
                )
                if len(results) >= max_results:
                    break
    except Exception:
        pass

    # Fallback to DuckDuckGo Instant Answer JSON API
    if not results:
        ok_api, api_url, _ = validate_url("https://api.duckduckgo.com/", cfg)
        if ok_api:
            try:
                r = requests.get(
                    api_url,
                    params={"q": q, "format": "json", "no_html": 1, "skip_disambig": 1},
                    headers=DEFAULT_HEADERS,
                    timeout=cfg.timeout_sec,
                    verify=True,
                )
                if r.ok:
                    data = r.json()
                    if data.get("AbstractText"):
                        results.append(
                            {
                                "title": data.get("Heading") or q,
                                "url": data.get("AbstractURL") or "",
                                "snippet": data["AbstractText"],
                            }
                        )
                    for topic in data.get("RelatedTopics", [])[:max_results]:
                        if isinstance(topic, dict) and topic.get("Text"):
                            results.append(
                                {
                                    "title": topic.get("Text", "")[:80],
                                    "url": topic.get("FirstURL", ""),
                                    "snippet": topic.get("Text", ""),
                                }
                            )
            except Exception as exc:
                return {"ok": False, "results": [], "message": f"Web search failed: {exc}"}

    if not results:
        return {"ok": True, "results": [], "message": f"No search results found for '{q}'."}

    lines = [f"- **{r['title']}**\n  {r['url']}\n  {r['snippet']}" for r in results]
    return {
        "ok": True,
        "query": q,
        "results": results,
        "message": f"**Web Search Results for `{q}`:**\n" + "\n".join(lines),
    }


def fetch_webpage(url: str, cfg: WebConfig, max_chars: int = 4500) -> dict[str, Any]:
    """Fetch a webpage securely over HTTPS and extract readable text."""
    ok, safe_url, err = validate_url(url, cfg)
    if not ok:
        return {"ok": False, "message": err}

    try:
        with requests.get(
            safe_url,
            headers=DEFAULT_HEADERS,
            timeout=cfg.timeout_sec,
            verify=True,
            stream=True,
            allow_redirects=True,
        ) as resp:
            # Re-validate final redirect destination for SSRF
            ok_final, final_url, err_final = validate_url(resp.url, cfg)
            if not ok_final:
                return {"ok": False, "message": err_final}
            if not resp.ok:
                return {"ok": False, "message": f"HTTP {resp.status_code} fetching {final_url}"}

            chunks: list[bytes] = []
            total = 0
            for chunk in resp.iter_content(chunk_size=16384):
                total += len(chunk)
                if total > cfg.max_response_bytes:
                    break
                chunks.append(chunk)
            raw_html = b"".join(chunks).decode(resp.encoding or "utf-8", errors="replace")

        soup = BeautifulSoup(raw_html, "html.parser")
        for tag in soup(["script", "style", "noscript", "svg"]):
            tag.decompose()
        title = soup.title.get_text(" ", strip=True) if soup.title else final_url
        text = re.sub(r"\n{3,}", "\n\n", soup.get_text("\n", strip=True))
        return {
            "ok": True,
            "url": final_url,
            "title": title,
            "text": text[:max_chars],
            "message": f"**{title}** ({final_url})\n\n{text[:max_chars]}",
        }
    except Exception as exc:
        return {"ok": False, "message": f"Failed to fetch '{safe_url}': {exc}"}


def download_file(
    url: str, output_dir: str | Path, cfg: WebConfig, filename: str = ""
) -> dict[str, Any]:
    """Download a file securely to output_dir/downloads with SHA-256 verification."""
    ok, safe_url, err = validate_url(url, cfg)
    if not ok:
        return {"ok": False, "message": err}

    dl_dir = Path(output_dir) / "downloads"
    dl_dir.mkdir(parents=True, exist_ok=True)
    raw_name = filename.strip() or Path(urllib.parse.urlparse(safe_url).path).name or "download.bin"
    safe_name = re.sub(r"[^a-zA-Z0-9._-]+", "_", raw_name).strip("._") or "download.bin"
    dest = dl_dir / safe_name

    try:
        sha = hashlib.sha256()
        size = 0
        with requests.get(
            safe_url, headers=DEFAULT_HEADERS, timeout=cfg.timeout_sec, verify=True, stream=True
        ) as resp:
            ok_final, final_url, err_final = validate_url(resp.url, cfg)
            if not ok_final:
                return {"ok": False, "message": err_final}
            if not resp.ok:
                return {"ok": False, "message": f"Download failed with HTTP {resp.status_code}."}
            with dest.open("wb") as fh:
                for chunk in resp.iter_content(chunk_size=65536):
                    size += len(chunk)
                    if size > cfg.max_download_bytes:
                        fh.close()
                        dest.unlink(missing_ok=True)
                        return {"ok": False, "message": "Download aborted: file exceeds size limit."}
                    fh.write(chunk)
                    sha.update(chunk)
        digest = sha.hexdigest()
        return {
            "ok": True,
            "url": final_url,
            "file_path": str(dest),
            "bytes": size,
            "sha256": digest,
            "message": f"Downloaded `{dest.name}` ({size} bytes) to `{dest}`\nSHA-256: `{digest}`",
        }
    except Exception as exc:
        return {"ok": False, "message": f"Download failed: {exc}"}


def execute_web_task(
    instruction: str, cfg: WebConfig, llm_router: Any = None
) -> dict[str, Any]:
    """Search the web for a user task, inspect top pages, and synthesize a sourced answer."""
    search_res = web_search(instruction, cfg, max_results=3)
    if not search_res.get("ok"):
        return search_res
    hits = search_res.get("results", [])
    if not hits:
        return search_res

    gathered: list[str] = []
    sources: list[str] = []
    for hit in hits[:2]:
        u = hit.get("url", "")
        if u:
            page = fetch_webpage(u, cfg, max_chars=2200)
            if page.get("ok"):
                sources.append(page["url"])
                gathered.append(f"Source: {page['title']} ({page['url']})\n{page['text']}")
            else:
                sources.append(u)
                gathered.append(f"Snippet ({u}): {hit.get('snippet', '')}")

    combined = "\n\n---\n\n".join(gathered)
    if llm_router is not None and combined:
        llm_res = llm_router.generate(
            f"User request: {instruction}\n\nWeb evidence:\n{combined}\n\n"
            "Provide a clear, accurate, concise answer citing the source URLs.",
            system_prompt="You are ULTRON. Summarize verified web findings concisely and cite URLs.",
            max_tokens=900,
        )
        if llm_res.ok:
            return {
                "ok": True,
                "sources": sources,
                "message": f"{llm_res.text}\n\n**Sources:**\n" + "\n".join(f"- {s}" for s in sources),
            }

    return search_res
