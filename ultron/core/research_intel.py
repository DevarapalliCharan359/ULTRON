"""Advanced Research Intelligence: Conflict Analysis, Academic Classification, YouTube Transcripts,
Persistent Website Monitoring, and Multi-Stage Research Tracking.

Reuses `ultron.db` (`research_projects`, `monitored_websites`) and respects `web_agent.validate_url`
SSRF protection and website access rules. Never fabricates citations or academic papers, and clearly
distinguishes transcript analysis from visual video analysis.
"""

from __future__ import annotations

import difflib
import hashlib
import html
import json
import re
import sqlite3
import urllib.parse
import uuid
import xml.etree.ElementTree as ET
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

import requests
from bs4 import BeautifulSoup

from ultron.config import WebConfig
from ultron.skills import web_agent


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


_PREPRINT_DOMAINS = ("arxiv.org", "biorxiv.org", "medrxiv.org", "ssrn.com", "chemrxiv.org")
_PEER_REVIEWED_DOMAINS = (
    "nature.com", "science.org", "ieee.org", "ieeexplore.ieee.org", "acm.org", "dl.acm.org",
    "pubmed.ncbi.nlm.nih.gov", "springer.com", "sciencedirect.com", "cell.com", "thelancet.com",
    "nejm.org", "plos.org", "academic.oup.com",
)
_NEG_MARKERS = re.compile(r"\b(?:not|no|never|false|incorrect|deprecated|removed|unsupported|fails?|cannot|doesn'?t|isn'?t)\b", re.IGNORECASE)
_NUM_UNIT_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*(%|gb|mb|tb|ms|s|ghz|mhz|fps|w|dollars?|\$|v\d+|\.\d+)?\b", re.IGNORECASE)
_YEAR_RE = re.compile(r"\b(19\d{2}|20[0-3]\d)\b")


def classify_academic_source(url: str, title: str = "", snippet: str = "") -> dict[str, Any]:
    """Distinguish peer-reviewed publications from preprints and preserve bibliographic hints."""
    host = (urllib.parse.urlparse(url or "").hostname or "").lower().lstrip("www.")
    year_match = _YEAR_RE.search(f"{title} {snippet} {url}")
    pub_year = year_match.group(1) if year_match else ""
    if any(host == d or host.endswith("." + d) for d in _PREPRINT_DOMAINS):
        pub_type = "preprint"
        note = "Preprint server (may not yet be peer-reviewed)."
    elif any(host == d or host.endswith("." + d) for d in _PEER_REVIEWED_DOMAINS) or "doi.org" in host:
        pub_type = "peer_reviewed"
        note = "Journal/publisher venue typically peer-reviewed; verify specific article status."
    else:
        pub_type = "non_academic_or_unknown"
        note = "Not identified as a known peer-reviewed or preprint repository."
    return {
        "domain": host,
        "publication_type": pub_type,
        "publication_year": pub_year,
        "note": note,
    }


def analyze_research_conflicts(sources: list[dict[str, Any]]) -> dict[str, Any]:
    """Detect disagreements across sources by comparing numeric claims, polarity, authority, and dates."""
    if len(sources) < 2:
        return {"has_conflicts": False, "conflicts": [], "summary": "Fewer than 2 sources; no cross-source conflict check possible."}

    conflicts: list[dict[str, Any]] = []
    # Pairwise lightweight claim checks on polarity and headline numeric disagreement
    for i in range(len(sources)):
        for j in range(i + 1, len(sources)):
            a, b = sources[i], sources[j]
            ta = f"{a.get('title', '')} {a.get('snippet', '')}"
            tb = f"{b.get('title', '')} {b.get('snippet', '')}"
            words_a = {w for w in re.findall(r"[a-z]{4,}", ta.lower())}
            words_b = {w for w in re.findall(r"[a-z]{4,}", tb.lower())}
            overlap = words_a & words_b
            if len(overlap) < 2:
                continue

            neg_a = bool(_NEG_MARKERS.search(ta))
            neg_b = bool(_NEG_MARKERS.search(tb))
            rel_a = float(a.get("reliability") or 0.5)
            rel_b = float(b.get("reliability") or 0.5)
            date_a = str(a.get("published_at") or a.get("date") or "")
            date_b = str(b.get("published_at") or b.get("date") or "")

            if neg_a != neg_b:
                favored = "a" if rel_a > rel_b + 0.1 else ("b" if rel_b > rel_a + 0.1 else "unresolved")
                if favored == "unresolved" and date_a and date_b and date_a != date_b:
                    favored = "a" if date_a > date_b else "b"
                conflicts.append({
                    "kind": "polarity_conflict",
                    "topic_overlap": sorted(overlap)[:6],
                    "source_a": str(a.get("url") or a.get("title") or f"source_{i+1}"),
                    "source_b": str(b.get("url") or b.get("title") or f"source_{j+1}"),
                    "reliability_a": rel_a,
                    "reliability_b": rel_b,
                    "date_a": date_a,
                    "date_b": date_b,
                    "favored": favored,
                    "reason": "One source uses negation/deprecation phrasing on shared terms while the other asserts the claim.",
                })
                continue

            nums_a = {f"{m.group(1)}{m.group(2).lower()}" for m in _NUM_UNIT_RE.finditer(ta) if m.group(2)}
            nums_b = {f"{m.group(1)}{m.group(2).lower()}" for m in _NUM_UNIT_RE.finditer(tb) if m.group(2)}
            if nums_a and nums_b and not (nums_a & nums_b):
                # Only flag when same unit appears with differing numbers
                units_a = {re.sub(r"[\d.]", "", n): n for n in nums_a}
                units_b = {re.sub(r"[\d.]", "", n): n for n in nums_b}
                shared_units = set(units_a) & set(units_b)
                for u in sorted(shared_units):
                    if u and units_a[u] != units_b[u]:
                        conflicts.append({
                            "kind": "numeric_disagreement",
                            "unit": u,
                            "value_a": units_a[u],
                            "value_b": units_b[u],
                            "source_a": str(a.get("url") or a.get("title") or f"source_{i+1}"),
                            "source_b": str(b.get("url") or b.get("title") or f"source_{j+1}"),
                            "date_a": date_a,
                            "date_b": date_b,
                            "favored": "a" if rel_a > rel_b + 0.1 else ("b" if rel_b > rel_a + 0.1 else "unresolved"),
                            "reason": f"Conflicting measurements for unit '{u}': {units_a[u]} vs {units_b[u]}.",
                        })
                        break

    return {
        "has_conflicts": len(conflicts) > 0,
        "conflicts": conflicts,
        "summary": (
            f"Detected {len(conflicts)} potential cross-source conflict(s); compare dates and authority before concluding."
            if conflicts
            else "No obvious contradictions detected across retrieved sources."
        ),
    }


def extract_youtube_video_id(url_or_id: str) -> str:
    """Extract a canonical 11-character YouTube video ID from a URL or raw ID."""
    raw = (url_or_id or "").strip()
    if re.fullmatch(r"[A-Za-z0-9_-]{11}", raw):
        return raw
    parsed = urllib.parse.urlparse(raw)
    host = (parsed.hostname or "").lower().lstrip("www.")
    if host in {"youtu.be"}:
        cand = parsed.path.strip("/").split("/")[0]
        if re.fullmatch(r"[A-Za-z0-9_-]{11}", cand):
            return cand
    if "youtube.com" in host or "youtube-nocookie.com" in host:
        qs = urllib.parse.parse_qs(parsed.query)
        if qs.get("v") and re.fullmatch(r"[A-Za-z0-9_-]{11}", qs["v"][0]):
            return qs["v"][0]
        m = re.search(r"/(?:embed|shorts|live)/([A-Za-z0-9_-]{11})", parsed.path)
        if m:
            return m.group(1)
    return ""


def parse_youtube_caption_xml(xml_text: str) -> list[dict[str, Any]]:
    """Parse standard YouTube timedtext XML caption tracks into timestamped segments."""
    segments: list[dict[str, Any]] = []
    if not (xml_text or "").strip():
        return segments
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return segments
    for elem in root.findall(".//text"):
        start_s = float(elem.attrib.get("start") or 0.0)
        dur_s = float(elem.attrib.get("dur") or 0.0)
        txt = html.unescape("".join(elem.itertext())).replace("\n", " ").strip()
        if txt:
            segments.append({"start_sec": round(start_s, 2), "dur_sec": round(dur_s, 2), "text": txt})
    return segments


def fetch_youtube_transcript(
    url_or_id: str,
    web_config: WebConfig,
    *,
    timeout: float = 10.0,
    events: Any = None,
) -> dict[str, Any]:
    """Fetch public YouTube captions (strictly labeled as transcript analysis, NOT visual video analysis)."""
    vid = extract_youtube_video_id(url_or_id)
    if not vid:
        return {"ok": False, "error": "Invalid YouTube URL or video ID."}
    if not web_config.enabled:
        return {"ok": False, "error": "Web access is disabled in WebConfig."}
    watch_url = f"https://www.youtube.com/watch?v={vid}"
    ok, safe_url, err = web_agent.validate_url(watch_url, web_config)
    if not ok:
        return {"ok": False, "error": err}
    prev_ev = "idle"
    if events is not None:
        last_ev = str((getattr(events, "last_event", None) or {}).get("event") or "idle")
        prev_ev = "thinking" if last_ev == "thinking" else "idle"
        events.emit("researching", source="research_intel", payload={"query": watch_url, "mode": "youtube", "stage": "youtube_transcript"})
    try:
        resp = requests.get(safe_url, headers=web_agent.DEFAULT_HEADERS, timeout=timeout)
        resp.raise_for_status()
        m = re.search(r'"captionTracks"\s*:\s*(\[.*?\])', resp.text)
        if not m:
            return {"ok": False, "video_id": vid, "error": "No public caption tracks found on this YouTube page."}
        tracks = json.loads(m.group(1))
        if not tracks:
            return {"ok": False, "video_id": vid, "error": "Caption track list was empty."}
        # Prefer English captions when available
        chosen = next((t for t in tracks if str(t.get("languageCode", "")).startswith("en")), tracks[0])
        cap_url = str(chosen.get("baseUrl") or "").replace("\\u0026", "&")
        ok2, safe_cap, err2 = web_agent.validate_url(cap_url, web_config)
        if not ok2:
            return {"ok": False, "error": err2}
        cap_resp = requests.get(safe_cap, headers=web_agent.DEFAULT_HEADERS, timeout=timeout)
        cap_resp.raise_for_status()
        segments = parse_youtube_caption_xml(cap_resp.text)
        if not segments:
            return {"ok": False, "video_id": vid, "error": "Caption track could not be parsed or was empty."}
        full_text = " ".join(s["text"] for s in segments)
        return {
            "ok": True,
            "analysis_mode": "transcript_only",
            "note": "Based strictly on caption transcript text (visual frames/audio tone were not analyzed).",
            "video_id": vid,
            "url": watch_url,
            "language": str(chosen.get("languageCode") or "unknown"),
            "segments": segments,
            "transcript": full_text,
        }
    except Exception as exc:
        return {"ok": False, "video_id": vid, "error": f"YouTube transcript retrieval failed: {exc}"}
    finally:
        if events is not None:
            events.emit(prev_ev, source="research_intel", payload={"query": watch_url, "mode": "youtube", "stage": "done"})


class WebsiteMonitor:
    """Persistent website change monitor respecting SSRF guards, rate limits, pause/resume, and delete."""

    def __init__(self, db_path: str | Path, web_config: WebConfig, events: Any = None) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.web_config = web_config
        self.events = events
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
                CREATE TABLE IF NOT EXISTS monitored_websites (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    label TEXT NOT NULL,
                    url TEXT UNIQUE NOT NULL,
                    interval_sec INTEGER DEFAULT 3600,
                    paused INTEGER DEFAULT 0,
                    last_hash TEXT DEFAULT '',
                    last_snapshot TEXT DEFAULT '',
                    last_diff TEXT DEFAULT '',
                    last_checked_at TEXT DEFAULT '',
                    created_at TEXT NOT NULL
                );
                """
            )

    def add_site(self, url: str, *, label: str = "", interval_sec: int = 3600) -> dict[str, Any]:
        ok, safe_url, err = web_agent.validate_url(url, self.web_config)
        if not ok:
            return {"ok": False, "error": err}
        now = _utc_now()
        with self._connect() as conn:
            existing = conn.execute("SELECT * FROM monitored_websites WHERE url=?", (safe_url,)).fetchone()
            if existing:
                return {"ok": True, "duplicate": True, "site": dict(existing)}
            cur = conn.execute(
                "INSERT INTO monitored_websites(label, url, interval_sec, paused, created_at) VALUES (?, ?, ?, 0, ?)",
                ((label or urllib.parse.urlparse(safe_url).hostname or safe_url)[:100], safe_url, max(300, int(interval_sec)), now),
            )
            row = conn.execute("SELECT * FROM monitored_websites WHERE id=?", (cur.lastrowid,)).fetchone()
        return {"ok": True, "site": dict(row)}

    def list_sites(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT id, label, url, interval_sec, paused, last_hash, last_diff, last_checked_at, created_at FROM monitored_websites ORDER BY id DESC").fetchall()
        return [dict(r) for r in rows]

    def set_paused(self, site_id: int, paused: bool) -> dict[str, Any]:
        with self._connect() as conn:
            cur = conn.execute("UPDATE monitored_websites SET paused=? WHERE id=?", (1 if paused else 0, int(site_id)))
        return {"ok": cur.rowcount > 0, "id": int(site_id), "paused": bool(paused)}

    def delete_site(self, site_id: int) -> dict[str, Any]:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM monitored_websites WHERE id=?", (int(site_id),))
        return {"ok": cur.rowcount > 0, "deleted_id": int(site_id)}

    def evaluate_snapshot(self, site_id: int, new_text: str) -> dict[str, Any]:
        """Compare a fetched page snapshot against stored state using SHA-256 + unified diff."""
        clean = "\n".join(
            re.sub(r"[ \t]+", " ", ln.strip())
            for ln in (new_text or "").splitlines()
            if ln.strip()
        )[:40000]
        new_hash = hashlib.sha256(clean.encode("utf-8")).hexdigest()
        now = _utc_now()
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM monitored_websites WHERE id=?", (int(site_id),)).fetchone()
            if not row:
                return {"ok": False, "error": f"Site #{site_id} not found."}
            old_hash = str(row["last_hash"] or "")
            old_snap = str(row["last_snapshot"] or "")
            if not old_hash:
                diff_txt = "Initial baseline snapshot captured."
                changed = False
            elif old_hash == new_hash:
                diff_txt = "No change detected."
                changed = False
            else:
                changed = True
                diff_lines = list(difflib.unified_diff(old_snap.splitlines(), clean.splitlines(), fromfile="previous", tofile="current", lineterm="", n=1))
                diff_txt = "\n".join(diff_lines[:60]) or "Content hash changed."
            conn.execute(
                "UPDATE monitored_websites SET last_hash=?, last_snapshot=?, last_diff=?, last_checked_at=? WHERE id=?",
                (new_hash, clean, diff_txt, now, int(site_id)),
            )
        return {"ok": True, "id": int(site_id), "changed": changed, "hash": new_hash, "diff": diff_txt, "checked_at": now}

    def check_site(self, site_id: int, *, timeout: float = 10.0) -> dict[str, Any]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM monitored_websites WHERE id=?", (int(site_id),)).fetchone()
        if not row:
            return {"ok": False, "error": f"Site #{site_id} not found."}
        if int(row["paused"]):
            return {"ok": False, "paused": True, "error": f"Site #{site_id} is paused."}
        ok, safe_url, err = web_agent.validate_url(str(row["url"]), self.web_config)
        if not ok:
            return {"ok": False, "error": err}
        prev_ev = "idle"
        if self.events is not None:
            last_ev = str((getattr(self.events, "last_event", None) or {}).get("event") or "idle")
            prev_ev = "thinking" if last_ev == "thinking" else "idle"
            self.events.emit("researching", source="research_intel", payload={"query": safe_url, "mode": "monitor", "stage": "website_check"})
        try:
            resp = requests.get(safe_url, headers=web_agent.DEFAULT_HEADERS, timeout=timeout)
            resp.raise_for_status()
            soup = BeautifulSoup(resp.text, "html.parser")
            for bad in soup(["script", "style", "noscript"]):
                bad.decompose()
            text = soup.get_text("\n", strip=True)
            return self.evaluate_snapshot(site_id, text)
        except Exception as exc:
            return {"ok": False, "error": f"Check failed: {exc}"}
        finally:
            if self.events is not None:
                self.events.emit(prev_ev, source="research_intel", payload={"query": safe_url, "mode": "monitor", "stage": "done"})


class ResearchTracker:
    """Persists multi-stage research objectives, queries, verified sources, findings, and Markdown reports."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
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
                CREATE TABLE IF NOT EXISTS research_projects (
                    research_id TEXT PRIMARY KEY,
                    objective TEXT NOT NULL,
                    status TEXT DEFAULT 'active',
                    queries_json TEXT DEFAULT '[]',
                    sources_json TEXT DEFAULT '[]',
                    findings_json TEXT DEFAULT '[]',
                    conclusions TEXT DEFAULT '',
                    unresolved_json TEXT DEFAULT '[]',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """
            )

    @staticmethod
    def _row_to_dict(r: sqlite3.Row) -> dict[str, Any]:
        return {
            "research_id": str(r["research_id"]),
            "objective": str(r["objective"]),
            "status": str(r["status"]),
            "queries": json.loads(r["queries_json"] or "[]"),
            "sources": json.loads(r["sources_json"] or "[]"),
            "findings": json.loads(r["findings_json"] or "[]"),
            "conclusions": str(r["conclusions"]),
            "unresolved": json.loads(r["unresolved_json"] or "[]"),
            "created_at": str(r["created_at"]),
            "updated_at": str(r["updated_at"]),
        }

    def create_research(self, objective: str, *, research_id: str = "") -> dict[str, Any]:
        rid = research_id.strip() or f"res_{uuid.uuid4().hex[:8]}"
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO research_projects(research_id, objective, status, created_at, updated_at) VALUES (?, ?, 'active', ?, ?)",
                (rid, objective.strip(), now, now),
            )
        return self.get_research(rid) or {}

    def get_research(self, research_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM research_projects WHERE research_id=?", (research_id,)).fetchone()
        return self._row_to_dict(row) if row else None

    def list_research(self, *, limit: int = 30) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM research_projects ORDER BY updated_at DESC LIMIT ?", (int(limit),)).fetchall()
        return [self._row_to_dict(r) for r in rows]

    def append_progress(
        self,
        research_id: str,
        *,
        queries: list[str] | None = None,
        sources: list[dict[str, Any]] | None = None,
        findings: list[str] | None = None,
        unresolved: list[str] | None = None,
        conclusions: str | None = None,
        status: str | None = None,
    ) -> dict[str, Any]:
        rec = self.get_research(research_id)
        if not rec:
            return {"ok": False, "error": f"Research '{research_id}' not found."}
        q_list = list(dict.fromkeys([*rec["queries"], *(queries or [])]))
        existing_urls = {str(s.get("url") or "") for s in rec["sources"] if isinstance(s, dict)}
        s_list = list(rec["sources"])
        for s in sources or []:
            u = str(s.get("url") or "")
            if u and u in existing_urls:
                continue
            if u:
                existing_urls.add(u)
            s_list.append({**s, "researched_at": s.get("researched_at") or _utc_now()})
        f_list = [*rec["findings"], *(findings or [])]
        u_list = list(dict.fromkeys([*rec["unresolved"], *(unresolved or [])]))
        new_conc = conclusions if conclusions is not None else rec["conclusions"]
        new_stat = status if status is not None else rec["status"]
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE research_projects SET status=?, queries_json=?, sources_json=?, findings_json=?,
                    conclusions=?, unresolved_json=?, updated_at=? WHERE research_id=?
                """,
                (new_stat, json.dumps(q_list, ensure_ascii=False), json.dumps(s_list, ensure_ascii=False),
                 json.dumps(f_list, ensure_ascii=False), new_conc, json.dumps(u_list, ensure_ascii=False), _utc_now(), research_id),
            )
        return {"ok": True, "research": self.get_research(research_id)}

    def render_report(self, research_id: str) -> str:
        rec = self.get_research(research_id)
        if not rec:
            return f"Research `{research_id}` not found."
        lines = [
            f"# Research Report: {rec['objective']}",
            f"*ID: `{rec['research_id']}` · Status: `{rec['status']}` · Updated: `{rec['updated_at']}`*",
            "",
        ]
        if rec["findings"]:
            lines.append("## Findings")
            for f in rec["findings"]:
                lines.append(f"- {f}")
            lines.append("")
        if rec["conclusions"]:
            lines.append("## Conclusions")
            lines.append(rec["conclusions"])
            lines.append("")
        if rec["unresolved"]:
            lines.append("## Unresolved Questions")
            for u in rec["unresolved"]:
                lines.append(f"- {u}")
            lines.append("")
        if rec["sources"]:
            lines.append("## Verified Sources")
            for idx, s in enumerate(rec["sources"], 1):
                title = s.get("title") or s.get("url") or f"Source {idx}"
                url = s.get("url") or ""
                pub = s.get("published_at") or s.get("publication_year") or "date unknown"
                res_dt = s.get("researched_at") or ""
                lines.append(f"- [{idx}] [{title}]({url}) *(published: {pub}; retrieved: {res_dt})*")
        return "\n".join(lines).strip()
