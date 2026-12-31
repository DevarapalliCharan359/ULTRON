"""Persistent Knowledge Graph, Personal Knowledge Graph, and Contradiction Detection for ULTRON.

Reuses the existing ButlerMemory SQLite database (`ultron.db`) with three additive tables:
- `kg_entities`
- `kg_relations`
- `kg_contradictions`

Zero external graph DB required (ideal for 16 GB RAM Windows laptops). Never silently
overwrites conflicting claims: conflicting triples are preserved and recorded in
`kg_contradictions` with source reliability and timestamp comparisons.
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections import deque
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from ultron.core.provider_verify import sanitize_log_text
from ultron.core.subconscious import _looks_like_secret


def _has_secret(text: str) -> bool:
    raw = (text or "").strip()
    if not raw:
        return False
    if _looks_like_secret(raw):
        return True
    return "[REDACTED]" in sanitize_log_text(raw, max_len=max(360, len(raw) + 16))


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def _norm_key(text: str) -> str:
    s = re.sub(r"\s+", " ", (text or "").strip().lower())
    return s.strip(" .,:;!?\"'`")


# Predicates where two distinct objects for the same subject represent a potential conflict
_FUNCTIONAL_PREDICATES = frozenset({
    "version", "default_model", "primary_provider", "language", "created_by",
    "author", "owner", "path", "branch", "status", "location", "born_in",
    "ceo", "capital", "os", "ram", "cpu", "gpu", "port", "deadline",
})

_OPPOSITE_PREDICATES: dict[str, str] = {
    "uses": "does_not_use",
    "does_not_use": "uses",
    "supports": "does_not_support",
    "does_not_support": "supports",
    "is_a": "is_not_a",
    "is_not_a": "is_a",
    "depends_on": "independent_of",
    "independent_of": "depends_on",
    "prefers": "dislikes",
    "dislikes": "prefers",
    "enables": "disables",
    "disables": "enables",
}

_SOURCE_RELIABILITY: dict[str, float] = {
    "user_correction": 0.98,
    "verified_deterministic": 0.99,
    "official_docs": 0.95,
    "academic": 0.92,
    "project_file": 0.94,
    "git": 0.95,
    "user_taught": 0.85,
    "document": 0.82,
    "research": 0.80,
    "conversation": 0.65,
    "inferred": 0.55,
    "manual": 0.80,
}

# Deterministic triple extraction patterns (subject, predicate, object)
_TRIPLE_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^\s*([A-Za-z0-9_.\-+/# ]{2,48}?)\s*(?:->|→)\s*([A-Za-z0-9_.\-+/# ]{2,64})\s*$"), "relates_to"),
    (re.compile(r"\b([A-Z][A-Za-z0-9_.\-+]{1,32}(?:\s+[A-Z][A-Za-z0-9_.\-+]{1,24})?)\s+does\s+not\s+support\s+([A-Za-z0-9_.\-+/# ]{2,40})", re.IGNORECASE), "does_not_support"),
    (re.compile(r"\b([A-Z][A-Za-z0-9_.\-+]{1,32}(?:\s+[A-Z][A-Za-z0-9_.\-+]{1,24})?)\s+supports?\s+([A-Za-z0-9_.\-+/# ]{2,40})", re.IGNORECASE), "supports"),
    (re.compile(r"\b([A-Z][A-Za-z0-9_.\-+]{1,32}(?:\s+[A-Z][A-Za-z0-9_.\-+]{1,24})?)\s+does\s+not\s+use\s+([A-Za-z0-9_.\-+/# ]{2,40})", re.IGNORECASE), "does_not_use"),
    (re.compile(r"\b([A-Z][A-Za-z0-9_.\-+]{1,32}(?:\s+[A-Z][A-Za-z0-9_.\-+]{1,24})?)\s+uses?\s+([A-Za-z0-9_.\-+/# ]{2,40})", re.IGNORECASE), "uses"),
    (re.compile(r"\b([A-Z][A-Za-z0-9_.\-+]{1,32}(?:\s+[A-Z][A-Za-z0-9_.\-+]{1,24})?)\s+depends\s+on\s+([A-Za-z0-9_.\-+/# ]{2,40})", re.IGNORECASE), "depends_on"),
    (re.compile(r"\b([A-Z][A-Za-z0-9_.\-+]{1,32}(?:\s+[A-Z][A-Za-z0-9_.\-+]{1,24})?)\s+is\s+not\s+(?:a|an)\s+([A-Za-z0-9_.\-+/# ]{2,40})", re.IGNORECASE), "is_not_a"),
    (re.compile(r"\b([A-Z][A-Za-z0-9_.\-+]{1,32}(?:\s+[A-Z][A-Za-z0-9_.\-+]{1,24})?)\s+is\s+(?:a|an)\s+([A-Za-z0-9_.\-+/# ]{2,48})", re.IGNORECASE), "is_a"),
    (re.compile(r"\b([A-Z][A-Za-z0-9_.\-+]{1,32}(?:\s+[A-Z][A-Za-z0-9_.\-+]{1,24})?)\s+(?:is\s+)?(?:a\s+)?branch\s+of\s+([A-Za-z0-9_.\-+/# ]{2,40})", re.IGNORECASE), "branch_of"),
    (re.compile(r"\b([A-Z][A-Za-z0-9_.\-+]{1,32}(?:\s+[A-Z][A-Za-z0-9_.\-+]{1,24})?)\s+(?:runs?\s+on|built\s+(?:with|on))\s+([A-Za-z0-9_.\-+/# ]{2,40})", re.IGNORECASE), "runs_on"),
    (re.compile(r"\b([A-Z][A-Za-z0-9_.\-+]{1,32}(?:\s+[A-Z][A-Za-z0-9_.\-+]{1,24})?)\s+(?:was\s+)?created\s+by\s+([A-Za-z0-9_.\-+/# ]{2,40})", re.IGNORECASE), "created_by"),
    (re.compile(r"\b(?:I|User)\s+prefers?\s+([A-Za-z0-9_.\-+/# ]{2,40})", re.IGNORECASE), "user_prefers"),
)

_ENTITY_STOP = frozenset({"the", "this", "that", "it", "they", "we", "you", "there", "here", "what", "which", "who"})


def extract_triples_deterministic(text: str) -> list[dict[str, str]]:
    """Extract structured (subject, predicate, object) triples without extra LLM latency."""
    results: list[dict[str, str]] = []
    seen: set[tuple[str, str, str]] = set()
    for line in re.split(r"[\n.;!?]+", text or ""):
        chunk = line.strip()
        if len(chunk) < 5:
            continue
        for pat, pred in _TRIPLE_PATTERNS:
            for m in pat.finditer(chunk):
                if pred == "user_prefers":
                    subj = "User"
                    obj = m.group(1).strip(" .,:;")
                    eff_pred = "prefers"
                else:
                    subj = m.group(1).strip(" .,:;")
                    obj = m.group(2).strip(" .,:;")
                    eff_pred = pred
                # Clean trailing conjunction fragments
                obj = re.split(r"\b(?:because|which|while|although|and\s+is|but)\b", obj, maxsplit=1, flags=re.IGNORECASE)[0].strip(" .,:;")
                if not subj or not obj:
                    continue
                if _norm_key(subj) in _ENTITY_STOP or _norm_key(obj) in _ENTITY_STOP:
                    continue
                if _norm_key(subj) == _norm_key(obj):
                    continue
                if len(subj) > 60 or len(obj) > 72:
                    continue
                key = (_norm_key(subj), eff_pred, _norm_key(obj))
                if key in seen:
                    continue
                seen.add(key)
                results.append({"subject": subj, "predicate": eff_pred, "object": obj})
    return results


class KnowledgeGraph:
    """SQLite-backed Persistent & Personal Knowledge Graph with contradiction tracking."""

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
                CREATE TABLE IF NOT EXISTS kg_entities (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    norm_name TEXT UNIQUE NOT NULL,
                    name TEXT NOT NULL,
                    entity_type TEXT DEFAULT 'concept',
                    scope TEXT DEFAULT 'general',
                    description TEXT DEFAULT '',
                    metadata_json TEXT DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_kg_entities_scope ON kg_entities(scope);
                CREATE TABLE IF NOT EXISTS kg_relations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    subject_id INTEGER NOT NULL,
                    predicate TEXT NOT NULL,
                    object_id INTEGER NOT NULL,
                    origin TEXT DEFAULT 'explicit',
                    scope TEXT DEFAULT 'general',
                    source_type TEXT DEFAULT 'manual',
                    source_ref TEXT DEFAULT '',
                    reliability REAL DEFAULT 0.80,
                    confidence REAL DEFAULT 0.80,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(subject_id, predicate, object_id, source_ref),
                    FOREIGN KEY(subject_id) REFERENCES kg_entities(id) ON DELETE CASCADE,
                    FOREIGN KEY(object_id) REFERENCES kg_entities(id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_kg_rel_subj ON kg_relations(subject_id);
                CREATE INDEX IF NOT EXISTS idx_kg_rel_obj ON kg_relations(object_id);
                CREATE INDEX IF NOT EXISTS idx_kg_rel_pred ON kg_relations(predicate);
                CREATE TABLE IF NOT EXISTS kg_contradictions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    subject_name TEXT NOT NULL,
                    predicate_a TEXT NOT NULL,
                    object_a TEXT NOT NULL,
                    relation_a_id INTEGER NOT NULL,
                    source_a TEXT DEFAULT '',
                    reliability_a REAL DEFAULT 0.5,
                    predicate_b TEXT NOT NULL,
                    object_b TEXT NOT NULL,
                    relation_b_id INTEGER NOT NULL,
                    source_b TEXT DEFAULT '',
                    reliability_b REAL DEFAULT 0.5,
                    reason TEXT NOT NULL,
                    status TEXT DEFAULT 'open',
                    resolution_note TEXT DEFAULT '',
                    created_at TEXT NOT NULL,
                    resolved_at TEXT DEFAULT ''
                );
                """
            )
            # Additive temporal migration (zero data loss on existing ultron.db files)
            cols = {str(r["name"]) for r in conn.execute("PRAGMA table_info(kg_relations)").fetchall()}
            if "valid_from" not in cols:
                conn.execute("ALTER TABLE kg_relations ADD COLUMN valid_from TEXT DEFAULT ''")
            if "valid_to" not in cols:
                conn.execute("ALTER TABLE kg_relations ADD COLUMN valid_to TEXT DEFAULT ''")
            if "superseded_by" not in cols:
                conn.execute("ALTER TABLE kg_relations ADD COLUMN superseded_by INTEGER DEFAULT 0")

    def upsert_entity(
        self,
        name: str,
        *,
        entity_type: str = "concept",
        scope: str = "general",
        description: str = "",
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Insert or update a knowledge graph entity."""
        clean = re.sub(r"\s+", " ", (name or "").strip())
        norm = _norm_key(clean)
        if not norm:
            raise ValueError("Entity name cannot be empty.")
        if _has_secret(clean) or _has_secret(description):
            raise ValueError("Refused to store potential credential/secret in knowledge graph.")
        now = _utc_now()
        meta_json = json.dumps(metadata or {}, ensure_ascii=False)
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM kg_entities WHERE norm_name = ?", (norm,)).fetchone()
            if row:
                new_desc = description.strip() or str(row["description"])
                new_type = entity_type if (entity_type and entity_type != "concept") else str(row["entity_type"])
                new_scope = scope if (scope and scope != "general") else str(row["scope"])
                conn.execute(
                    "UPDATE kg_entities SET entity_type=?, scope=?, description=?, metadata_json=?, updated_at=? WHERE id=?",
                    (new_type, new_scope, new_desc, meta_json if metadata else row["metadata_json"], now, row["id"]),
                )
                row = conn.execute("SELECT * FROM kg_entities WHERE id = ?", (row["id"],)).fetchone()
            else:
                cur = conn.execute(
                    """
                    INSERT INTO kg_entities(norm_name, name, entity_type, scope, description, metadata_json, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (norm, clean, entity_type or "concept", scope or "general", description.strip(), meta_json, now, now),
                )
                row = conn.execute("SELECT * FROM kg_entities WHERE id = ?", (cur.lastrowid,)).fetchone()
        return self._row_to_entity(row)

    @staticmethod
    def _row_to_entity(row: sqlite3.Row) -> dict[str, Any]:
        try:
            meta = json.loads(row["metadata_json"] or "{}")
        except Exception:
            meta = {}
        return {
            "id": int(row["id"]),
            "name": str(row["name"]),
            "norm_name": str(row["norm_name"]),
            "entity_type": str(row["entity_type"]),
            "scope": str(row["scope"]),
            "description": str(row["description"]),
            "metadata": meta,
            "created_at": str(row["created_at"]),
            "updated_at": str(row["updated_at"]),
        }

    def add_relation(
        self,
        subject: str,
        predicate: str,
        obj: str,
        *,
        subject_type: str = "concept",
        object_type: str = "concept",
        origin: str = "explicit",
        scope: str = "general",
        source_type: str = "manual",
        source_ref: str = "",
        reliability: float | None = None,
        confidence: float = 0.85,
        check_contradictions: bool = True,
    ) -> dict[str, Any]:
        """Add a directed edge `(subject, predicate, obj)` and record any conflicts without overwriting."""
        clean_pred = re.sub(r"[^a-z0-9_]+", "_", (predicate or "").strip().lower()).strip("_")
        if not clean_pred:
            return {"ok": False, "error": "Predicate cannot be empty."}
        if origin not in {"explicit", "inferred"}:
            origin = "explicit"
        try:
            s_ent = self.upsert_entity(subject, entity_type=subject_type, scope=scope)
            o_ent = self.upsert_entity(obj, entity_type=object_type, scope=scope)
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}

        rel_score = float(reliability) if reliability is not None else float(_SOURCE_RELIABILITY.get(source_type, 0.75))
        conf_score = max(0.0, min(1.0, float(confidence)))
        if origin == "inferred":
            conf_score = min(conf_score, 0.72)
        now = _utc_now()
        s_ref = (source_ref or source_type or "manual")[:240]

        conflicts_found: list[dict[str, Any]] = []
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT * FROM kg_relations WHERE subject_id=? AND predicate=? AND object_id=? AND source_ref=?",
                (s_ent["id"], clean_pred, o_ent["id"], s_ref),
            ).fetchone()
            if existing:
                conn.execute(
                    "UPDATE kg_relations SET reliability=?, confidence=?, origin=?, updated_at=? WHERE id=?",
                    (rel_score, conf_score, origin, now, existing["id"]),
                )
                rel_id = int(existing["id"])
                duplicate = True
            else:
                cur = conn.execute(
                    """
                    INSERT INTO kg_relations(subject_id, predicate, object_id, origin, scope, source_type, source_ref, reliability, confidence, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (s_ent["id"], clean_pred, o_ent["id"], origin, scope or "general", source_type, s_ref, rel_score, conf_score, now, now),
                )
                rel_id = int(cur.lastrowid)
                duplicate = False

            if check_contradictions and not duplicate:
                conflicts_found = self._detect_conflicts_for_edge(
                    conn,
                    rel_id=rel_id,
                    subject_id=s_ent["id"],
                    subject_name=s_ent["name"],
                    predicate=clean_pred,
                    object_id=o_ent["id"],
                    object_name=o_ent["name"],
                    source_ref=s_ref,
                    reliability=rel_score,
                    now=now,
                )

        return {
            "ok": True,
            "id": rel_id,
            "duplicate": duplicate,
            "subject": s_ent["name"],
            "predicate": clean_pred,
            "object": o_ent["name"],
            "origin": origin,
            "reliability": rel_score,
            "contradictions": conflicts_found,
        }

    def upsert_temporal_relation(
        self,
        subject: str,
        predicate: str,
        obj: str,
        *,
        subject_type: str = "concept",
        object_type: str = "concept",
        origin: str = "explicit",
        scope: str = "general",
        source_type: str = "user_taught",
        source_ref: str = "",
        confidence: float = 0.85,
    ) -> dict[str, Any]:
        """Insert a fact as currently valid, marking prior different active facts for (subject, predicate) historical."""
        clean_pred = re.sub(r"[^a-z0-9_]+", "_", (predicate or "").strip().lower()).strip("_")
        if not clean_pred:
            return {"ok": False, "error": "Predicate cannot be empty."}
        res = self.add_relation(
            subject,
            clean_pred,
            obj,
            subject_type=subject_type,
            object_type=object_type,
            origin=origin,
            scope=scope,
            source_type=source_type,
            source_ref=source_ref,
            confidence=confidence,
            check_contradictions=False,
        )
        if not res.get("ok"):
            return res
        now = _utc_now()
        new_id = int(res["id"])
        superseded_ids: list[int] = []
        with self._connect() as conn:
            row = conn.execute("SELECT subject_id, object_id, valid_from FROM kg_relations WHERE id=?", (new_id,)).fetchone()
            if row:
                if not str(row["valid_from"] or "").strip():
                    conn.execute("UPDATE kg_relations SET valid_from=?, valid_to='', superseded_by=0 WHERE id=?", (now, new_id))
                old_rows = conn.execute(
                    """
                    SELECT id FROM kg_relations
                    WHERE subject_id=? AND predicate=? AND id<>? AND COALESCE(valid_to, '') = '' AND object_id<>?
                    """,
                    (row["subject_id"], clean_pred, new_id, row["object_id"]),
                ).fetchall()
                for o in old_rows:
                    oid = int(o["id"])
                    conn.execute("UPDATE kg_relations SET valid_to=?, superseded_by=? WHERE id=?", (now, new_id, oid))
                    superseded_ids.append(oid)
        return {**res, "valid_from": now, "superseded_ids": superseded_ids}

    def relation_timeline(self, subject: str, predicate: str = "", *, limit: int = 30) -> list[dict[str, Any]]:
        """Return chronological active and historical relations for a subject (and optional predicate)."""
        norm_s = _norm_key(subject)
        if not norm_s:
            return []
        params: list[Any] = [norm_s]
        pred_sql = ""
        if (predicate or "").strip():
            pred_sql = " AND r.predicate = ?"
            params.append(re.sub(r"[^a-z0-9_]+", "_", predicate.strip().lower()).strip("_"))
        params.append(max(1, min(100, int(limit))))
        with self._connect() as conn:
            rows = conn.execute(
                f"""
                SELECT r.id, s.name AS subject, r.predicate, o.name AS object, r.source_type,
                       r.confidence, r.created_at, COALESCE(r.valid_from, '') AS valid_from,
                       COALESCE(r.valid_to, '') AS valid_to, COALESCE(r.superseded_by, 0) AS superseded_by
                FROM kg_relations r
                JOIN kg_entities s ON s.id = r.subject_id
                JOIN kg_entities o ON o.id = r.object_id
                WHERE s.norm_name = ?{pred_sql}
                ORDER BY r.id ASC
                LIMIT ?
                """,
                tuple(params),
            ).fetchall()
        return [
            {
                "id": int(r["id"]),
                "subject": str(r["subject"]),
                "predicate": str(r["predicate"]),
                "object": str(r["object"]),
                "source_type": str(r["source_type"]),
                "confidence": float(r["confidence"]),
                "valid_from": str(r["valid_from"] or r["created_at"]),
                "valid_to": str(r["valid_to"]),
                "superseded_by": int(r["superseded_by"] or 0),
                "active": not bool(str(r["valid_to"] or "").strip()),
            }
            for r in rows
        ]

    def consolidate_memory(self, memory: Any, *, min_confidence: float = 0.75, max_promote: int = 30) -> dict[str, Any]:
        """Idempotent 'sleep cycle' consolidating duplicate memories and promoting trusted facts to temporal KG.

        Never deletes raw conversation archives (`messages`), corrections, or pinned facts.
        """
        duplicates_merged = 0
        kg_promoted = 0
        secrets_skipped = 0
        mem_db = Path(getattr(memory, "db_path", self.db_path))

        # 1. Merge exact duplicate (kind, topic, normalized_fact) rows in subconscious_memories
        from contextlib import closing

        with closing(sqlite3.connect(str(mem_db), timeout=15.0)) as conn:
            conn.row_factory = sqlite3.Row
            tbl = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='subconscious_memories'"
            ).fetchone()
            if tbl:
                rows = [dict(r) for r in conn.execute("SELECT * FROM subconscious_memories ORDER BY COALESCE(pinned, 0) DESC, confidence DESC, id ASC").fetchall()]
                groups: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
                for row in rows:
                    key = (
                        str(row.get("kind") or "").strip().lower(),
                        str(row.get("topic") or "").strip().lower(),
                        re.sub(r"\s+", " ", str(row.get("fact") or "").strip().lower()),
                    )
                    if not key[2]:
                        continue
                    groups.setdefault(key, []).append(row)
                for items in groups.values():
                    if len(items) < 2:
                        continue
                    keep = items[0]
                    keep_id = int(keep["id"])
                    total_hits = sum(int(x.get("hits") or 0) for x in items)
                    any_pinned = 1 if any(int(x.get("pinned") or 0) for x in items) else 0
                    max_conf = max(float(x.get("confidence") or 0.0) for x in items)
                    conn.execute(
                        "UPDATE subconscious_memories SET hits=?, pinned=?, confidence=? WHERE id=?",
                        (total_hits, any_pinned, max_conf, keep_id),
                    )
                    for dup in items[1:]:
                        conn.execute("DELETE FROM subconscious_memories WHERE id=?", (int(dup["id"]),))
                        duplicates_merged += 1
                conn.commit()

                # 2. Promote high-confidence non-secret memories into temporal KG triples
                promote_rows = conn.execute(
                    "SELECT * FROM subconscious_memories WHERE confidence >= ? ORDER BY COALESCE(pinned, 0) DESC, confidence DESC LIMIT ?",
                    (float(min_confidence), max(1, int(max_promote))),
                ).fetchall()
                for pr in promote_rows:
                    fact = str(pr["fact"] or "").strip()
                    if not fact:
                        continue
                    if _has_secret(fact):
                        secrets_skipped += 1
                        continue
                    for tr in extract_triples_deterministic(fact):
                        tres = self.upsert_temporal_relation(
                            tr["subject"],
                            tr["predicate"],
                            tr["object"],
                            source_type="user_memory",
                            source_ref=f"subconscious:{pr['id']}",
                            confidence=float(pr["confidence"] or 0.8),
                        )
                        if tres.get("ok") and not tres.get("duplicate"):
                            kg_promoted += 1

        return {
            "ok": True,
            "duplicates_merged": duplicates_merged,
            "kg_promoted": kg_promoted,
            "secrets_skipped": secrets_skipped,
            "archive_deleted": 0,
        }

    def _detect_conflicts_for_edge(
        self,
        conn: sqlite3.Connection,
        *,
        rel_id: int,
        subject_id: int,
        subject_name: str,
        predicate: str,
        object_id: int,
        object_name: str,
        source_ref: str,
        reliability: float,
        now: str,
    ) -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = []
        # 1. Opposite predicates for the exact same (subject, object)
        opp = _OPPOSITE_PREDICATES.get(predicate)
        if opp:
            rows = conn.execute(
                "SELECT * FROM kg_relations WHERE subject_id=? AND predicate=? AND object_id=?",
                (subject_id, opp, object_id),
            ).fetchall()
            for r in rows:
                reason = f"Direct contradiction: '{subject_name} {opp} {object_name}' conflicts with '{subject_name} {predicate} {object_name}'."
                cid = self._insert_contradiction(
                    conn, subject_name, opp, object_name, int(r["id"]), str(r["source_ref"]), float(r["reliability"]),
                    predicate, object_name, rel_id, source_ref, reliability, reason, now,
                )
                found.append({"id": cid, "reason": reason, "status": "open"})

        # 2. Functional single-value predicates with different object values
        if predicate in _FUNCTIONAL_PREDICATES:
            rows = conn.execute(
                """
                SELECT r.*, e.name AS obj_name FROM kg_relations r
                JOIN kg_entities e ON e.id = r.object_id
                WHERE r.subject_id=? AND r.predicate=? AND r.object_id != ?
                """,
                (subject_id, predicate, object_id),
            ).fetchall()
            for r in rows:
                other_obj = str(r["obj_name"])
                reason = f"Conflicting value for '{subject_name}.{predicate}': '{other_obj}' vs '{object_name}'."
                cid = self._insert_contradiction(
                    conn, subject_name, predicate, other_obj, int(r["id"]), str(r["source_ref"]), float(r["reliability"]),
                    predicate, object_name, rel_id, source_ref, reliability, reason, now,
                )
                found.append({"id": cid, "reason": reason, "status": "open"})
        return found

    @staticmethod
    def _insert_contradiction(
        conn: sqlite3.Connection,
        subject_name: str,
        pred_a: str,
        obj_a: str,
        rel_a_id: int,
        src_a: str,
        reliab_a: float,
        pred_b: str,
        obj_b: str,
        rel_b_id: int,
        src_b: str,
        reliab_b: float,
        reason: str,
        now: str,
    ) -> int:
        existing = conn.execute(
            """
            SELECT id FROM kg_contradictions
            WHERE status='open' AND (
                (relation_a_id=? AND relation_b_id=?) OR (relation_a_id=? AND relation_b_id=?)
            )
            """,
            (rel_a_id, rel_b_id, rel_b_id, rel_a_id),
        ).fetchone()
        if existing:
            return int(existing["id"])
        cur = conn.execute(
            """
            INSERT INTO kg_contradictions(
                subject_name, predicate_a, object_a, relation_a_id, source_a, reliability_a,
                predicate_b, object_b, relation_b_id, source_b, reliability_b,
                reason, status, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'open', ?)
            """,
            (subject_name, pred_a, obj_a, rel_a_id, src_a, reliab_a, pred_b, obj_b, rel_b_id, src_b, reliab_b, reason, now),
        )
        return int(cur.lastrowid)

    def ingest_text(
        self,
        text: str,
        *,
        source_type: str = "conversation",
        source_ref: str = "",
        scope: str = "general",
        origin: str = "explicit",
        reliability: float | None = None,
    ) -> dict[str, Any]:
        """Extract deterministic triples from text and store them in the knowledge graph."""
        triples = extract_triples_deterministic(text)
        added = 0
        contradictions: list[dict[str, Any]] = []
        for t in triples:
            res = self.add_relation(
                t["subject"],
                t["predicate"],
                t["object"],
                origin=origin,
                scope=scope,
                source_type=source_type,
                source_ref=source_ref,
                reliability=reliability,
            )
            if res.get("ok") and not res.get("duplicate"):
                added += 1
            contradictions.extend(res.get("contradictions") or [])
        return {"ok": True, "extracted": len(triples), "added": added, "contradictions": contradictions}

    def neighbors(self, entity_name: str, *, direction: str = "both") -> list[dict[str, Any]]:
        """Retrieve direct incoming/outgoing relationships for an entity."""
        norm = _norm_key(entity_name)
        if not norm:
            return []
        with self._connect() as conn:
            ent = conn.execute("SELECT * FROM kg_entities WHERE norm_name=?", (norm,)).fetchone()
            if not ent:
                return []
            eid = int(ent["id"])
            out: list[dict[str, Any]] = []
            if direction in {"out", "both"}:
                rows = conn.execute(
                    """
                    SELECT r.*, s.name AS subj_name, o.name AS obj_name FROM kg_relations r
                    JOIN kg_entities s ON s.id=r.subject_id
                    JOIN kg_entities o ON o.id=r.object_id
                    WHERE r.subject_id=? ORDER BY r.reliability DESC, r.updated_at DESC
                    """,
                    (eid,),
                ).fetchall()
                for r in rows:
                    out.append(self._row_to_rel(r, "out"))
            if direction in {"in", "both"}:
                rows = conn.execute(
                    """
                    SELECT r.*, s.name AS subj_name, o.name AS obj_name FROM kg_relations r
                    JOIN kg_entities s ON s.id=r.subject_id
                    JOIN kg_entities o ON o.id=r.object_id
                    WHERE r.object_id=? ORDER BY r.reliability DESC, r.updated_at DESC
                    """,
                    (eid,),
                ).fetchall()
                for r in rows:
                    out.append(self._row_to_rel(r, "in"))
            return out

    @staticmethod
    def _row_to_rel(row: sqlite3.Row, direction: str = "out") -> dict[str, Any]:
        return {
            "id": int(row["id"]),
            "subject": str(row["subj_name"]),
            "predicate": str(row["predicate"]),
            "object": str(row["obj_name"]),
            "direction": direction,
            "origin": str(row["origin"]),
            "scope": str(row["scope"]),
            "source_type": str(row["source_type"]),
            "source_ref": str(row["source_ref"]),
            "reliability": float(row["reliability"]),
            "confidence": float(row["confidence"]),
            "created_at": str(row["created_at"]),
            "updated_at": str(row["updated_at"]),
        }

    def traverse(self, start_entity: str, *, max_depth: int = 2, max_nodes: int = 40) -> dict[str, Any]:
        """Breadth-first traversal returning reachable entities and edges up to `max_depth`."""
        start_norm = _norm_key(start_entity)
        max_depth = max(1, min(5, int(max_depth)))
        visited: set[str] = {start_norm}
        q: deque[tuple[str, int]] = deque([(start_entity, 0)])
        edges: list[dict[str, Any]] = []
        seen_edge_ids: set[int] = set()
        nodes: list[str] = []

        while q and len(nodes) < max_nodes:
            cur, depth = q.popleft()
            nodes.append(cur)
            if depth >= max_depth:
                continue
            for rel in self.neighbors(cur, direction="both"):
                if rel["id"] not in seen_edge_ids:
                    seen_edge_ids.add(rel["id"])
                    edges.append(rel)
                nxt = rel["object"] if _norm_key(rel["subject"]) == _norm_key(cur) else rel["subject"]
                nxt_norm = _norm_key(nxt)
                if nxt_norm not in visited:
                    visited.add(nxt_norm)
                    q.append((nxt, depth + 1))
        return {"start": start_entity, "nodes": nodes, "edges": edges}

    def shortest_path(self, start: str, target: str, *, max_depth: int = 5) -> list[dict[str, Any]] | None:
        """Find the shortest undirected relation chain between two entities."""
        s_norm, t_norm = _norm_key(start), _norm_key(target)
        if not s_norm or not t_norm:
            return None
        if s_norm == t_norm:
            return []
        visited: set[str] = {s_norm}
        q: deque[tuple[str, list[dict[str, Any]]]] = deque([(start, [])])
        while q:
            cur, path = q.popleft()
            if len(path) >= max_depth:
                continue
            for rel in self.neighbors(cur, direction="both"):
                nxt = rel["object"] if _norm_key(rel["subject"]) == _norm_key(cur) else rel["subject"]
                nn = _norm_key(nxt)
                if nn in visited:
                    continue
                new_path = [*path, rel]
                if nn == t_norm:
                    return new_path
                visited.add(nn)
                q.append((nxt, new_path))
        return None

    def subgraph_context(self, query: str, *, max_edges: int = 12) -> str:
        """Retrieve relevant knowledge graph triples matching terms in `query` for LLM context."""
        terms = [t for t in re.findall(r"[A-Za-z0-9_.\-+]{2,}", (query or "").lower()) if t not in _ENTITY_STOP]
        if not terms:
            return ""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT r.*, s.name AS subj_name, o.name AS obj_name FROM kg_relations r
                JOIN kg_entities s ON s.id=r.subject_id
                JOIN kg_entities o ON o.id=r.object_id
                ORDER BY r.reliability DESC, r.updated_at DESC
                LIMIT 250
                """
            ).fetchall()
        scored: list[tuple[int, float, sqlite3.Row]] = []
        for r in rows:
            hay = f"{r['subj_name']} {r['predicate']} {r['obj_name']}".lower()
            hits = sum(1 for t in set(terms) if t in hay)
            if hits > 0:
                scored.append((hits, float(r["reliability"]), r))
        scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
        if not scored:
            return ""
        lines = ["Knowledge Graph Relations:"]
        for _, _, r in scored[:max_edges]:
            tag = "explicit" if r["origin"] == "explicit" else "inferred"
            lines.append(
                f"- {r['subj_name']} --[{r['predicate']}]--> {r['obj_name']} ({tag}, source={r['source_type']}, reliability={float(r['reliability']):.2f})"
            )
        return "\n".join(lines)

    def detect_contradictions(self, *, status: str = "open") -> list[dict[str, Any]]:
        """List detected contradictions across stored knowledge relations."""
        with self._connect() as conn:
            if status == "all":
                rows = conn.execute("SELECT * FROM kg_contradictions ORDER BY id DESC").fetchall()
            else:
                rows = conn.execute("SELECT * FROM kg_contradictions WHERE status=? ORDER BY id DESC", (status,)).fetchall()
        return [dict(r) for r in rows]

    def resolve_contradiction(
        self,
        contradiction_id: int,
        *,
        keep_side: str = "none",
        note: str = "",
    ) -> dict[str, Any]:
        """Resolve a contradiction (`a`, `b`, or `none`) without silently deleting unless requested."""
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM kg_contradictions WHERE id=?", (int(contradiction_id),)).fetchone()
            if not row:
                return {"ok": False, "error": f"Contradiction #{contradiction_id} not found."}
            now = _utc_now()
            if keep_side == "a":
                conn.execute("DELETE FROM kg_relations WHERE id=?", (int(row["relation_b_id"]),))
            elif keep_side == "b":
                conn.execute("DELETE FROM kg_relations WHERE id=?", (int(row["relation_a_id"]),))
            conn.execute(
                "UPDATE kg_contradictions SET status='resolved', resolution_note=?, resolved_at=? WHERE id=?",
                (note or f"Resolved keeping '{keep_side}'.", now, int(contradiction_id)),
            )
        return {"ok": True, "id": int(contradiction_id), "status": "resolved", "kept": keep_side}

    def list_entities(self, *, scope: str = "", limit: int = 100) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if scope:
                rows = conn.execute("SELECT * FROM kg_entities WHERE scope=? ORDER BY updated_at DESC LIMIT ?", (scope, int(limit))).fetchall()
            else:
                rows = conn.execute("SELECT * FROM kg_entities ORDER BY updated_at DESC LIMIT ?", (int(limit),)).fetchall()
        return [self._row_to_entity(r) for r in rows]

    def list_relations(self, *, scope: str = "", limit: int = 150) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if scope:
                rows = conn.execute(
                    """
                    SELECT r.*, s.name AS subj_name, o.name AS obj_name FROM kg_relations r
                    JOIN kg_entities s ON s.id=r.subject_id
                    JOIN kg_entities o ON o.id=r.object_id
                    WHERE r.scope=? ORDER BY r.updated_at DESC LIMIT ?
                    """,
                    (scope, int(limit)),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT r.*, s.name AS subj_name, o.name AS obj_name FROM kg_relations r
                    JOIN kg_entities s ON s.id=r.subject_id
                    JOIN kg_entities o ON o.id=r.object_id
                    ORDER BY r.updated_at DESC LIMIT ?
                    """,
                    (int(limit),),
                ).fetchall()
        return [self._row_to_rel(r) for r in rows]

    def delete_entity(self, name: str) -> dict[str, Any]:
        norm = _norm_key(name)
        with self._connect() as conn:
            ent = conn.execute("SELECT id FROM kg_entities WHERE norm_name=?", (norm,)).fetchone()
            if not ent:
                return {"ok": False, "error": f"Entity '{name}' not found."}
            conn.execute("DELETE FROM kg_relations WHERE subject_id=? OR object_id=?", (ent["id"], ent["id"]))
            conn.execute("DELETE FROM kg_entities WHERE id=?", (ent["id"],))
        return {"ok": True, "deleted": name}

    def delete_relation(self, relation_id: int) -> dict[str, Any]:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM kg_relations WHERE id=?", (int(relation_id),))
        return {"ok": cur.rowcount > 0, "deleted_id": int(relation_id)}

    def stats(self) -> dict[str, Any]:
        with self._connect() as conn:
            ent_c = int(conn.execute("SELECT COUNT(*) FROM kg_entities").fetchone()[0])
            rel_c = int(conn.execute("SELECT COUNT(*) FROM kg_relations").fetchone()[0])
            open_c = int(conn.execute("SELECT COUNT(*) FROM kg_contradictions WHERE status='open'").fetchone()[0])
            personal_c = int(conn.execute("SELECT COUNT(*) FROM kg_relations WHERE scope='personal'").fetchone()[0])
        return {"entities": ent_c, "relations": rel_c, "personal_relations": personal_c, "open_contradictions": open_c}
