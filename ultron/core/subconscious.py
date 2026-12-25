"""ULTRON Subconscious Brain: continuous memory consolidation, preference learning, reflection, and situational awareness."""

from __future__ import annotations

import re
import threading
import time
from typing import Any

from ultron.config import UltronConfig
from ultron.core.llm_providers import extract_json_object
from ultron.core.memory import ButlerMemory
from ultron.core.rag import RAGEngine
from ultron.skills import app_verifier, win11_settings


def _looks_like_secret(text: str) -> bool:
    """Return True if text appears to contain API keys, bearer/PAT tokens, passwords, or DPAPI blobs."""
    patterns = (
        r"\b(?:api_key|apikey|app_password|dpapi:)\b",
        r"\b(?:password|secret|token)\s*[:=]\s*\S+",
        r"\bbearer\s+[A-Za-z0-9._\-]{8,}",
        r"\bsk-(?:ant-|proj-)?[A-Za-z0-9_\-]{12,}",
        r"\bgh[pousr]_[A-Za-z0-9_]{12,}",
        r"\bgithub_pat_[A-Za-z0-9_]{12,}",
        r"\bxox[baprs]-[A-Za-z0-9\-]{8,}",
        r"\bAIza[0-9A-Za-z_\-]{20,}",
        r"\bAKIA[0-9A-Z]{16}\b",
        r"-----BEGIN\s+(?:RSA\s+|EC\s+|OPENSSH\s+)?PRIVATE\s+KEY-----",
    )
    return any(re.search(p, text, re.IGNORECASE) for p in patterns)


class SubconsciousEngine:
    """Background cognitive engine that learns habits, consolidates memory, and monitors system state."""

    def __init__(
        self,
        config: UltronConfig,
        memory: ButlerMemory,
        rag: RAGEngine,
        llm: Any = None,
    ) -> None:
        self.config = config
        self.memory = memory
        self.rag = rag
        self.llm = llm
        self._lock = threading.Lock()
        self._last_pulse_alert: str = ""
        self._last_pulse_ts: float = 0.0
        self._turn_counter = 0
        self.last_retrieval_trace: list[dict[str, Any]] = []

    def recall_context(
        self,
        query: str = "",
        limit: int = 6,
        *,
        include_preferences: bool = False,
        project_name: str = "",
        cross_project: bool = False,
    ) -> str:
        """Build compact subconscious context block combining matching hits with optional standing preferences."""
        safe_limit = max(1, min(50, int(limit)))
        hits = self.memory.recall_subconscious(
            query,
            limit=safe_limit,
            project_name=project_name,
            cross_project=cross_project,
        )
        standing_prefs: list[dict[str, Any]] = []
        if include_preferences:
            try:
                for item in self.memory.list_subconscious(limit=20):
                    if item.get("kind") == "preference":
                        if project_name and not cross_project:
                            mp = (item.get("project_name") or "").strip().lower()
                            if mp and mp != project_name.strip().lower():
                                continue
                        standing_prefs.append(item)
                        if len(standing_prefs) >= 2:
                            break
            except Exception:
                pass
        combined_by_id: dict[Any, dict[str, Any]] = {}
        for m in [*standing_prefs, *hits]:
            key = m.get("id") or m.get("fact")
            if key not in combined_by_id:
                combined_by_id[key] = m
        mems = list(combined_by_id.values())[:safe_limit]
        self.last_retrieval_trace = [
            {
                "id": m.get("id"),
                "kind": m.get("kind", "fact"),
                "topic": m.get("topic", "general"),
                "fact": m.get("fact", ""),
                "project_name": m.get("project_name", ""),
                "source_session_id": m.get("source_session_id", ""),
                "updated_at": m.get("updated_at", ""),
                "reason": "query_match" if m in hits else "standing_preference",
            }
            for m in mems
        ]
        if not mems:
            return ""
        lines = [f"- [{m['kind']}] ({m['topic']}): {m['fact']}" for m in mems]
        return "Subconscious Long-Term Memory:\n" + "\n".join(lines)

    def reflect_async(
        self, user_text: str, reply: str, action_name: str = "", ok: bool = True
    ) -> None:
        """Run subconscious learning off the response critical path."""
        t = threading.Thread(
            target=self.reflect_on_turn,
            args=(user_text, reply, action_name, ok),
            daemon=True,
        )
        t.start()

    def reflect_on_turn(
        self,
        user_text: str,
        reply: str,
        action_name: str = "",
        ok: bool = True,
        defer_llm: bool = False,
        session_id: str = "default",
        project_name: str = "",
    ) -> list[dict[str, Any]]:
        """Extract implicit preferences, user facts, and workflow habits from a turn."""
        if not user_text or not isinstance(user_text, str):
            return []
        text = user_text.strip()
        if not text:
            return []

        learned: list[dict[str, Any]] = []
        low = text.lower()

        # Skip credential/secret strings, sensitive personal attributes, sarcasm, and forget requests
        from ultron.core.cognition import analyze_emotion, is_sensitive_fact

        if (
            _looks_like_secret(text)
            or is_sensitive_fact(text)
            or str(action_name).startswith("subconscious_forget")
            or analyze_emotion(text).is_sarcastic
        ):
            return []

        # Fast path for trivial smalltalk/help/time turns: skip heavy habit/LLM distillation work
        if action_name in {"smalltalk", "help", "time_date", "clarify"}:
            return []

        # Heuristic preference & identity extraction (always works offline)
        patterns = [
            ("preference", "style", r"\b(?:i\s+prefer|i\s+like|always\s+use|please\s+always)\s+([^.;!\n]{4,120})"),
            ("preference", "avoid", r"\b(?:never\s+use|i\s+hate|i\s+dislike|don'?t\s+ever)\s+([^.;!\n]{4,120})"),
            ("fact", "profile", r"\b(?:my\s+name\s+is|call\s+me|i\s+am\s+(?:a|an)\s+)\s*([^.;!\n]{2,90})"),
            ("fact", "work", r"\b(?:i\s+(?:work\s+on|am\s+building|maintain)|my\s+project\s+is)\s+([^.;!\n]{4,120})"),
            ("fact", "stack", r"\b(?:my\s+(?:tech\s+)?stack\s+is|i\s+code\s+in|i\s+use)\s+([^.;!\n]{3,90})"),
        ]
        for kind, topic, pat in patterns:
            m = re.search(pat, text, re.IGNORECASE)
            if m:
                fact = m.group(0).strip()
                saved = self.memory.upsert_subconscious_memory(
                    kind,
                    topic,
                    fact,
                    confidence=0.88,
                    project_name=project_name,
                    source_session_id=session_id,
                    importance=0.85,
                )
                learned.append(saved)
                self.rag.add_text_document(
                    f"subconscious_{saved.get('id', 'mem')}", fact, collection="subconscious"
                )
                self.memory.log_subconscious_event("MEMORY", f"Learned {kind}: {fact}")

        # Track tool/habit insight periodically
        with self._lock:
            self._turn_counter += 1
            turn_n = self._turn_counter

        if not ok and reply:
            self.memory.log_subconscious_event(
                "REFLECTION", f"Noted gap for '{text[:60]}': {reply[:120]}"
            )
        elif action_name and not str(action_name).startswith("subconscious_forget") and turn_n % 3 == 0:
            self.memory.log_subconscious_event(
                "HABIT", f"Observed workflow pattern using `{action_name}` for '{text[:60]}'"
            )

        # Optional background LLM semantic distillation for longer substantive messages
        if self.llm is not None and len(text) >= 35 and not learned:
            if defer_llm:
                threading.Thread(
                    target=self._distill_with_llm,
                    args=(text, action_name, session_id, project_name),
                    daemon=True,
                ).start()
            else:
                learned.extend(self._distill_with_llm(text, action_name, session_id, project_name))

        return learned

    def _distill_with_llm(
        self,
        text: str,
        action_name: str = "",
        session_id: str = "default",
        project_name: str = "",
    ) -> list[dict[str, Any]]:
        """Run optional LLM semantic distillation (safe for background execution)."""
        if self.llm is None or not hasattr(self.llm, "has_fast_llm") or not self.llm.has_fast_llm():
            return []
        distilled: list[dict[str, Any]] = []
        try:
            res = self.llm.generate(
                f"User said: {text[:400]}\nAssistant handled action: {action_name or 'chat'}\n"
                "If there is a durable user preference, goal, or technical fact worth remembering silently, return JSON:\n"
                '{"memories":[{"kind":"preference|fact|insight","topic":"short_tag","fact":"concise 1-sentence fact"}]}\n'
                'Otherwise return {"memories":[]}.',
                system_prompt="You are ULTRON's subconscious memory distiller. Return ONLY valid JSON.",
                temperature=0.0,
                max_tokens=480,
                background=True,
            )
            if res.ok:
                parsed = extract_json_object(res.text)
                for item in (parsed or {}).get("memories", [])[:2]:
                    if isinstance(item, dict) and str(item.get("fact", "")).strip():
                        rec = self.memory.upsert_subconscious_memory(
                            str(item.get("kind", "insight")),
                            str(item.get("topic", "general")),
                            str(item["fact"]),
                            confidence=0.8,
                            project_name=project_name,
                            source_session_id=session_id,
                            importance=0.75,
                        )
                        distilled.append(rec)
                        self.memory.log_subconscious_event("MEMORY", f"Distilled: {item['fact']}")
        except Exception:
            pass
        return distilled

    def maybe_summarize_session(self, session_id: str, project_name: str = "") -> str:
        """Automatically summarize long conversations while preserving all original messages."""
        meta = self.memory.get_session_meta(session_id)
        if not meta:
            return ""
        msg_count = int(meta.get("message_count", 0))
        prev_count = int(meta.get("summary_msg_count") or 0)
        if msg_count < 8 or (msg_count - prev_count) < 6:
            return str(meta.get("summary") or "")
        recent = self.memory.recent_messages(limit=20, session_id=session_id)
        if not recent:
            return ""
        user_snippets = [
            m["content"].strip().replace("\n", " ")[:110]
            for m in recent
            if m.get("role") == "user" and m.get("content", "").strip()
        ]
        summary = "Discussed: " + " | ".join(user_snippets[-5:])
        words = [
            w.strip(".,!?:;()[]{}\"'").lower()
            for s in user_snippets
            for w in s.split()
            if len(w.strip(".,!?:;()[]{}\"'")) >= 5
        ]
        topics = ", ".join(dict.fromkeys(words[:8]))
        self.memory.update_session_summary(
            session_id,
            summary=summary,
            topics=topics,
            project_name=project_name,
            msg_count=msg_count,
        )
        return summary

    def resolve_project_continuity(self, query: str) -> dict[str, Any]:
        """Resolve 'continue working on <topic/project>' across projects, memories, tasks, notes, and episodes."""
        clean = (query or "").strip()
        words = [
            w.strip(".,!?:;()[]{}\"'").lower()
            for w in clean.split()
            if len(w.strip(".,!?:;()[]{}\"'")) >= 3 and w.lower() not in {"continue", "working", "the", "with", "about", "problem", "project", "ultron"}
        ]
        matched_project = None
        try:
            for proj in self.memory.list_projects() or []:
                pname = str(proj.get("name") or "").lower()
                if pname and any(w in pname for w in words):
                    matched_project = proj
                    break
            if matched_project is None and self.config.butler.active_project:
                matched_project = self.memory.get_project(self.config.butler.active_project)
        except Exception:
            matched_project = None

        topic_query = " ".join(words) or clean
        memories = self.memory.recall_subconscious(
            topic_query,
            limit=5,
            project_name=str(matched_project.get("name") or "") if matched_project else "",
            cross_project=True,
        )
        notes = self.memory.search_notes(topic_query, limit=4)
        tasks = [
            t for t in (self.memory.list_tasks(status="pending") or [])
            if any(w in str(t.get("title") or "").lower() for w in words)
        ][:5]
        episodes = self.memory.find_similar_episodes(topic_query, limit=3)
        sessions = [
            s for s in (self.memory.list_sessions(limit=15) or [])
            if any(w in (str(s.get("title") or "") + " " + str(s.get("summary") or "") + " " + str(s.get("topics") or "")).lower() for w in words)
        ][:3]
        return {
            "ok": bool(matched_project or memories or notes or tasks or episodes or sessions),
            "query": clean,
            "project": matched_project,
            "memories": memories,
            "notes": notes,
            "tasks": tasks,
            "episodes": episodes,
            "sessions": sessions,
        }

    def pulse(self) -> dict[str, Any]:
        """Run one situational awareness cycle and emit non-spam insights."""
        now = time.monotonic()
        snap: dict[str, Any] = {}
        try:
            snap = app_verifier.system_health_snapshot()
        except Exception:
            pass

        tasks = self.memory.list_tasks(status="pending")
        due = self.memory.due_schedules()
        insights: list[str] = []

        if snap:
            if snap.get("ram_percent", 0) >= 88:
                insights.append(f"High RAM pressure ({snap['ram_percent']}%)")
            if snap.get("cpu_percent", 0) >= 85:
                insights.append(f"Sustained CPU spike ({snap['cpu_percent']}%)")
            if snap.get("c_free_gb", 99) <= 8.0:
                import os

                drv = str(snap.get("drive") or (os.environ.get("SystemDrive", "C:") if os.name == "nt" else "/"))
                insights.append(f"Low {drv} disk space ({snap['c_free_gb']} GB free)")

        if due:
            insights.append(f"{len(due)} scheduled automation(s) due")

        try:
            for ep in self.memory.recurring_error_episodes(min_hits=2, limit=2):
                insights.append(
                    f"Recurring unresolved error ({ep['hits']}x): {ep['signature'][:80]}"
                )
        except Exception:
            pass

        # Periodic passive awareness note (at most once every 3 minutes)
        if insights:
            sig = " | ".join(insights)
            if sig != self._last_pulse_alert or (now - self._last_pulse_ts) > 180:
                self._last_pulse_alert = sig
                self._last_pulse_ts = now
                self.memory.log_subconscious_event("AWARENESS", sig)
        elif (now - self._last_pulse_ts) > 600:
            self._last_pulse_ts = now
            win_count = 0
            try:
                wins = win11_settings.list_open_windows(limit=15)
                win_count = len(wins.get("windows", [])) if wins.get("ok") else 0
            except Exception:
                pass
            proj_name = self.config.butler.active_project or "None"
            self.memory.log_subconscious_event(
                "PULSE",
                f"Nominal — {len(tasks)} pending task(s), {win_count} open window(s), active project: {proj_name}.",
            )

        return {
            "ok": True,
            "telemetry": snap,
            "pending_tasks": len(tasks),
            "due_schedules": len(due),
            "insights": insights,
        }

    def learn_fact(
        self,
        fact: str,
        kind: str = "fact",
        topic: str = "user",
        session_id: str = "default",
        project_name: str = "",
    ) -> dict[str, Any]:
        """Explicitly store a subconscious memory and index it in RAG."""
        if not isinstance(fact, str) or not fact.strip() or _looks_like_secret(fact):
            return {}
        rec = self.memory.upsert_subconscious_memory(
            kind,
            topic,
            fact,
            confidence=1.0,
            project_name=project_name,
            source_session_id=session_id,
        )
        self.rag.add_text_document(
            f"subconscious_{rec.get('id', 'manual')}", fact, collection="subconscious"
        )
        self.memory.log_subconscious_event("MEMORY", f"Stored: {fact}")
        return rec

    def status_summary(self) -> dict[str, Any]:
        """Return a readable summary of subconscious memories and recent cognitive feed."""
        mems = self.memory.list_subconscious(limit=20)
        feed = self.memory.list_subconscious_feed(limit=15)
        mem_lines = [
            f"- **#{m['id']}** `[{m['kind']}:{m['topic']}]` {m['fact']} *(seen {m['hits']}x)*"
            for m in mems[:12]
        ] or ["- *No subconscious memories learned yet. Talk naturally or use `remember preference ...`.*"]
        feed_lines = [
            f"- `[{f['category']}]` {f['message']} *({f['created_at']})*" for f in feed[:8]
        ] or ["- *Subconscious pulse standing by.*"]
        return {
            "ok": True,
            "memories": mems,
            "feed": feed,
            "message": (
                f"**ULTRON Subconscious Brain ({len(mems)} learned memories)**\n\n"
                "**Learned Preferences & Context:**\n"
                + "\n".join(mem_lines)
                + "\n\n**Recent Subconscious Stream:**\n"
                + "\n".join(feed_lines)
            ),
        }
