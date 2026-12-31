"""Local Hybrid RAG Engine backed by SQLite, TF-IDF cosine retrieval, and optional dense embeddings."""

from __future__ import annotations

import hashlib
import io
import json
import math
import re
import sqlite3
import threading
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

INDEXABLE_EXTENSIONS = {
    ".py", ".js", ".ts", ".tsx", ".jsx", ".java", ".c", ".cpp", ".cc", ".h", ".hpp",
    ".cs", ".go", ".rs", ".rb", ".kt", ".swift", ".md", ".txt", ".json",
    ".yaml", ".yml", ".toml", ".ps1", ".bat", ".html", ".css", ".sql",
    ".pdf", ".docx", ".csv", ".tsv", ".xlsx",
}
IMAGE_TEXT_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}
SKIP_DIRS = {".git", "__pycache__", "node_modules", ".venv", "venv", "dist", "build", ".mypy_cache"}


def clean_document_text(text: str | None) -> str:
    """Normalize line endings, drop non-printable control chars, and collapse excessive blank lines."""
    raw = str(text or "")
    if not raw:
        return ""
    raw = raw.replace("\r\n", "\n").replace("\r", "\n")
    raw = raw.replace("\u200b", "").replace("\u200c", "").replace("\u200d", "").replace("\ufeff", "")
    # Remove stray binary control chars while keeping tabs and newlines
    raw = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", raw)
    raw = re.sub(r"\n{3,}", "\n\n", raw)
    return raw.strip()


def extract_document_text(path: Path, raw_bytes: bytes) -> str:
    """Extract readable text from plain text, PDF, or DOCX files."""
    ext = path.suffix.lower()
    if ext == ".pdf":
        try:
            from pypdf import PdfReader  # type: ignore

            reader = PdfReader(io.BytesIO(raw_bytes))
            return "\n".join(page.extract_text() or "" for page in reader.pages)
        except Exception:
            return ""
    if ext == ".docx":
        if len(raw_bytes) > 25 * 1024 * 1024:
            return ""
        try:
            with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
                if sum(info.file_size for info in zf.infolist()) > 200 * 1024 * 1024:
                    return ""
                xml_bytes = zf.read("word/document.xml")
            low_xml = xml_bytes[:4096].lower()
            if b"<!doctype" in low_xml or b"<!entity" in low_xml:
                return ""
            root = ET.fromstring(xml_bytes)
            paragraphs: list[str] = []
            for p_el in root.iter():
                if p_el.tag.endswith("}p"):
                    runs = [el.text for el in p_el.iter() if el.tag.endswith("}t") and el.text]
                    line = "".join(runs).strip()
                    if line:
                        paragraphs.append(line)
            if paragraphs:
                return "\n".join(paragraphs)
            texts = [el.text for el in root.iter() if el.tag.endswith("}t") and el.text]
            return " ".join(texts)
        except Exception:
            return ""
    if ext in {".csv", ".tsv"}:
        text_data = raw_bytes.decode("utf-8", errors="replace")
        return "\n".join(text_data.splitlines()[:500])
    if ext == ".xlsx":
        try:
            import openpyxl  # type: ignore

            wb = openpyxl.load_workbook(io.BytesIO(raw_bytes), read_only=True, data_only=True)
            rows_out: list[str] = []
            for sheet in wb.worksheets[:5]:
                rows_out.append(f"## Sheet: {sheet.title}")
                for r_idx, row in enumerate(sheet.iter_rows(values_only=True)):
                    if r_idx >= 250:
                        break
                    cells = [str(c) for c in row if c is not None]
                    if cells:
                        rows_out.append(" | ".join(cells))
            wb.close()
            return "\n".join(rows_out)
        except Exception:
            return ""
    if ext in IMAGE_TEXT_EXTENSIONS:
        try:
            from ultron.skills import win11_settings

            ocr = win11_settings.ocr_image(path)
            if ocr.get("ok") and str(ocr.get("text") or "").strip():
                return clean_document_text(str(ocr["text"]))
        except Exception:
            pass
        return ""
    return clean_document_text(raw_bytes.decode("utf-8", errors="replace"))


def _tokenize(text: Any) -> list[str]:
    raw = "" if text is None else str(text)
    expanded = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", raw).replace("_", " ")
    # Preserve English/code tokens as well as Indic scripts (Hindi, Telugu, Tamil)
    return re.findall(r"[a-zA-Z0-9\u0900-\u0cff]{2,}", expanded.lower())


def _chunk_text(text: Any, chunk_size: int = 1100, overlap: int = 160) -> list[str]:
    clean = ("" if text is None else str(text)).strip()
    if not clean:
        return []
    chunk_size = max(120, int(1100 if chunk_size is None else chunk_size))
    overlap = max(0, min(chunk_size // 2, int(0 if overlap is None else overlap)))
    if len(clean) <= chunk_size:
        return [clean]
    chunks: list[str] = []
    start = 0
    while start < len(clean):
        end = min(len(clean), start + chunk_size)
        if end < len(clean):
            window_start = start + max(80, int(chunk_size * 0.45))
            best_split = -1
            for m in re.finditer(
                r"\n(?=(?:def |async\s+def |class |function\s+|public\s+|private\s+|protected\s+|#\s+|##\s+))|\n\s*\n",
                clean[window_start:end],
            ):
                best_split = window_start + m.start() + 1
            if best_split > start:
                end = best_split
            else:
                nl = clean.rfind("\n", window_start, end)
                if nl > start:
                    end = nl + 1
        piece = clean[start:end].strip("\n")
        if piece.strip():
            chunks.append(piece)
        if end >= len(clean):
            break
        # Step cleanly without overlap jumping backwards before a function header boundary
        if "\n" in clean[max(start, end - 2) : end + 1]:
            start = end
        else:
            start = max(start + 1, end - overlap)
    return chunks


class RAGEngine:
    """Local Retrieval-Augmented Generation knowledge store for user projects and docs."""

    def __init__(self, db_path: str | Path, llm_router: Any = None) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.llm_router = llm_router
        self._corpus_cache: dict[str, tuple[tuple[int, int], list[sqlite3.Row], list[list[str]], Counter[str]]] = {}
        self._has_fts5: bool = False
        self._embed_stop = threading.Event()
        self._embed_thread: threading.Thread | None = None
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
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS rag_chunks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    collection TEXT NOT NULL,
                    source_path TEXT NOT NULL,
                    file_hash TEXT NOT NULL,
                    chunk_index INTEGER NOT NULL,
                    content TEXT NOT NULL,
                    embedding_json TEXT DEFAULT '',
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_rag_collection ON rag_chunks(collection);
                CREATE INDEX IF NOT EXISTS idx_rag_source ON rag_chunks(source_path);
                """
            )
            rcols = [r["name"] for r in conn.execute("PRAGMA table_info(rag_chunks)").fetchall()]
            if "source_type" not in rcols:
                conn.execute("ALTER TABLE rag_chunks ADD COLUMN source_type TEXT DEFAULT 'document'")
            if "source_url" not in rcols:
                conn.execute("ALTER TABLE rag_chunks ADD COLUMN source_url TEXT DEFAULT ''")
            if "retrieved_at" not in rcols:
                conn.execute("ALTER TABLE rag_chunks ADD COLUMN retrieved_at TEXT DEFAULT ''")
            if "metadata_json" not in rcols:
                conn.execute("ALTER TABLE rag_chunks ADD COLUMN metadata_json TEXT DEFAULT '{}'")
            try:
                conn.execute(
                    """
                    CREATE VIRTUAL TABLE IF NOT EXISTS rag_chunks_fts
                    USING fts5(content, source_path, collection, content='rag_chunks', content_rowid='id')
                    """
                )
                self._has_fts5 = True
                # Backfill once if chunks exist while FTS index is empty
                c_cnt = int(conn.execute("SELECT COUNT(*) FROM rag_chunks").fetchone()[0])
                f_cnt = int(conn.execute("SELECT COUNT(*) FROM rag_chunks_fts").fetchone()[0])
                if c_cnt > 0 and f_cnt == 0:
                    conn.execute("INSERT INTO rag_chunks_fts(rag_chunks_fts) VALUES('rebuild')")
            except sqlite3.OperationalError:
                self._has_fts5 = False

    def _rebuild_fts(self, conn: sqlite3.Connection) -> None:
        if not self._has_fts5:
            return
        try:
            conn.execute("INSERT INTO rag_chunks_fts(rag_chunks_fts) VALUES('rebuild')")
        except sqlite3.OperationalError:
            pass

    def _fts_ranked_ids(self, conn: sqlite3.Connection, q_tokens: list[str], collection: str, limit: int = 80) -> list[int]:
        if not self._has_fts5 or not q_tokens:
            return []
        safe_terms = [re.sub(r"[^a-zA-Z0-9\u0900-\u0cff]", "", t) for t in q_tokens]
        safe_terms = [t for t in safe_terms if len(t) >= 2][:10]
        if not safe_terms:
            return []
        fts_query = " OR ".join(f'"{t}"*' for t in safe_terms)
        try:
            if collection.strip():
                rows = conn.execute(
                    """
                    SELECT r.id
                    FROM rag_chunks_fts f
                    JOIN rag_chunks r ON r.id = f.rowid
                    WHERE rag_chunks_fts MATCH ? AND lower(r.collection) = lower(?)
                    ORDER BY bm25(rag_chunks_fts)
                    LIMIT ?
                    """,
                    (fts_query, collection.strip(), limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT rowid AS id
                    FROM rag_chunks_fts
                    WHERE rag_chunks_fts MATCH ?
                    ORDER BY bm25(rag_chunks_fts)
                    LIMIT ?
                    """,
                    (fts_query, limit),
                ).fetchall()
            return [int(r[0]) for r in rows]
        except sqlite3.OperationalError:
            return []

    def pending_embedding_count(self) -> int:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) FROM rag_chunks WHERE COALESCE(embedding_json, '') = ''"
            ).fetchone()
            return int(row[0]) if row else 0

    def embed_pending_batch(self, batch_size: int = 16) -> dict[str, Any]:
        """Embed a small batch of unembedded chunks lazily without blocking chat turns."""
        if self.llm_router is None or not hasattr(self.llm_router, "embed_texts"):
            return {"ok": False, "embedded": 0, "reason": "no_embed_router"}
        lim = max(1, min(64, int(batch_size or 16)))
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, content FROM rag_chunks WHERE COALESCE(embedding_json, '') = '' ORDER BY id ASC LIMIT ?",
                (lim,),
            ).fetchall()
        if not rows:
            return {"ok": True, "embedded": 0, "remaining": 0}
        texts = [str(r["content"]) for r in rows]
        try:
            backend, vecs = self.llm_router.embed_texts(texts)
        except Exception as exc:
            return {"ok": False, "embedded": 0, "reason": str(exc)[:160]}
        if backend not in {"ollama", "transformers"} or not vecs or len(vecs) != len(rows):
            return {"ok": False, "embedded": 0, "reason": f"backend={backend or 'none'}"}
        updated = 0
        with self._connect() as conn:
            for r, vec in zip(rows, vecs):
                if vec:
                    conn.execute(
                        "UPDATE rag_chunks SET embedding_json = ? WHERE id = ?",
                        (json.dumps(vec), int(r["id"])),
                    )
                    updated += 1
        if updated:
            self._corpus_cache.clear()
        return {"ok": True, "embedded": updated, "remaining": self.pending_embedding_count()}

    def start_background_embedder(self, *, interval_sec: float = 3.0, batch_size: int = 16) -> bool:
        """Start a low-priority background thread that embeds pending chunks only when idle."""
        if self._embed_thread is not None and self._embed_thread.is_alive():
            return True
        self._embed_stop.clear()

        def _worker() -> None:
            while not self._embed_stop.is_set():
                skip_busy = False
                try:
                    import psutil  # type: ignore

                    if float(psutil.cpu_percent(interval=None)) >= 80.0 or float(psutil.virtual_memory().percent) >= 88.0:
                        skip_busy = True
                except Exception:
                    pass
                if not skip_busy and self.pending_embedding_count() > 0:
                    res = self.embed_pending_batch(batch_size=batch_size)
                    if not res.get("ok"):
                        self._embed_stop.wait(max(5.0, interval_sec * 3))
                        continue
                self._embed_stop.wait(max(0.5, float(interval_sec)))

        self._embed_thread = threading.Thread(target=_worker, name="ultron-rag-embedder", daemon=True)
        self._embed_thread.start()
        return True

    def stop_background_embedder(self, timeout_sec: float = 2.0) -> None:
        self._embed_stop.set()
        th = self._embed_thread
        if th is not None and th.is_alive():
            th.join(timeout=timeout_sec)
        self._embed_thread = None

    def index_directory(
        self,
        directory: str | Path,
        collection: str = "",
        max_files: int = 300,
    ) -> dict[str, Any]:
        """Index source code and documentation files from a directory into SQLite."""
        root = Path(directory).expanduser().resolve()
        if not root.is_dir():
            return {"ok": False, "message": f"Directory not found: {root}"}

        coll = collection.strip() or root.name
        now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

        files_scanned = 0
        files_updated = 0
        chunks_stored = 0

        with self._connect() as conn:
            for path in root.rglob("*"):
                if files_scanned >= max_files:
                    break
                if not path.is_file():
                    continue
                if any(part in SKIP_DIRS for part in path.parts):
                    continue
                if path.suffix.lower() not in INDEXABLE_EXTENSIONS:
                    continue
                if path.stat().st_size > 2 * 1024 * 1024:
                    continue

                files_scanned += 1
                try:
                    raw_bytes = path.read_bytes()
                except OSError:
                    continue
                digest = hashlib.sha256(raw_bytes).hexdigest()

                existing = conn.execute(
                    "SELECT file_hash FROM rag_chunks WHERE collection = ? AND source_path = ? LIMIT 1",
                    (coll, str(path)),
                ).fetchone()
                if existing and existing["file_hash"] == digest:
                    continue

                text = extract_document_text(path, raw_bytes)
                pieces = _chunk_text(text)
                conn.execute(
                    "DELETE FROM rag_chunks WHERE collection = ? AND source_path = ?",
                    (coll, str(path)),
                )

                embeddings: list[list[float]] | None = None
                if self.llm_router is not None and pieces:
                    backend, vecs = self.llm_router.embed_texts(pieces)
                    if backend in {"ollama", "transformers"} and vecs and len(vecs) == len(pieces):
                        embeddings = vecs

                for idx, chunk in enumerate(pieces):
                    emb_str = json.dumps(embeddings[idx]) if embeddings else ""
                    conn.execute(
                        """
                        INSERT INTO rag_chunks (collection, source_path, file_hash, chunk_index, content, embedding_json, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (coll, str(path), digest, idx, chunk, emb_str, now),
                    )
                    chunks_stored += 1
                files_updated += 1

            total = conn.execute(
                "SELECT COUNT(*) AS cnt FROM rag_chunks WHERE collection = ?", (coll,)
            ).fetchone()["cnt"]
            if files_updated > 0:
                self._rebuild_fts(conn)

        if files_updated > 0:
            self._corpus_cache.clear()

        return {
            "ok": True,
            "collection": coll,
            "root": str(root),
            "files_scanned": files_scanned,
            "files_updated": files_updated,
            "chunks_added": chunks_stored,
            "total_chunks_in_collection": total,
            "message": f"Indexed '{coll}': scanned {files_scanned} files ({files_updated} updated, {chunks_stored} chunks added; {total} total chunks).",
        }

    def index_file(
        self,
        file_path: str | Path,
        collection: str = "documents",
        *,
        skip_if_unchanged: bool = True,
        compute_embeddings: bool = True,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Index a single text, code, PDF, DOCX, CSV, XLSX, or OCR-readable image file incrementally."""
        p = Path(file_path).expanduser().resolve()
        if not p.is_file():
            return {"ok": False, "message": f"File not found: {p}"}
        ext = p.suffix.lower()
        if ext not in INDEXABLE_EXTENSIONS and ext not in IMAGE_TEXT_EXTENSIONS:
            return {"ok": False, "message": f"Unsupported file format `{ext}` for `{p.name}`."}
        raw_bytes = p.read_bytes()
        digest = hashlib.sha256(raw_bytes).hexdigest()
        if skip_if_unchanged:
            with self._connect() as conn:
                existing = conn.execute(
                    "SELECT file_hash, COUNT(*) AS cnt FROM rag_chunks WHERE collection = ? AND source_path = ? GROUP BY file_hash LIMIT 1",
                    (collection, str(p)),
                ).fetchone()
                if existing and existing["file_hash"] == digest:
                    return {
                        "ok": True,
                        "skipped_duplicate": True,
                        "collection": collection,
                        "chunks": int(existing["cnt"]),
                        "source": str(p),
                        "file_hash": digest,
                        "message": f"`{p.name}` is unchanged and already indexed ({int(existing['cnt'])} chunks).",
                    }
        text = clean_document_text(extract_document_text(p, raw_bytes))
        if not text.strip():
            return {"ok": False, "message": f"Could not extract readable text from `{p.name}`."}
        src_type = "image_ocr" if ext in IMAGE_TEXT_EXTENSIONS else "document"
        meta = dict(metadata or {})
        meta.setdefault("filename", p.name)
        meta.setdefault("extension", ext)
        meta.setdefault("size_bytes", len(raw_bytes))
        res = self.add_text_document(
            str(p),
            text,
            collection=collection,
            source_type=src_type,
            content_hash=digest,
            skip_if_duplicate=False,
            compute_embeddings=compute_embeddings,
            metadata=meta,
        )
        res["file_hash"] = digest
        res["source_type"] = src_type
        res["message"] = f"Indexed `{p.name}` ({res['chunks']} chunks, `{src_type}`) into collection `{collection}`."
        return res

    def add_text_document(
        self,
        title: str,
        content: str,
        collection: str = "notes",
        *,
        source_type: str = "note",
        source_url: str = "",
        retrieved_at: str = "",
        content_hash: str = "",
        skip_if_duplicate: bool = True,
        compute_embeddings: bool = True,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Index cleaned text with optional SHA-256 deduplication, local embeddings, and provenance metadata."""
        clean_title = str(title).strip()
        clean_content = clean_document_text(content)
        if not clean_title or not clean_content.strip():
            return {"ok": False, "collection": collection, "chunks": 0, "source": title, "message": "Title and content must be non-empty."}
        now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
        digest = content_hash or hashlib.sha256(clean_content.encode("utf-8")).hexdigest()
        if skip_if_duplicate:
            with self._connect() as conn:
                dup = conn.execute(
                    "SELECT source_path, COUNT(*) AS cnt FROM rag_chunks WHERE collection = ? AND file_hash = ? GROUP BY source_path LIMIT 1",
                    (collection, digest),
                ).fetchone()
                if dup:
                    return {
                        "ok": True,
                        "skipped_duplicate": True,
                        "collection": collection,
                        "chunks": int(dup["cnt"]),
                        "source": str(dup["source_path"]),
                        "file_hash": digest,
                    }
        pieces = _chunk_text(clean_content)
        embeddings: list[list[float]] | None = None
        if compute_embeddings and self.llm_router is not None and pieces and hasattr(self.llm_router, "embed_texts"):
            try:
                backend, vecs = self.llm_router.embed_texts(pieces)
                if backend in {"ollama", "transformers"} and vecs and len(vecs) == len(pieces):
                    embeddings = vecs
            except Exception:
                embeddings = None
        meta_json = json.dumps(metadata or {}, ensure_ascii=False)
        eff_retrieved = retrieved_at or now
        with self._connect() as conn:
            conn.execute(
                "DELETE FROM rag_chunks WHERE collection = ? AND source_path = ?",
                (collection, clean_title),
            )
            for idx, chunk in enumerate(pieces):
                emb_str = json.dumps(embeddings[idx]) if embeddings else ""
                conn.execute(
                    """
                    INSERT INTO rag_chunks
                    (collection, source_path, file_hash, chunk_index, content, embedding_json, updated_at, source_type, source_url, retrieved_at, metadata_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (collection, clean_title, digest, idx, chunk, emb_str, now, source_type, source_url, eff_retrieved, meta_json),
                )
            self._rebuild_fts(conn)
        self._corpus_cache.clear()
        return {
            "ok": True,
            "skipped_duplicate": False,
            "collection": collection,
            "chunks": len(pieces),
            "source": clean_title,
            "file_hash": digest,
            "embedded": bool(embeddings),
        }

    def delete_source(self, source_path: str, collection: str = "") -> int:
        """Delete indexed chunks for a specific source path/URL (optionally scoped to collection)."""
        src = str(source_path or "").strip()
        if not src:
            return 0
        with self._connect() as conn:
            if collection.strip():
                cur = conn.execute(
                    "DELETE FROM rag_chunks WHERE lower(collection) = lower(?) AND source_path = ?",
                    (collection.strip(), src),
                )
            else:
                cur = conn.execute("DELETE FROM rag_chunks WHERE source_path = ?", (src,))
            cnt = cur.rowcount
            if cnt > 0:
                self._rebuild_fts(conn)
        self._corpus_cache.clear()
        return int(cnt)

    def list_sources(self, collection: str = "", limit: int = 100) -> list[dict[str, Any]]:
        """List indexed documents/sources with provenance metadata and chunk counts."""
        safe_lim = max(1, min(500, int(limit)))
        with self._connect() as conn:
            if collection.strip():
                rows = conn.execute(
                    """
                    SELECT collection, source_path, file_hash, COUNT(*) AS chunks,
                           MAX(updated_at) AS updated_at,
                           MAX(coalesce(source_type, 'document')) AS source_type,
                           MAX(coalesce(source_url, '')) AS source_url,
                           MAX(coalesce(retrieved_at, '')) AS retrieved_at
                    FROM rag_chunks
                    WHERE lower(collection) = lower(?)
                    GROUP BY collection, source_path, file_hash
                    ORDER BY MAX(updated_at) DESC
                    LIMIT ?
                    """,
                    (collection.strip(), safe_lim),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT collection, source_path, file_hash, COUNT(*) AS chunks,
                           MAX(updated_at) AS updated_at,
                           MAX(coalesce(source_type, 'document')) AS source_type,
                           MAX(coalesce(source_url, '')) AS source_url,
                           MAX(coalesce(retrieved_at, '')) AS retrieved_at
                    FROM rag_chunks
                    GROUP BY collection, source_path, file_hash
                    ORDER BY MAX(updated_at) DESC
                    LIMIT ?
                    """,
                    (safe_lim,),
                ).fetchall()
        return [dict(r) for r in rows]

    def delete_collection(self, collection: str) -> int:
        """Delete all indexed chunks belonging to a collection and clear cache."""
        coll = ("" if collection is None else str(collection)).strip()
        if not coll:
            return 0
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM rag_chunks WHERE lower(collection) = lower(?)", (coll,))
            cnt = cur.rowcount
            if cnt > 0:
                self._rebuild_fts(conn)
        self._corpus_cache.clear()
        return int(cnt)

    def stats(self) -> dict[str, Any]:
        """Return indexed collections and chunk counts."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT collection, COUNT(*) AS chunks, COUNT(DISTINCT source_path) AS files FROM rag_chunks GROUP BY collection"
            ).fetchall()
            return {
                "collections": [dict(r) for r in rows],
                "total_chunks": sum(r["chunks"] for r in rows),
            }

    def query(
        self,
        query_text: str,
        top_k: int = 4,
        collection: str = "",
        min_score: float = 0.0,
    ) -> list[dict[str, Any]]:
        """Retrieve top-K relevant chunks using dense cosine (if present) + TF-IDF cosine."""
        top_k = max(1, min(100, int(4 if top_k is None else top_k)))
        q_tokens = _tokenize(query_text)
        if not q_tokens:
            return []

        coll_str = "" if collection is None else str(collection)
        coll_key = coll_str.strip().lower()
        with self._connect() as conn:
            if coll_str.strip():
                stat = conn.execute(
                    "SELECT COUNT(*) AS cnt, COALESCE(MAX(id), 0) AS mx FROM rag_chunks WHERE lower(collection) = lower(?)",
                    (coll_str.strip(),),
                ).fetchone()
            else:
                stat = conn.execute("SELECT COUNT(*) AS cnt, COALESCE(MAX(id), 0) AS mx FROM rag_chunks").fetchone()
            sig = (int(stat["cnt"]), int(stat["mx"])) if stat else (0, 0)
            cached = self._corpus_cache.get(coll_key)
            if cached and cached[0] == sig:
                rows, doc_tokens, df = cached[1], cached[2], cached[3]
            else:
                if coll_str.strip():
                    rows = conn.execute(
                        "SELECT id, collection, source_path, chunk_index, content, embedding_json, updated_at, coalesce(source_type, 'document') AS source_type, coalesce(source_url, '') AS source_url, coalesce(retrieved_at, '') AS retrieved_at FROM rag_chunks WHERE lower(collection) = lower(?)",
                        (coll_str.strip(),),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        "SELECT id, collection, source_path, chunk_index, content, embedding_json, updated_at, coalesce(source_type, 'document') AS source_type, coalesce(source_url, '') AS source_url, coalesce(retrieved_at, '') AS retrieved_at FROM rag_chunks"
                    ).fetchall()
                doc_tokens = [_tokenize(r["content"]) for r in rows]
                df = Counter()
                for toks in doc_tokens:
                    df.update(set(toks))
                self._corpus_cache[coll_key] = (sig, rows, doc_tokens, df)
            fts_ids = self._fts_ranked_ids(conn, q_tokens, coll_str, limit=max(40, top_k * 10))

        if not rows:
            return []

        # Build corpus TF-IDF in pure Python (always available offline)
        n_docs = len(doc_tokens)

        def tfidf_vec(toks: list[str]) -> dict[str, float]:
            tf = Counter(toks)
            total = max(len(toks), 1)
            vec: dict[str, float] = {}
            for term, count in tf.items():
                idf = math.log((n_docs + 1) / (df.get(term, 0) + 1)) + 1.0
                vec[term] = (count / total) * idf
            return vec

        q_vec = tfidf_vec(q_tokens)
        q_norm = math.sqrt(sum(v * v for v in q_vec.values())) or 1.0

        # Optional dense query vector if any chunks have matching embeddings
        q_dense: list[float] | None = None
        if self.llm_router is not None and any(r["embedding_json"] for r in rows):
            try:
                _, vecs = self.llm_router.embed_texts([query_text])
                if vecs and vecs[0]:
                    q_dense = vecs[0]
            except Exception:
                q_dense = None

        sparse_ranked: list[tuple[float, int]] = []
        dense_ranked: list[tuple[float, int]] = []
        by_id: dict[int, sqlite3.Row] = {}
        sparse_by_id: dict[int, float] = {}
        dense_by_id: dict[int, float] = {}

        for row, toks in zip(rows, doc_tokens):
            rid = int(row["id"])
            by_id[rid] = row
            d_vec = tfidf_vec(toks)
            d_norm = math.sqrt(sum(v * v for v in d_vec.values())) or 1.0
            dot = sum(q_vec[t] * d_vec.get(t, 0.0) for t in q_vec)
            sparse_sim = dot / (q_norm * d_norm)
            if sparse_sim > 0:
                sparse_by_id[rid] = sparse_sim
                sparse_ranked.append((sparse_sim, rid))

            if q_dense and row["embedding_json"]:
                try:
                    c_vec = json.loads(row["embedding_json"])
                    if isinstance(c_vec, list) and len(c_vec) == len(q_dense):
                        c_norm = math.sqrt(sum(x * x for x in c_vec)) or 1.0
                        qd_norm = math.sqrt(sum(x * x for x in q_dense)) or 1.0
                        d_sim = sum(a * b for a, b in zip(q_dense, c_vec)) / (c_norm * qd_norm)
                        if d_sim > 0:
                            dense_by_id[rid] = d_sim
                            dense_ranked.append((d_sim, rid))
                except (ValueError, TypeError):
                    pass

        sparse_ranked.sort(key=lambda item: item[0], reverse=True)
        dense_ranked.sort(key=lambda item: item[0], reverse=True)

        # Reciprocal Rank Fusion (RRF) across FTS5/BM25, TF-IDF cosine, and dense vector cosine
        rrf_k = 60.0
        rrf_scores: dict[int, float] = {}
        for rank, rid in enumerate(fts_ids, 1):
            if rid in by_id:
                rrf_scores[rid] = rrf_scores.get(rid, 0.0) + (1.0 / (rrf_k + rank))
        for rank, (_, rid) in enumerate(sparse_ranked, 1):
            rrf_scores[rid] = rrf_scores.get(rid, 0.0) + (1.0 / (rrf_k + rank))
        for rank, (_, rid) in enumerate(dense_ranked, 1):
            rrf_scores[rid] = rrf_scores.get(rid, 0.0) + (1.25 / (rrf_k + rank))

        now_dt = datetime.now(timezone.utc)
        scored: list[tuple[float, sqlite3.Row]] = []
        for rid, rrf_val in rrf_scores.items():
            row = by_id[rid]
            recency_bonus = 0.0
            try:
                upd = str(row["updated_at"] or "").replace(" UTC", "")
                if upd:
                    dt = datetime.strptime(upd[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
                    age_days = max(0.0, (now_dt - dt).total_seconds() / 86400.0)
                    recency_bonus = 0.002 / (1.0 + age_days / 30.0)
            except (ValueError, IndexError):
                pass
            # Blend RRF rank signal with raw lexical/dense similarity so min_score stays meaningful
            s_sim = sparse_by_id.get(rid, 0.0)
            d_sim = dense_by_id.get(rid, 0.0)
            best_sim = (0.55 * d_sim + 0.45 * s_sim) if q_dense else max(s_sim, 0.15 if rid in fts_ids else 0.0)
            fused = (rrf_val * 6.0) + (0.35 * best_sim) + recency_bonus
            if fused > 0 and max(fused, best_sim) >= float(min_score or 0.0):
                scored.append((fused, row))

        scored.sort(key=lambda item: item[0], reverse=True)
        # Source-diverse selection: pick top chunk per distinct source first, then backfill by score
        chosen: list[tuple[float, sqlite3.Row]] = []
        used_ids: set[int] = set()
        seen_sources: set[str] = set()
        for score, row in scored:
            src = str(row["source_path"])
            if src not in seen_sources:
                chosen.append((score, row))
                used_ids.add(int(row["id"]))
                seen_sources.add(src)
                if len(chosen) >= top_k:
                    break
        if len(chosen) < top_k:
            for score, row in scored:
                if int(row["id"]) not in used_ids:
                    chosen.append((score, row))
                    if len(chosen) >= top_k:
                        break

        results: list[dict[str, Any]] = []
        for score, row in chosen[:top_k]:
            results.append(
                {
                    "score": round(score, 4),
                    "collection": row["collection"],
                    "source_path": row["source_path"],
                    "chunk_index": row["chunk_index"],
                    "content": row["content"],
                    "source_type": row["source_type"] if "source_type" in row.keys() else "document",
                    "source_url": row["source_url"] if "source_url" in row.keys() else "",
                    "retrieved_at": row["retrieved_at"] if "retrieved_at" in row.keys() else "",
                }
            )
        return results

    def format_context(self, query_text: str, top_k: int = 4, collection: str = "", min_score: float = 0.0) -> str:
        """Format retrieved chunks for injection into an LLM prompt."""
        hits = self.query(query_text, top_k=top_k, collection=collection, min_score=min_score)
        if not hits:
            return ""
        blocks = []
        for i, h in enumerate(hits, 1):
            blocks.append(
                f"[{i}] Source: {h['source_path']} (score={h['score']})\n{h['content'][:900]}"
            )
        return "\n\n---\n\n".join(blocks)

    def close(self) -> None:
        """Stop background embedder and clear in-memory corpus caches on shutdown."""
        self.stop_background_embedder()
        self._corpus_cache.clear()
