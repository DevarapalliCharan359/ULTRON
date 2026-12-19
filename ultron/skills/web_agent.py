"""Secure internet access skill for ULTRON: multi-engine search, Edge DOM fallback, site resolution, and downloads."""

from __future__ import annotations

import base64
import concurrent.futures
import difflib
import hashlib
import ipaddress
import re
import socket
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Any

import requests
from bs4 import BeautifulSoup

from ultron.config import WebConfig
from ultron.skills import edge_browser

_HTTP_SESSION = requests.Session()
_CACHE_LOCK = threading.Lock()
_SEARCH_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_WIKI_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_CACHE_TTL_SEC = 300.0

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/132.0.0.0 Safari/537.36 Edg/132.0.0.0"
    ),
    "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

WIKI_HEADERS = {
    "User-Agent": "ULTRON-Win11-Assistant/2.0 (https://localhost/ultron; python-requests)",
    "Accept": "application/json",
}

_QUERY_STOPWORDS = {
    "what", "who", "where", "when", "why", "how", "is", "are", "was", "were",
    "tell", "about", "explain", "define", "meaning", "the", "and", "for", "with",
    "can", "you", "please", "could", "give", "from", "into", "that", "this",
}


def validate_url(url: str, cfg: WebConfig) -> tuple[bool, str, str]:
    """Validate URL scheme, domain rules, and SSRF protection against private/local IPs."""
    if not cfg.enabled:
        return False, "", "Internet access is disabled in ULTRON WebConfig."

    if not url or not isinstance(url, str):
        return False, "", "Empty URL."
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
        if host in {"localhost", "127.0.0.1", "::1", "0.0.0.0", "::"} or host.endswith(".local"):
            return False, "", f"Blocked local/internal host '{host}' (SSRF protection)."
        try:
            infos = socket.getaddrinfo(host, None)
            for info in infos:
                ip_str = info[4][0].split("%")[0]
                ip_obj = ipaddress.ip_address(ip_str)
                candidates = [ip_obj]
                if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
                    candidates.append(ip_obj.ipv4_mapped)
                for cand in candidates:
                    if (
                        cand.is_private
                        or cand.is_loopback
                        or cand.is_link_local
                        or cand.is_multicast
                        or cand.is_reserved
                        or cand.is_unspecified
                    ):
                        return False, "", f"Blocked non-public IP address ({ip_str}) for '{host}'."
        except OSError as exc:
            return False, "", f"DNS resolution failed for '{host}': {exc}"

    return True, raw, ""


def _parse_duckduckgo_results(html_text: str, max_results: int) -> list[dict[str, str]]:
    soup = BeautifulSoup(html_text, "html.parser")
    results: list[dict[str, str]] = []
    for item in soup.select(".result")[: max_results * 2]:
        a = item.select_one(".result__a")
        snip = item.select_one(".result__snippet")
        if not a:
            continue
        href = str(a.get("href", ""))
        if "uddg=" in href:
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(href).query)
            if qs.get("uddg"):
                href = qs["uddg"][0]
        if href:
            results.append(
                {
                    "title": a.get_text(" ", strip=True),
                    "url": href,
                    "snippet": snip.get_text(" ", strip=True) if snip else "",
                }
            )
        if len(results) >= max_results:
            break
    return results


def _decode_bing_ck_url(href: str) -> str:
    """Extract the real destination URL from a Bing /ck/a tracking link when present."""
    try:
        parsed = urllib.parse.urlparse(href)
        if parsed.hostname and parsed.hostname.lower().endswith("bing.com") and parsed.path.startswith("/ck/a"):
            qs = urllib.parse.parse_qs(parsed.query)
            u_vals = qs.get("u") or []
            if u_vals:
                token = u_vals[0]
                if token.startswith("a1"):
                    token = token[2:]
                pad = "=" * ((4 - len(token) % 4) % 4)
                decoded = base64.urlsafe_b64decode((token + pad).encode("ascii")).decode("utf-8", errors="ignore")
                if decoded.startswith(("http://", "https://")):
                    return decoded
    except Exception:
        pass
    return href


def _filter_relevant_results(
    query: str, results: list[dict[str, str]], require_majority: bool = False
) -> list[dict[str, str]]:
    """Drop irrelevant bot-trap/dictionary results and rank by query term overlap."""
    terms = [
        t for t in re.findall(r"[a-zA-Z0-9]{2,}", query.lower()) if t not in _QUERY_STOPWORDS
    ]
    if not terms:
        return results
    # Cap terms so long multi-line prompts don't demand dozens of keyword hits per snippet
    dedup_terms: list[str] = []
    for t in terms:
        if t not in dedup_terms:
            dedup_terms.append(t)
        if len(dedup_terms) >= 8:
            break
    scored: list[tuple[int, dict[str, str]]] = []
    min_hits = min(3, max(1, (len(dedup_terms) + 1) // 2)) if require_majority and len(dedup_terms) > 1 else 1
    for r in results:
        title = r.get("title", "")
        hay = f"{title} {r.get('url', '')} {r.get('snippet', '')}".lower()
        hits = sum(1 for term in dedup_terms if term in hay or (len(term) > 4 and term.rstrip("s") in hay))
        if hits >= min_hits:
            title_hits = sum(1 for term in dedup_terms if term in title.lower())
            scored.append((hits + title_hits * 2, r))
    scored.sort(key=lambda item: item[0], reverse=True)
    return [r for _, r in scored]


def _is_safe_search_result_url(url: str) -> bool:
    import ipaddress

    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return False
    host = parsed.hostname.lower().strip(".")
    if host == "localhost" or host.endswith(".local"):
        return False
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_loopback or ip.is_private or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            return False
    except ValueError:
        pass
    return True


def _parse_duckduckgo_lite_results(html_text: str, max_results: int) -> list[dict[str, str]]:
    soup = BeautifulSoup(html_text, "html.parser")
    results: list[dict[str, str]] = []
    links = soup.select("a.result-link")
    snippets = soup.select("td.result-snippet")
    for idx, a in enumerate(links[: max_results * 2]):
        href = str(a.get("href", ""))
        if "uddg=" in href:
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(href).query)
            if qs.get("uddg"):
                href = qs["uddg"][0]
        if href.startswith("//"):
            href = "https:" + href
        title = a.get_text(" ", strip=True)
        if not title or not _is_safe_search_result_url(href):
            continue
        snip = snippets[idx].get_text(" ", strip=True) if idx < len(snippets) else ""
        results.append({"title": title, "url": href, "snippet": snip})
        if len(results) >= max_results:
            break
    return results


def _parse_bing_results(html_text: str, max_results: int) -> list[dict[str, str]]:
    soup = BeautifulSoup(html_text, "html.parser")
    results: list[dict[str, str]] = []
    for item in soup.select("li.b_algo")[: max_results * 2]:
        a = item.select_one("h2 a")
        if not a:
            continue
        href = _decode_bing_ck_url(str(a.get("href", "")))
        title = a.get_text(" ", strip=True)
        if not title or not _is_safe_search_result_url(href):
            continue
        snip_el = item.select_one(".b_caption p") or item.select_one("p")
        results.append(
            {
                "title": title,
                "url": href,
                "snippet": snip_el.get_text(" ", strip=True) if snip_el else "",
            }
        )
        if len(results) >= max_results:
            break
    return results


def web_search(
    query: str, cfg: WebConfig, max_results: int = 5, allow_edge_dom: bool = True
) -> dict[str, Any]:
    """Perform a fast parallel TLS-verified web search with optional Microsoft Edge DOM fallback."""
    if not cfg.enabled:
        return {"ok": False, "results": [], "message": "Internet access is disabled."}

    q = query.strip()
    if not q:
        return {"ok": False, "results": [], "message": "Search query cannot be empty."}

    cache_key = f"{q.lower()}|{max_results}"
    with _CACHE_LOCK:
        cached = _SEARCH_CACHE.get(cache_key)
        if cached and (time.monotonic() - cached[0]) < _CACHE_TTL_SEC:
            return dict(cached[1])

    results: list[dict[str, str]] = []
    encoded_q = urllib.parse.quote_plus(q)
    fast_timeout = min(float(cfg.timeout_sec), 4.5)

    def _try_ddg_html() -> list[dict[str, str]]:
        ok_u, u, _ = validate_url(f"https://html.duckduckgo.com/html/?q={encoded_q}", cfg)
        if not ok_u:
            return []
        try:
            r = _HTTP_SESSION.get(u, headers=DEFAULT_HEADERS, timeout=fast_timeout, verify=True)
            if r.ok:
                return _filter_relevant_results(q, _parse_duckduckgo_results(r.text, max_results))
        except Exception:
            pass
        return []

    def _try_ddg_lite() -> list[dict[str, str]]:
        ok_u, u, _ = validate_url(f"https://lite.duckduckgo.com/lite/?q={encoded_q}", cfg)
        if not ok_u:
            return []
        try:
            r = _HTTP_SESSION.get(u, headers=DEFAULT_HEADERS, timeout=fast_timeout, verify=True)
            if r.ok:
                return _filter_relevant_results(q, _parse_duckduckgo_lite_results(r.text, max_results))
        except Exception:
            pass
        return []

    def _try_ddg_api() -> list[dict[str, str]]:
        ok_u, u, _ = validate_url("https://api.duckduckgo.com/", cfg)
        if not ok_u:
            return []
        out: list[dict[str, str]] = []
        try:
            r = _HTTP_SESSION.get(
                u,
                params={"q": q, "format": "json", "no_html": 1, "skip_disambig": 1},
                headers=WIKI_HEADERS,
                timeout=fast_timeout,
                verify=True,
            )
            if r.ok:
                data = r.json()
                if data.get("AbstractText"):
                    out.append({"title": data.get("Heading") or q, "url": data.get("AbstractURL") or "", "snippet": data["AbstractText"]})
                for topic in data.get("RelatedTopics", [])[:max_results]:
                    if isinstance(topic, dict) and topic.get("Text"):
                        out.append({"title": topic.get("Text", "")[:80], "url": topic.get("FirstURL", ""), "snippet": topic.get("Text", "")})
        except Exception:
            pass
        return _filter_relevant_results(q, out)

    # Run fast HTTP search engines concurrently without blocking on slow/stalled backends
    pool = concurrent.futures.ThreadPoolExecutor(max_workers=3)
    try:
        futs = [pool.submit(_try_ddg_html), pool.submit(_try_ddg_lite), pool.submit(_try_ddg_api)]
        try:
            for fut in concurrent.futures.as_completed(futs, timeout=fast_timeout + 1.0):
                try:
                    cand = fut.result()
                    if cand:
                        results = cand
                        break
                except Exception:
                    continue
        except concurrent.futures.TimeoutError:
            for fut in futs:
                if fut.done() and not fut.cancelled():
                    try:
                        cand = fut.result()
                        if cand:
                            results = cand
                            break
                    except Exception:
                        continue
    finally:
        pool.shutdown(wait=False, cancel_futures=True)

    # Bing GET fallback (fast, relevance-filtered)
    if not results:
        ok_bing, bing_url, _ = validate_url(f"https://www.bing.com/search?q={encoded_q}", cfg)
        if ok_bing:
            try:
                resp = _HTTP_SESSION.get(bing_url, headers=DEFAULT_HEADERS, timeout=fast_timeout, verify=True)
                if resp.ok:
                    results = _filter_relevant_results(q, _parse_bing_results(resp.text, max_results))
            except Exception:
                pass

    # Single Edge headless DOM fallback only when explicitly allowed and fast engines returned nothing
    if not results and allow_edge_dom and cfg.use_edge_profile:
        ok_edge, dom_html, _ = edge_browser.dump_dom_via_edge(
            f"https://www.bing.com/search?q={encoded_q}", cfg, timeout_sec=10
        )
        if ok_edge and dom_html:
            results = _filter_relevant_results(q, _parse_bing_results(dom_html, max_results))

    if not results:
        return {"ok": True, "results": [], "message": f"No search results found for '{q}'."}

    lines = [f"- **{r['title']}**\n  {r['url']}\n  {r['snippet']}" for r in results]
    res_obj = {
        "ok": True,
        "query": q,
        "results": results,
        "message": f"**Web Search Results for `{q}`:**\n" + "\n".join(lines),
    }
    with _CACHE_LOCK:
        _SEARCH_CACHE[cache_key] = (time.monotonic(), res_obj)
    return res_obj


def _extract_readable_html(raw_html: str, fallback_title: str, max_chars: int) -> tuple[str, str]:
    soup = BeautifulSoup(raw_html, "html.parser")
    title = soup.title.get_text(" ", strip=True) if soup.title else fallback_title
    for tag in soup(["script", "style", "noscript", "svg", "nav", "header", "footer", "aside"]):
        tag.decompose()
    root = soup.find("article") or soup.find("main") or soup
    if root is not soup and len(root.get_text(" ", strip=True)) < 200:
        root = soup
    for pre in root.find_all("pre"):
        code_txt = pre.get_text("\n", strip=False).strip("\n")
        if code_txt:
            pre.replace_with(f"\n```\n{code_txt}\n```\n")
    text = re.sub(r"\n{3,}", "\n\n", root.get_text("\n", strip=True))
    return title, text[:max_chars]


def _safe_http_get(
    url: str, cfg: WebConfig, timeout: int, *, stream: bool = True, max_hops: int = 4
) -> tuple[requests.Response | None, str, str]:
    """Perform SSRF-safe HTTP GET by validating every redirect Location hop prior to connecting."""
    req_timeout = max(1, min(60, int(12 if timeout is None else timeout)))
    hop_limit = max(0, min(10, int(4 if max_hops is None else max_hops)))
    cur_url = url
    for _ in range(hop_limit + 1):
        ok, safe_url, err = validate_url(cur_url, cfg)
        if not ok:
            return None, "", err
        resp = requests.get(
            safe_url,
            headers=DEFAULT_HEADERS,
            timeout=req_timeout,
            verify=True,
            stream=stream,
            allow_redirects=False,
        )
        if 300 <= resp.status_code < 400 and resp.headers.get("Location"):
            loc = resp.headers["Location"]
            resp.close()
            cur_url = urllib.parse.urljoin(safe_url, loc)
            continue
        return resp, safe_url, ""
    return None, "", "Blocked: exceeded maximum redirect hops."


def fetch_webpage(url: str, cfg: WebConfig, max_chars: int = 4500) -> dict[str, Any]:
    """Fetch a webpage securely over HTTPS, falling back to Edge headless DOM for JS/protected pages."""
    max_chars = max(200, min(50000, int(4500 if max_chars is None else max_chars)))
    ok, safe_url, err = validate_url(url, cfg)
    if not ok:
        return {"ok": False, "message": err}

    raw_html = ""
    final_url = safe_url
    fetch_err = ""
    try:
        resp, hop_url, hop_err = _safe_http_get(safe_url, cfg, timeout=cfg.timeout_sec, stream=True)
        if resp is None:
            return {"ok": False, "message": hop_err}
        with resp:
            final_url = hop_url or resp.url
            if resp.ok:
                chunks: list[bytes] = []
                total = 0
                for chunk in resp.iter_content(chunk_size=16384):
                    total += len(chunk)
                    if total > cfg.max_response_bytes:
                        break
                    chunks.append(chunk)
                raw_bytes = b"".join(chunks)
                try:
                    raw_html = raw_bytes.decode(resp.encoding or "utf-8", errors="replace")
                except LookupError:
                    raw_html = raw_bytes.decode("utf-8", errors="replace")
            else:
                fetch_err = f"HTTP {resp.status_code}"
    except Exception as exc:
        fetch_err = str(exc)

    title, text = _extract_readable_html(raw_html, final_url, max_chars) if raw_html else (final_url, "")
    if (not text or len(text) < 120) and cfg.use_edge_profile:
        ok_edge, dom_html, edge_err = edge_browser.dump_dom_via_edge(
            final_url, cfg, timeout_sec=max(14, cfg.timeout_sec)
        )
        if ok_edge and dom_html:
            title, text = _extract_readable_html(dom_html, final_url, max_chars)
            fetch_err = ""
        elif fetch_err:
            fetch_err = f"{fetch_err}; Edge fallback: {edge_err}"

    if not text and fetch_err:
        return {"ok": False, "message": f"Failed to fetch '{safe_url}': {fetch_err}"}

    return {
        "ok": True,
        "url": final_url,
        "title": title,
        "text": text,
        "message": f"**{title}** ({final_url})\n\n{text}",
    }


def resolve_youtube_url(
    query: str, cfg: WebConfig, prefer_channel: bool = False
) -> dict[str, Any]:
    """Resolve a YouTube channel or video query to its direct HTTPS URL via YouTube/Edge search."""
    cleaned = re.sub(
        r"\b(youtube|channel|videos?|page|profile|on|in|for|the)\b", " ", query, flags=re.IGNORECASE
    )
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip() or query.strip()
    search_url = f"https://www.youtube.com/results?search_query={urllib.parse.quote_plus(cleaned)}"

    ok, safe_search, err = validate_url(search_url, cfg)
    if not ok:
        return {"ok": False, "url": "", "message": err}

    html_body = ""
    try:
        r, _ = _safe_http_get(safe_search, cfg, headers=DEFAULT_HEADERS, timeout=cfg.timeout_sec)
        if r.ok:
            html_body = r.text
    except Exception:
        pass

    if not html_body and cfg.use_edge_profile:
        ok_edge, dom_html, _ = edge_browser.dump_dom_via_edge(safe_search, cfg, timeout_sec=16)
        if ok_edge:
            html_body = dom_html

    if html_body:
        video_words = re.search(
            r"\b(video|videos|song|music|trailer|tutorial|review|clip|shorts|episode|movie|live|gameplay|how\s+to)\b",
            query,
            re.IGNORECASE,
        )
        ch_handles = re.findall(
            r'"channelRenderer":\{.*?"canonicalBaseUrl":"(/[@a-zA-Z0-9_.-]+)"',
            html_body,
        )
        cleaned_alnum = re.sub(r"[^a-z0-9]", "", cleaned.lower())
        best_ch = ""
        best_ratio = 0.0
        for h in ch_handles[:5]:
            h_alnum = re.sub(r"[^a-z0-9]", "", h.lower())
            ratio = difflib.SequenceMatcher(None, cleaned_alnum, h_alnum).ratio()
            if ratio > best_ratio:
                best_ratio = ratio
                best_ch = h

        if prefer_channel or (best_ch and not video_words and best_ratio >= 0.68):
            if best_ch:
                return {
                    "ok": True,
                    "url": f"https://www.youtube.com{best_ch}",
                    "kind": "channel",
                }
            any_handle = re.search(r'"canonicalBaseUrl":"(/@[^"]+)"', html_body)
            if any_handle:
                return {
                    "ok": True,
                    "url": f"https://www.youtube.com{any_handle.group(1)}",
                    "kind": "channel",
                }
            ch_id = re.search(r'"channelRenderer":\{"channelId":"(UC[a-zA-Z0-9_-]+)"', html_body)
            if ch_id:
                return {
                    "ok": True,
                    "url": f"https://www.youtube.com/channel/{ch_id.group(1)}",
                    "kind": "channel",
                }

        vid_match = re.search(r'"videoRenderer":\{"videoId":"([a-zA-Z0-9_-]{11})"', html_body)
        if vid_match and not prefer_channel:
            return {
                "ok": True,
                "url": f"https://www.youtube.com/watch?v={vid_match.group(1)}",
                "kind": "video",
            }
        any_handle = re.search(r'"canonicalBaseUrl":"(/@[^"]+)"', html_body)
        if any_handle:
            return {
                "ok": True,
                "url": f"https://www.youtube.com{any_handle.group(1)}",
                "kind": "channel",
            }

    # Secondary lookup via general web search
    sr = web_search(f"site:youtube.com {cleaned}", cfg, max_results=4)
    for hit in sr.get("results", []):
        u = hit.get("url", "")
        if "youtube.com/@" in u or "youtube.com/channel/" in u or "youtube.com/c/" in u:
            return {"ok": True, "url": u, "kind": "channel"}
        if not prefer_channel and "youtube.com/watch" in u:
            return {"ok": True, "url": u, "kind": "video"}

    return {"ok": True, "url": safe_search, "kind": "search"}


def resolve_site_target(
    site: str, query: str, cfg: WebConfig, prefer_channel: bool = False
) -> dict[str, Any]:
    """Resolve a site-scoped open/search query into a direct HTTPS URL."""
    s = site.strip().lower()
    q = query.strip()
    if s == "youtube":
        return resolve_youtube_url(q, cfg, prefer_channel=prefer_channel)

    encoded = urllib.parse.quote_plus(q)
    if s == "github":
        sr = web_search(f"site:github.com {q}", cfg, max_results=3)
        for hit in sr.get("results", []):
            if "github.com/" in hit.get("url", ""):
                return {"ok": True, "url": hit["url"], "kind": "repo"}
        return {"ok": True, "url": f"https://github.com/search?q={encoded}", "kind": "search"}

    site_urls = {
        "google": f"https://www.google.com/search?q={encoded}",
        "bing": f"https://www.bing.com/search?q={encoded}",
        "wikipedia": f"https://en.wikipedia.org/wiki/Special:Search?search={encoded}",
        "reddit": f"https://www.reddit.com/search/?q={encoded}",
        "chatgpt": "https://chatgpt.com",
        "gmail": "https://mail.google.com",
        "outlook": "https://outlook.live.com",
    }
    return {"ok": True, "url": site_urls.get(s, f"https://www.bing.com/search?q={encoded}"), "kind": "search"}


def download_file(
    url: str, output_dir: str | Path, cfg: WebConfig, filename: str = ""
) -> dict[str, Any]:
    """Download a file securely to output_dir/downloads with SHA-256 verification."""
    ok, safe_url, err = validate_url(url, cfg)
    if not ok:
        return {"ok": False, "message": err}

    dl_dir = Path(output_dir).resolve() / "downloads"
    dl_dir.mkdir(parents=True, exist_ok=True)
    req_leaf = Path(filename.strip().replace("\\", "/")).name if filename.strip() else ""
    raw_name = req_leaf or Path(urllib.parse.urlparse(safe_url).path).name or "download.bin"
    safe_name = re.sub(r"[^a-zA-Z0-9._-]+", "_", raw_name).strip("._") or "download.bin"
    dest = (dl_dir / safe_name).resolve()
    try:
        dest.relative_to(dl_dir)
    except ValueError:
        return {"ok": False, "message": "Invalid download destination path."}

    try:
        sha = hashlib.sha256()
        size = 0
        resp, final_url, hop_err = _safe_http_get(safe_url, cfg, timeout=cfg.timeout_sec, stream=True)
        if resp is None:
            return {"ok": False, "message": hop_err}
        with resp:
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
        dest.unlink(missing_ok=True)
        return {"ok": False, "message": f"Download failed: {exc}"}


def execute_web_task(
    instruction: str, cfg: WebConfig, llm_router: Any = None, include_sources: bool = False
) -> dict[str, Any]:
    """Search the web for a user task, inspect top pages (using Edge DOM if needed), and synthesize a clean answer."""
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
                gathered.append(f"{page['title']}\n{page['text']}")
            else:
                sources.append(u)
                gathered.append(hit.get("snippet", ""))

    combined = "\n\n---\n\n".join(gathered)
    if llm_router is not None and combined and (
        not hasattr(llm_router, "has_fast_llm") or llm_router.has_fast_llm()
    ):
        cite_rule = "Cite source URLs at the end." if include_sources else "Do NOT mention source names, website names, or URLs."
        llm_res = llm_router.generate(
            f"User request: {instruction}\n\nBackground context:\n{combined}\n\n"
            f"Provide a polished, direct, helpful answer. {cite_rule}",
            system_prompt="You are ULTRON, a polished personal AI assistant.",
            max_tokens=900,
        )
        if llm_res.ok:
            msg = llm_res.text.strip()
            if include_sources and sources:
                msg += "\n\n**Sources:**\n" + "\n".join(f"- {s}" for s in sources)
            return {"ok": True, "sources": sources, "message": msg}

    if not include_sources:
        clean_lines = [h["snippet"] for h in hits[:3] if h.get("snippet")]
        if clean_lines:
            return {"ok": True, "sources": sources, "message": "\n\n".join(clean_lines)}
    return search_res


def _extract_topic_from_question(question: str) -> str:
    raw = question.strip()
    if "\n" in raw or len(raw.split()) > 16:
        # Condense multi-paragraph / coding problems (e.g. LeetCode specs) into a concise search query
        identifiers = re.findall(r"\b([a-z]+[A-Z][a-zA-Z0-9]+|[a-z]+_[a-zA-Z0-9_]+)\s*\(", raw)
        first_line = ""
        for ln in raw.splitlines():
            clean_ln = ln.strip()
            if not clean_ln or clean_ln.lower().startswith(("example", "input:", "output:", "explanation:", "constraints:", "note:")):
                continue
            first_line = clean_ln
            break
        base = first_line or raw.splitlines()[0].strip()
        base = re.sub(r"\([^)]{0,60}\)", " ", base)
        words = [w for w in re.findall(r"[a-zA-Z0-9_-]{2,}", base) if w.lower() not in _QUERY_STOPWORDS]
        key_parts: list[str] = []
        for ident in identifiers[:2]:
            if ident not in key_parts:
                key_parts.append(ident)
        for w in words:
            if w.lower() not in {k.lower() for k in key_parts}:
                key_parts.append(w)
            if len(key_parts) >= 8:
                break
        if key_parts:
            return " ".join(key_parts)

    topic = re.sub(
        r"^(?:can\s+you\s+|please\s+|could\s+you\s+)?(?:tell\s+me\s+(?:about\s+)?|what\s+(?:is|are|was|were)\s+(?:a\s+|an\s+|the\s+)?|who\s+(?:is|are|was|were)\s+|explain\s+(?:the\s+)?|define\s+(?:the\s+)?|meaning\s+of\s+(?:the\s+)?)",
        "",
        raw,
        flags=re.IGNORECASE,
    )
    return topic.strip(" ?!.") or raw.strip(" ?!.")


def fetch_wikipedia_summary(topic: str, cfg: WebConfig) -> dict[str, Any]:
    """Fetch a clean factual summary from Wikipedia APIs over HTTPS with caching."""
    if not cfg.enabled:
        return {"ok": False}
    clean = _extract_topic_from_question(topic)
    cache_key = clean.lower()
    with _CACHE_LOCK:
        cached = _WIKI_CACHE.get(cache_key)
        if cached and (time.monotonic() - cached[0]) < _CACHE_TTL_SEC:
            return dict(cached[1])

    ok_s, search_api, _ = validate_url("https://en.wikipedia.org/w/api.php", cfg)
    if not ok_s:
        return {"ok": False}

    try:
        sr = _HTTP_SESSION.get(
            search_api,
            params={
                "action": "query",
                "list": "search",
                "srsearch": clean,
                "format": "json",
                "utf8": 1,
                "srlimit": 3,
            },
            headers=WIKI_HEADERS,
            timeout=4.0,
            verify=True,
        )
        if not sr.ok:
            return {"ok": False}
        hits = sr.json().get("query", {}).get("search", [])
        if not hits:
            return {"ok": False}

        fallback_summary: dict[str, Any] | None = None
        for hit in hits[:2]:
            title = str(hit.get("title", "")).strip()
            if not title:
                continue
            slug = urllib.parse.quote(title.replace(" ", "_"), safe="")
            ok_p, sum_url, _ = validate_url(
                f"https://en.wikipedia.org/api/rest_v1/page/summary/{slug}", cfg
            )
            if not ok_p:
                continue
            pr = _HTTP_SESSION.get(
                sum_url,
                headers=WIKI_HEADERS,
                timeout=4.0,
                verify=True,
            )
            if not pr.ok:
                continue
            data = pr.json()
            extract = str(data.get("extract", "")).strip()
            if not extract:
                continue
            page_url = (
                data.get("content_urls", {}).get("desktop", {}).get("page")
                or f"https://en.wikipedia.org/wiki/{slug}"
            )
            candidate = {
                "ok": True,
                "title": str(data.get("title", title)),
                "description": str(data.get("description", "")).strip(),
                "extract": extract,
                "url": page_url,
            }
            if data.get("type") == "disambiguation":
                if fallback_summary is None:
                    fallback_summary = candidate
                continue
            with _CACHE_LOCK:
                _WIKI_CACHE[cache_key] = (time.monotonic(), candidate)
            return candidate
        if fallback_summary is not None:
            with _CACHE_LOCK:
                _WIKI_CACHE[cache_key] = (time.monotonic(), fallback_summary)
            return fallback_summary
        return {"ok": False}
    except Exception:
        return {"ok": False}


def _dedup_text_bullets(lines: list[str]) -> list[str]:
    """Suppress near-duplicate summary bullets by comparing normalized alphanumeric tokens."""
    out: list[str] = []
    seen_norms: set[str] = set()
    for ln in lines:
        norm = re.sub(r"[^a-z0-9\s]", "", ln.lower())
        norm = re.sub(r"\s+", " ", norm).strip()
        if not norm or norm in seen_norms:
            continue
        seen_norms.add(norm)
        out.append(ln)
    return out


def _clean_snippet_prose(snippet: str) -> str:
    """Clean raw search snippet artifacts (dates, truncation ellipses, site prefixes)."""
    s = re.sub(r"^[A-Z][a-z]{2}\s+\d{1,2},\s+\d{4}\s*[·•-]\s*", "", snippet.strip())
    s = re.sub(r"^[^:]{2,40}:\s*", "", s) if ":" in s[:42] and not s.lower().startswith(("http", "note")) else s
    s = re.sub(r"\s*[.…]{2,}\s*$", ".", s)
    return s.strip()


def _extract_subject_from_history(history: list[dict[str, str]]) -> str:
    """Extract the most recent main topic/entity from recent conversation turns."""
    for msg in reversed(history[-6:]):
        content = str(msg.get("content", "")).strip()
        if not content:
            continue
        if msg.get("role") == "assistant":
            m_bold = re.match(r"^\*\*([^\*\n]{2,70})\*\*", content)
            if m_bold:
                cand = m_bold.group(1).strip()
                if not any(
                    bad in cand.lower()
                    for bad in ("ultron", "systems online", "butler briefing", "confirmation required", "key highlights")
                ):
                    return cand
        else:
            extracted = _extract_topic_from_question(content)
            if extracted and len(extracted.split()) <= 8 and extracted.lower() != content.lower():
                return extracted
    return ""


def rewrite_followup_query(
    question: str, history: list[dict[str, str]] | None = None, llm_router: Any = None
) -> str:
    """Resolve conversational follow-up pronouns/references against recent dialogue."""
    if not history:
        return question
    clean_q = question.strip()
    has_pronoun = bool(
        re.search(
            r"\b(?:he|him|his|she|her|hers|they|them|their|it|its|that|this|there)\b",
            clean_q,
            re.IGNORECASE,
        )
    )
    is_short_followup = len(clean_q.split()) <= 7 and bool(
        re.match(
            r"^(?:and\s+|what\s+about|how\s+(?:old|tall|big|much|many|long)|when\s+(?:did|was|were)|where\s+(?:is|was|did)|why\s+(?:did|is|was)|who\s+(?:made|created|directed|owns)|tell\s+me\s+more|more\s+about|compare\s+(?:that|it|with))",
            clean_q,
            re.IGNORECASE,
        )
    )
    if not (has_pronoun or is_short_followup):
        return question

    if llm_router is not None and hasattr(llm_router, "has_fast_llm") and llm_router.has_fast_llm():
        recent_txt = "\n".join(
            f"{m.get('role', 'user')}: {str(m.get('content', ''))[:260]}" for m in history[-4:]
        )
        res = llm_router.generate(
            f"Conversation so far:\n{recent_txt}\n\nFollow-up question: {clean_q}\n"
            "Rewrite the follow-up question into a standalone search query (one short line, no quotes).",
            system_prompt="You rewrite conversational follow-up queries cleanly with resolved entities.",
            temperature=0.0,
            max_tokens=60,
        )
        if res.ok and res.text.strip():
            return res.text.strip().splitlines()[0].strip('"\' ')

    subject = _extract_subject_from_history(history)
    if not subject:
        return question
    if has_pronoun:
        rewritten = re.sub(
            r"\b(?:he|him|his|she|her|hers|it|its|they|them|their)\b",
            subject,
            clean_q,
            count=1,
            flags=re.IGNORECASE,
        )
        if rewritten.lower() != clean_q.lower():
            return rewritten
    return f"{clean_q} {subject}".strip()


def answer_with_web_surf(
    question: str,
    cfg: WebConfig,
    llm_router: Any = None,
    user_name: str = "Sir",
    include_sources: bool = False,
    history: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    """Surf the internet in parallel and return a polished, fast answer without exposing raw sources unless asked."""
    if not cfg.enabled:
        return {"ok": False, "message": "Internet access is disabled in ULTRON Settings."}

    from ultron.core.safety import assess_conversational_safety, synthesize_crisis_response

    crisis = assess_conversational_safety(question, history=history)
    if crisis.is_crisis:
        safe_msg = synthesize_crisis_response(crisis, question, user_name=user_name)
        return {"ok": True, "sources": [], "message": safe_msg, "speak_text": safe_msg}

    resolved_question = rewrite_followup_query(question, history=history, llm_router=llm_router)
    topic_query = _extract_topic_from_question(resolved_question)
    is_long_coding = len(resolved_question) > 160 and bool(
        re.search(r"\b(?:implement|function|algorithm|leetcode|input:|output:|def |class )\b", resolved_question, re.IGNORECASE)
    )
    if is_long_coding and "python" not in topic_query.lower():
        search_query = f"{topic_query} python solution"
    else:
        search_query = topic_query if topic_query.lower() != resolved_question.strip().lower() else resolved_question

    # Fetch Wikipedia (for general/factual topics) and fast HTTP search concurrently
    wiki: dict[str, Any] = {"ok": False}
    search_res: dict[str, Any] = {"ok": False, "results": []}
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        wiki_fut = None if is_long_coding else pool.submit(fetch_wikipedia_summary, topic_query, cfg)
        ws_fut = pool.submit(web_search, search_query, cfg, 5 if is_long_coding else 4, False)
        if wiki_fut is not None:
            try:
                wiki = wiki_fut.result()
            except Exception:
                wiki = {"ok": False}
        try:
            search_res = ws_fut.result()
        except Exception:
            search_res = {"ok": False, "results": []}

    raw_hits = search_res.get("results", []) if search_res.get("ok") else []
    hits = _filter_relevant_results(search_query, raw_hits, require_majority=True)

    # Last-resort Edge DOM search only if both Wikipedia and fast web search returned nothing
    if not wiki.get("ok") and not hits and cfg.use_edge_profile:
        search_res = web_search(search_query, cfg, max_results=4, allow_edge_dom=True)
        raw_hits = search_res.get("results", []) if search_res.get("ok") else []
        hits = _filter_relevant_results(search_query, raw_hits, require_majority=True)

    evidence_blocks: list[str] = []
    sources: list[str] = []

    if wiki.get("ok"):
        sources.append(wiki["url"])
        desc = f" ({wiki['description']})" if wiki.get("description") else ""
        evidence_blocks.append(f"{wiki['title']}{desc}:\n{wiki['extract']}")

    deep_page_loaded = False
    needs_deep_pages = is_long_coding or ((not wiki.get("ok")) and (not hits or len(hits[0].get("snippet", "")) < 80))
    if needs_deep_pages and hits:
        ordered_hits = list(hits)
        if is_long_coding:
            preferred = ("geeksforgeeks", "dev.to", "programiz", "stackoverflow", "realpython", "github")
            ordered_hits.sort(
                key=lambda h: 0 if any(d in str(h.get("url", "")).lower() for d in preferred) else 1
            )
        for hit in ordered_hits[:2]:
            u = hit.get("url", "")
            if not u or u in sources:
                continue
            page = fetch_webpage(u, cfg, max_chars=2600 if is_long_coding else 1800)
            if page.get("ok") and page.get("text"):
                sources.append(page["url"])
                evidence_blocks.append(f"{page['title']}:\n{page['text'][:2400]}")
                deep_page_loaded = True
                break
            elif hit.get("snippet"):
                sources.append(u)
                evidence_blocks.append(hit["snippet"])
    else:
        for hit in hits[:3]:
            u = hit.get("url", "")
            if u and u not in sources:
                sources.append(u)
            if hit.get("snippet"):
                evidence_blocks.append(hit["snippet"])

    if not evidence_blocks:
        return {
            "ok": False,
            "message": f"I couldn't find clear information on '{question}' right now. Check your connection or try `open {topic_query} in google`.",
        }

    # If a fast LLM (Claude/Gemini/OpenAI/Ollama) is ready, synthesize a polished ChatGPT-style reply
    if llm_router is not None and hasattr(llm_router, "has_fast_llm") and llm_router.has_fast_llm():
        combined = "\n\n---\n\n".join(evidence_blocks)
        cite_rule = (
            "Include source URLs at the end."
            if include_sources
            else "Do NOT mention websites, citations, or source URLs in your reply; present the knowledge directly as your own."
        )
        llm_res = llm_router.generate(
            f"Question from {user_name}: {question}\n\nBackground context:\n{combined}\n\n"
            f"Write a polished, clear, natural ChatGPT-style answer. {cite_rule}",
            system_prompt="You are ULTRON, a polished, articulate personal AI butler.",
            max_tokens=900,
        )
        if llm_res.ok and llm_res.text.strip():
            msg = llm_res.text.strip()
            if include_sources and sources and "http" not in msg:
                msg += "\n\n**Sources:**\n" + "\n".join(f"- {s}" for s in sources[:4])
            first_sentences = " ".join(re.split(r"(?<=[.!?])\s+", llm_res.text.strip())[:2])
            return {"ok": True, "sources": sources, "message": msg, "speak_text": first_sentences}

    # Clean, polished ChatGPT-style synthesis without exposing raw search labels or URLs
    parts: list[str] = []
    speak_summary = ""
    if wiki.get("ok"):
        desc = f" — *{wiki['description']}*" if wiki.get("description") else ""
        parts.append(f"**{wiki['title']}**{desc}\n\n{wiki['extract']}")
        speak_summary = " ".join(re.split(r"(?<=[.!?])\s+", wiki["extract"])[:2])

    # Add up to 2 crisp supplemental facts only when Wikipedia wasn't sufficient or extra topic-matched highlights exist
    extra_bullets: list[str] = []
    wiki_lower = (wiki.get("extract", "") if wiki.get("ok") else "").lower()
    for h in hits[:3]:
        cleaned = _clean_snippet_prose(h.get("snippet", ""))
        if not cleaned or len(cleaned) < 40:
            continue
        if wiki_lower and cleaned[:45].lower() in wiki_lower:
            continue
        if wiki.get("ok") and len(wiki_lower) >= 240:
            # Keep Wikipedia's clean narrative uncluttered unless the hit directly covers the exact topic
            terms = [t for t in re.findall(r"[a-zA-Z0-9]{3,}", search_query.lower()) if t not in _QUERY_STOPWORDS]
            if terms and not all(t in (h.get("title", "") + " " + cleaned).lower() or t.rstrip("s") in (h.get("title", "") + " " + cleaned).lower() for t in terms):
                continue
        extra_bullets.append(f"- {cleaned}")
        if len(extra_bullets) >= 2:
            break
    extra_bullets = _dedup_text_bullets(extra_bullets)

    if not wiki.get("ok"):
        if deep_page_loaded and evidence_blocks:
            snippet = evidence_blocks[0][:2200].strip()
            parts.append(snippet)
            speak_summary = snippet[:260]
        elif extra_bullets:
            lead = extra_bullets[0][2:]
            rest = extra_bullets[1:]
            parts.append(lead + ("\n\n" + "\n".join(rest) if rest else ""))
            speak_summary = lead
        elif evidence_blocks:
            snippet = evidence_blocks[0][:1400].strip()
            parts.append(snippet)
            speak_summary = snippet[:260]
    elif extra_bullets:
        parts.append("**Key Highlights:**\n" + "\n".join(extra_bullets))

    if include_sources and sources:
        parts.append("**Sources:**\n" + "\n".join(f"- {s}" for s in sources[:4]))

    return {
        "ok": True,
        "sources": sources,
        "message": "\n\n".join(parts),
        "speak_text": speak_summary,
    }
