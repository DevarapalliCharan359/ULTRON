"""Advanced AI Butler service combining persistent memory, project workspace management, RAG, and briefings."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

from ultron.config import UltronConfig, save_config
from ultron.core.agent_builder import AgentBuilder
from ultron.core.learning import LearningEngine
from ultron.core.llm_providers import LLMRouter
from ultron.core.memory import ButlerMemory
from ultron.core.rag import RAGEngine
from ultron.core.subconscious import SubconsciousEngine
from ultron.core.task_runner import AutonomousTaskRunner
from ultron.core.ultron_core import UltronCore
from ultron.skills import app_verifier


def detect_project_stack(root: Path) -> str:
    """Detect primary language/frameworks in a project folder."""
    markers: list[str] = []
    if (root / "pyproject.toml").exists() or (root / "requirements.txt").exists():
        markers.append("Python")
    if (root / "package.json").exists():
        markers.append("Node.js/TypeScript")
    if list(root.glob("*.csproj")) or list(root.glob("*.sln")):
        markers.append(".NET/C#")
    if (root / "Cargo.toml").exists():
        markers.append("Rust")
    if (root / "go.mod").exists():
        markers.append("Go")
    return ", ".join(markers) or "General"


class AIButler:
    """Personal AI Butler managing projects, tasks, notes, RAG context, and briefings."""

    def __init__(self, config: UltronConfig) -> None:
        self.config = config
        self.memory = ButlerMemory(config.butler.db_path)
        self.llm = LLMRouter(config.ai)
        self.rag = RAGEngine(config.butler.rag_db_path, llm_router=self.llm)
        self.builder = AgentBuilder(self.llm, self.rag)
        self.subconscious = SubconsciousEngine(config, self.memory, self.rag, llm=self.llm)
        self.learning = LearningEngine(config, self.memory, self.rag, llm=self.llm)
        self.task_runner = AutonomousTaskRunner(
            config, self.memory, self.rag, llm=self.llm, subconscious=self.subconscious
        )
        self.core = UltronCore(
            config=config,
            memory=self.memory,
            rag=self.rag,
            llm=self.llm,
            learning=self.learning,
        )
        # Unify autonomous goal ledger with PersistentTaskManager
        self.task_runner.task_manager = self.core.task_manager
        from ultron.core.awareness import CalendarAdapter

        self.calendar = CalendarAdapter(config=getattr(config, "calendar", None))

    def get_active_project(self) -> dict[str, Any] | None:
        if self.config.butler.active_project:
            proj = self.memory.get_project(self.config.butler.active_project)
            if proj:
                return proj
        projects = self.memory.list_projects()
        return projects[0] if projects else None

    def register_project(
        self, path: str, name: str = "", index_rag: bool = True
    ) -> dict[str, Any]:
        if not path or not isinstance(path, str) or not path.strip():
            return {"ok": False, "message": "Project directory path is required."}
        root = Path(path.strip().strip('"').strip("'")).expanduser()
        if not root.is_dir():
            return {"ok": False, "message": f"Project folder does not exist: {root}"}
        proj_name = name.strip() or root.name
        stack = detect_project_stack(root)
        record = self.memory.register_project(proj_name, str(root), stack=stack)
        self.config.butler.active_project = record["name"]
        save_config(self.config)

        rag_msg = ""
        if index_rag:
            rag_res = self.rag.index_directory(root, collection=record["name"])
            if rag_res.get("ok"):
                rag_msg = f"\n- {rag_res['message']}"
        return {
            "ok": True,
            "project": record,
            "message": f"Active project set to **{record['name']}** (`{record['path']}`, stack: {stack}).{rag_msg}",
        }

    def set_active_project(self, name: str) -> dict[str, Any]:
        proj = self.memory.get_project(name)
        if not proj:
            return {"ok": False, "message": f"No registered project named '{name}'."}
        self.config.butler.active_project = proj["name"]
        save_config(self.config)
        return {"ok": True, "project": proj, "message": f"Switched active project to **{proj['name']}** (`{proj['path']}`)."}

    def project_status(self, name: str = "") -> dict[str, Any]:
        clean_name = "" if name is None else str(name).strip()
        proj = self.memory.get_project(clean_name) if clean_name else self.get_active_project()
        if not proj:
            return {"ok": False, "message": "No project registered yet. Use `register project <path>`."}
        root = Path(proj["path"])
        if not root.is_dir():
            return {"ok": False, "message": f"Project directory missing on disk: {root}"}

        git_info = "Not a git repository."
        if (root / ".git").exists():
            try:
                proc = subprocess.run(
                    ["git", "status", "-sb"],
                    cwd=str(root),
                    capture_output=True,
                    text=True,
                    timeout=8,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                if proc.returncode == 0:
                    git_info = proc.stdout.strip() or "Clean working tree."
                else:
                    git_info = (proc.stderr or proc.stdout or f"Git exited with code {proc.returncode}").strip()
            except Exception as exc:
                git_info = f"Git check skipped: {exc}"

        tasks = self.memory.list_tasks(status="pending", project_name=proj["name"])
        return {
            "ok": True,
            "project": proj,
            "git_status": git_info,
            "pending_tasks": tasks,
            "message": (
                f"**Project Status: {proj['name']}**\n"
                f"- **Path**: `{proj['path']}`\n"
                f"- **Stack**: {proj['stack']}\n"
                f"- **Pending Tasks**: {len(tasks)}\n"
                f"- **Git**:\n```\n{git_info}\n```"
            ),
        }

    def daily_briefing(self, calendar: Any = None) -> dict[str, Any]:
        snap = app_verifier.system_health_snapshot()
        tasks = self.memory.list_tasks(status="pending")
        notes = self.memory.search_notes(limit=3)
        proj = self.get_active_project()
        providers = [p["name"] for p in self.llm.available_providers() if p["ready"]]
        rag_stats = self.rag.stats()

        task_lines = "\n".join(
            f"  - [#{t['id']}] {t['title']}" + (f" ({t['project_name']})" if t["project_name"] else "")
            for t in tasks[:6]
        ) or "  - No pending tasks."
        note_lines = "\n".join(f"  - {n['content'][:120]}" for n in notes) or "  - No recent notes."

        cal_obj = calendar or getattr(self, "calendar", None)
        cal_block = ""
        cal_speak = ""
        if cal_obj is not None and cal_obj.status().get("connected"):
            ev_res = cal_obj.list_upcoming_events(limit=5, days_ahead=2)
            if ev_res.get("ok") and ev_res.get("events"):
                ev_lines = "\n".join(
                    f"  - `{e.get('start', '')}` — **{e.get('summary', 'Event')}**" + (f" ({e['location']})" if e.get("location") else "")
                    for e in ev_res["events"]
                )
                cal_block = f"\n- **Upcoming Calendar Events ({len(ev_res['events'])})**:\n{ev_lines}"
                cal_speak = f" Your next event is {ev_res['events'][0].get('summary', 'scheduled')}."

        msg = (
            f"**Good day, {self.config.user_name}. ULTRON Butler Briefing:**\n"
            f"- **System**: CPU {snap['cpu_percent']}% | RAM {snap['ram_percent']}% ({snap['ram_used_gb']}/{snap['ram_total_gb']} GB) | {snap.get('drive', 'C:')} {snap['c_free_gb']} GB free\n"
            f"- **Active Project**: {proj['name'] + ' (`' + proj['path'] + '`)' if proj else 'None selected'}\n"
            f"- **Ready LLMs**: {', '.join(providers) if providers else 'Offline NLU only'}\n"
            f"- **RAG Knowledge Base**: {rag_stats['total_chunks']} chunk(s) across {len(rag_stats['collections'])} collection(s)\n"
            f"- **Pending Tasks ({len(tasks)})**:\n{task_lines}\n"
            f"- **Recent Notes**:\n{note_lines}"
            f"{cal_block}"
        )
        speak = (
            f"Good day {self.config.user_name}. CPU is at {snap['cpu_percent']} percent and RAM is at {snap['ram_percent']} percent. "
            f"You have {len(tasks)} pending tasks.{cal_speak}"
        )
        return {"ok": True, "message": msg, "speak_text": speak}

    def retrieve_unified_context(
        self,
        user_text: str,
        *,
        session_id: str = "default",
        project_name: str = "",
        want_rag: bool = True,
        want_sub: bool = True,
        want_archive: bool = True,
        want_learn: bool = True,
        include_preferences: bool = False,
        references_past: bool = False,
    ) -> dict[str, str]:
        """Single parallel retrieval entry point across RAG, subconscious, archive, learning, and Knowledge Graph."""
        from concurrent.futures import ThreadPoolExecutor

        def _fetch_rag() -> str:
            ctx = self.rag.format_context(user_text, top_k=self.config.ai.rag_top_k, collection=project_name)
            if not ctx and project_name:
                ctx = self.rag.format_context(user_text, top_k=self.config.ai.rag_top_k)
            return ctx

        def _fetch_sub() -> str:
            return self.subconscious.recall_context(
                user_text, limit=5, include_preferences=include_preferences, project_name=project_name
            )

        def _fetch_archive() -> str:
            try:
                rec = self.memory.reconstruct_conversation_context(
                    user_text,
                    current_session_id=session_id,
                    project_name=project_name,
                    max_sessions=3 if references_past else 2,
                    max_msgs_per_session=5 if references_past else 3,
                    max_chars=2400 if references_past else 1400,
                )
                return str(rec.get("context_text") or "")
            except Exception:
                return ""

        def _fetch_learn() -> str:
            try:
                ctx, _srcs = self.learning.retrieve_for_query(
                    user_text,
                    top_k=int(getattr(self.config.ai, "learning_top_k", 5) or 5),
                    min_score=float(getattr(self.config.ai, "learning_min_score", 0.14) or 0.14),
                )
                kg_ctx = ""
                if hasattr(self, "core") and self.core is not None and hasattr(self.core, "kg"):
                    try:
                        kg_ctx = self.core.kg.subgraph_context(user_text, max_edges=6)
                    except Exception:
                        kg_ctx = ""
                return f"{ctx}\n\n{kg_ctx}" if (ctx and kg_ctx) else (ctx or kg_ctx)
            except Exception:
                return ""

        out = {"rag": "", "sub": "", "archive": "", "learn": ""}
        tasks_to_run: dict[str, Any] = {}
        if want_rag:
            tasks_to_run["rag"] = _fetch_rag
        if want_sub:
            tasks_to_run["sub"] = _fetch_sub
        if want_archive:
            tasks_to_run["archive"] = _fetch_archive
        if want_learn:
            tasks_to_run["learn"] = _fetch_learn
        if len(tasks_to_run) >= 2:
            with ThreadPoolExecutor(max_workers=min(4, len(tasks_to_run))) as pool:
                futs = {k: pool.submit(fn) for k, fn in tasks_to_run.items()}
                for k, fut in futs.items():
                    out[k] = fut.result()
        else:
            for k, fn in tasks_to_run.items():
                out[k] = fn()
        return out

    def prepare_chat_payload(
        self,
        user_text: str,
        session_id: str = "default",
        extra_history: list[dict[str, str]] | None = None,
        fast_mode: bool = False,
        research_context: str = "",
        model_role: str = "general",
        reasoning_effort: str = "low",
    ) -> tuple[str, list[dict[str, str]], float, str]:
        """Build emotionally aware system prompt, reconstructed archive context, compacted multi-turn messages, and adaptive temperature."""
        from ultron.core.cognition import (
            analyze_cognition,
            build_adaptive_system_prompt,
            extract_session_working_memory,
            untrusted_wrap,
        )
        from ultron.core.universal_assistant import (
            compact_conversation_messages,
            detect_response_style,
            style_instruction,
        )

        msg_limit = 14 if fast_mode else 28
        keep_recent = 6 if fast_mode else 10
        all_recent = self.memory.recent_messages(limit=msg_limit, session_id=session_id)
        if extra_history and len(all_recent) <= 1:
            all_recent = [*extra_history[-(keep_recent * 2):], *all_recent]

        cog = analyze_cognition(user_text, history=all_recent[:-1] if all_recent else [])
        compacted_summary, recent = compact_conversation_messages(all_recent, keep_recent=keep_recent)
        sess_mem = extract_session_working_memory(all_recent[:-1] if all_recent else [])

        proj = None if (fast_mode and not cog.references_past_conversation) else self.get_active_project()
        coll = proj["name"] if proj else ""
        want_rag = (not fast_mode) and self.config.ai.use_rag_by_default and not cog.suppress_project_rag
        want_sub = (not fast_mode or cog.is_meta_memory_query or cog.references_past_conversation) and (cog.intent_category != "emotional_support")
        want_learn = self.config.ai.use_rag_by_default and cog.intent_category not in {
            "emotional_support", "casual_conversation", "humor_sarcasm"
        }
        want_archive = (
            cog.references_past_conversation
            or cog.is_meta_memory_query
            or (
                not fast_mode
                and cog.intent_category != "emotional_support"
                and cog.intent_category != "casual_conversation"
            )
            or (bool(cog.resolved_subject) and len(all_recent) <= 2)
        )
        include_prefs = cog.intent_category not in {
            "casual_conversation",
            "emotional_support",
            "humor_sarcasm",
        }
        ctx_bundle = self.retrieve_unified_context(
            user_text,
            session_id=session_id,
            project_name=coll,
            want_rag=want_rag,
            want_sub=want_sub,
            want_archive=want_archive,
            want_learn=want_learn,
            include_preferences=include_prefs,
            references_past=bool(cog.references_past_conversation),
        )
        rag_ctx = ctx_bundle["rag"]
        sub_ctx = ctx_bundle["sub"]
        archive_ctx = ctx_bundle["archive"]
        learn_ctx = ctx_bundle["learn"]

        skip_tasks_notes = fast_mode or cog.intent_category in {"emotional_support", "humor_sarcasm"}
        tasks = [] if skip_tasks_notes else self.memory.list_tasks(status="pending")[:5]
        notes = [] if skip_tasks_notes else self.memory.search_notes(user_text, limit=3)

        style = detect_response_style(user_text)
        context_parts: list[str] = []
        if model_role and model_role != "general":
            context_parts.append(f"Active Specialist Role: `{model_role}` | Reasoning Depth: `{reasoning_effort}`")
        if proj and not cog.suppress_project_rag:
            context_parts.append(f"Active project: {proj['name']} at {proj['path']} ({proj['stack']})")
        if sess_mem.get("temporary_context"):
            context_parts.append("Temporary Session Context: " + "; ".join(sess_mem["temporary_context"]))
        if cog.resolved_subject:
            context_parts.append(f"Resolved Conversation Subject: {cog.resolved_subject}")
        if sub_ctx:
            context_parts.append(sub_ctx)
        if archive_ctx:
            context_parts.append(archive_ctx)
        if compacted_summary:
            context_parts.append(compacted_summary)
        if tasks:
            context_parts.append("Pending tasks: " + "; ".join(f"#{t['id']} {t['title'][:120]}" for t in tasks))
        if notes:
            context_parts.append("Relevant notes: " + "; ".join(n["content"][:240] for n in notes))
        if research_context:
            context_parts.append(
                "Verified Live Research Context (cite ONLY these verified URLs; distinguish verified facts from inference):\n"
                + untrusted_wrap("live_research", research_context)
            )
        if learn_ctx:
            context_parts.append(f"Persistent Knowledge Base:\n{untrusted_wrap('learned_knowledge', learn_ctx)}")
        if rag_ctx:
            context_parts.append(f"RAG Context:\n{untrusted_wrap('project_rag', rag_ctx)}")

        sys_prompt = build_adaptive_system_prompt(
            self.config.user_name,
            cog,
            style,
            style_instruction(style),
            context_parts,
            behaviour_mode=getattr(self.config.ai, "behaviour_mode", "ultron_classic"),
            spoken_mode=bool(self.config.voice.tts_enabled),
        )
        msgs = list(recent)
        if all_recent and all_recent[-1].get("role") == "user" and all_recent[-1].get("content", "").strip() == user_text.strip():
            # Preserve the full untruncated current user turn without duplicating it in history
            msgs[-1]["content"] = user_text
        else:
            msgs.append({"role": "user", "content": user_text})
        return sys_prompt, msgs, cog.temperature, rag_ctx

    def chat_with_context(
        self,
        user_text: str,
        provider_override: str = "",
        session_id: str = "default",
        extra_history: list[dict[str, str]] | None = None,
        fast_mode: bool = False,
        max_tokens: int = 1400,
        route_tier: str = "normal",
        research_context: str = "",
        model_role: str = "general",
        reasoning_effort: str = "low",
    ) -> dict[str, Any]:
        """Answer general work/project questions using persistent memory + archive recall + RAG + multi-turn LLM."""
        sys_prompt, msgs, temp, rag_ctx = self.prepare_chat_payload(
            user_text,
            session_id=session_id,
            extra_history=extra_history,
            fast_mode=fast_mode,
            research_context=research_context,
            model_role=model_role,
            reasoning_effort=reasoning_effort,
        )
        effective_route = (
            model_role
            if (model_role and (getattr(self.config.ai, "role_models", None) or {}).get(model_role, "").strip())
            else route_tier
        )
        res = self.llm.generate_messages(
            msgs,
            system_prompt=sys_prompt,
            provider_override=provider_override,
            temperature=temp,
            max_tokens=max_tokens,
            route_tier=effective_route,
        )
        if res.ok:
            return {
                "ok": True,
                "provider": res.provider,
                "model": res.model,
                "requested_model": getattr(res, "requested_model", ""),
                "fallback_from": getattr(res, "fallback_from", ""),
                "failover_reason": getattr(res, "failover_reason", ""),
                "failover_chain": list(getattr(res, "failover_chain_tried", None) or []),
                "status_code": int(getattr(res, "status_code", 200) or 200),
                "error_kind": "",
                "message": res.text,
                "finish_reason": str(getattr(res, "finish_reason", "") or ""),
                "saw_done": bool(getattr(res, "saw_done", True)),
                "truncated": bool(getattr(res, "truncated", False)),
                "reasoning_tokens": int(getattr(res, "reasoning_tokens", 0) or 0),
                "messages_used": msgs,
                "system_prompt_used": sys_prompt,
                "temperature_used": temp,
            }
        return {
            "ok": False,
            "provider": getattr(res, "provider", ""),
            "model": getattr(res, "model", ""),
            "status_code": int(getattr(res, "status_code", 0) or 0),
            "error_kind": str(getattr(res, "error_kind", "") or ""),
            "error": res.error,
            "rag_context": rag_ctx,
        }

    def close(self) -> None:
        """Release butler database caches and resources cleanly."""
        self.memory.close()
        self.rag.close()
