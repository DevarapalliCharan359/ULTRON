"""Autonomous ReAct Goal Planning & Task Execution Engine for ULTRON."""

from __future__ import annotations

import json
import re
import uuid
from pathlib import Path
from typing import Any, Callable

from ultron.config import UltronConfig
from ultron.core.agent_builder import AgentBuilder
from ultron.core.llm_providers import extract_json_object
from ultron.core.memory import ButlerMemory
from ultron.core.rag import RAGEngine
from ultron.core.safety import PendingAction, RiskLevel, check_command_safety, eval_safe_math
from ultron.core.subconscious import SubconsciousEngine
from ultron.skills import (
    app_verifier,
    audio_devices,
    data_processor,
    edge_browser,
    mcp_client,
    web_agent,
    win11_settings,
)

TOOL_CATALOG_PROMPT = """Available tools (pick ONE per step):
- web_surf_qa: {"question": "..."} -> Fast internet search + synthesis with clean summary and sources.
- web_search: {"query": "..."} -> Search the web for links & snippets.
- fetch_webpage: {"url": "https://..."} -> Fetch readable content from an HTTPS webpage.
- system_health: {} -> Get Windows 11 CPU, RAM, disk, and top memory processes.
- list_windows: {} -> List open Windows 11 application windows.
- find_files: {"query": "..."} -> Find local files on Desktop/Documents/Downloads/active project.
- screenshot_ocr: {} -> Capture screenshot and extract screen text via OCR/vision.
- rag_query: {"query": "..."} -> Search indexed project codebase and PDF/DOCX documents.
- rag_index: {"path": "..."} -> Index a folder into ULTRON's RAG knowledge base.
- project_status: {} -> Inspect active project git status, stack, and pending tasks.
- project_run_tests: {} -> Run unit tests in the active registered project.
- audit_code: {"code": "..."} -> Run static AST bug & security audit on Python code.
- profile_data: {"path": "..."} -> Profile a local CSV, TSV, JSON, or Excel dataset cleanly.
- verify_app: {"target": "..."} -> Inspect an installed/running app and its Authenticode signature.
- math_eval: {"expr": "..."} -> Deterministically evaluate an arithmetic math expression.
- add_task: {"title": "..."} -> Add a persistent to-do task in Butler memory.
- complete_task: {"ref": "..."} -> Mark a task done by ID or title substring.
- list_tasks: {} -> List pending tasks.
- add_note: {"content": "..."} -> Save a note to Butler memory & RAG.
- recall_notes: {"query": "..."} -> Search saved notes.
- subconscious_learn: {"fact": "...", "kind": "fact|preference"} -> Save a long-term subconscious memory.
- read_clipboard: {} -> Read Windows clipboard text.
- write_report: {"filename": "report.md", "content": "..."} -> Save a report/document in outputs/tasks/.
- open_edge: {"url": "https://..."} -> Open an HTTPS URL in the user's Microsoft Edge profile.
- open_app: {"target": "..."} -> Launch an application, Windows Settings page, or website.
- set_volume: {"percent": 50} -> Set Windows 11 master volume (0-100).
- set_brightness: {"percent": 70} -> Set screen brightness (0-100).
- set_theme: {"dark": true} -> Switch Windows 11 dark/light mode.
- network_status: {} -> Check Wi-Fi / network / IP status.
- mcp_list: {} -> List configured MCP servers.
- mcp_call: {"server": "...", "tool": "...", "arguments": {...}} -> Call a read/query MCP tool.
"""


class AutonomousTaskRunner:
    """Executes open-ended multi-step user goals with Plan -> Act -> Observe -> Verify iterations."""

    def __init__(
        self,
        config: UltronConfig,
        memory: ButlerMemory,
        rag: RAGEngine,
        llm: Any,
        subconscious: SubconsciousEngine,
        task_manager: Any = None,
    ) -> None:
        self.config = config
        self.memory = memory
        self.rag = rag
        self.llm = llm
        self.subconscious = subconscious
        self.task_manager = task_manager
        self._private_email_accessed = False

    def run_goal(
        self,
        goal: str,
        on_progress: Callable[[dict[str, Any]], None] | None = None,
        max_steps: int = 6,
        cancel_event: Any = None,
    ) -> dict[str, Any]:
        """Autonomously plan, execute tools, observe outputs, and complete a multi-step goal."""
        max_steps = max(1, min(20, int(max_steps)))
        if not goal or not isinstance(goal, str) or not goal.strip():
            return {"ok": False, "goal": "", "summary": "Goal is required.", "steps": []}
        clean_goal = goal.strip()
        if check_command_safety(clean_goal) == RiskLevel.BLOCKED:
            return {
                "ok": False,
                "status": "blocked",
                "message": "Blocked: autonomous goal contains a destructive Windows system pattern.",
                "plan": [],
                "steps": [],
                "artifacts": [],
                "sources": [],
            }

        run_id = str(uuid.uuid4())[:8]
        self._private_email_accessed = False
        self.memory.create_goal_run(run_id, clean_goal, plan=[])
        if self.task_manager is not None:
            try:
                from ultron.core.planning import PlanStep, TaskPlan

                self.task_manager.create_task(
                    clean_goal,
                    TaskPlan(objective=clean_goal, steps=[PlanStep(step_id="goal_exec", title=clean_goal[:90], tool="autonomous_runner")]),
                    task_type="autonomous_goal",
                    task_id=run_id,
                )
            except Exception:
                pass
        self.memory.log_subconscious_event("GOAL", f"Started autonomous goal #{run_id}: {clean_goal[:90]}")

        if self.llm is not None and hasattr(self.llm, "has_fast_llm") and self.llm.has_fast_llm():
            res = self._run_llm_react_loop(run_id, clean_goal, on_progress=on_progress, max_steps=max_steps, cancel_event=cancel_event)
        else:
            res = self._run_deterministic_plan(run_id, clean_goal, on_progress=on_progress, cancel_event=cancel_event)
        if self.task_manager is not None:
            try:
                st = str(res.get("status") or ("completed" if res.get("ok") else "failed"))
                if st == "cancelled":
                    self.task_manager.cancel_task(run_id, reason="Autonomous goal cancelled.")
                else:
                    self.task_manager.record_step_result(
                        run_id,
                        "goal_exec",
                        ok=bool(res.get("ok")),
                        summary=str(res.get("message") or "")[:300],
                        idempotency_key=f"goal:{run_id}",
                    )
            except Exception:
                pass
        return res

    def _emit_progress(
        self,
        on_progress: Callable[[dict[str, Any]], None] | None,
        run_id: str,
        goal: str,
        status: str,
        plan: list[str],
        steps: list[dict[str, Any]],
    ) -> None:
        self.memory.update_goal_run(run_id, status=status, plan=plan, steps=steps)
        if on_progress is not None:
            try:
                on_progress(
                    {
                        "run_id": run_id,
                        "goal": goal,
                        "status": status,
                        "plan": list(plan),
                        "steps": list(steps),
                    }
                )
            except Exception:
                pass

    def _run_llm_react_loop(
        self,
        run_id: str,
        goal: str,
        on_progress: Callable[[dict[str, Any]], None] | None,
        max_steps: int,
        cancel_event: Any = None,
    ) -> dict[str, Any]:
        sub_ctx = self.subconscious.recall_context(goal, limit=6)
        proj = None
        if self.config.butler.active_project:
            proj = self.memory.get_project(self.config.butler.active_project)
        proj_info = (
            f"Active Project: {proj['name']} ({proj['path']}, stack: {proj['stack']})"
            if proj
            else "Active Project: None"
        )

        system_prompt = (
            "You are ULTRON's Autonomous Execution Engine. Complete the user's goal by choosing one tool at a time, "
            "inspecting observations, verifying completion, and producing a concise final result.\n\n"
            f"{TOOL_CATALOG_PROMPT}\n"
            "Always respond with ONLY a single JSON object:\n"
            '- To invoke a tool: {"thought": "...", "plan": ["step 1", "step 2"], "tool": "tool_name", "args": {...}}\n'
            '- When goal is verified complete: {"thought": "...", "plan": [...], "done": true, "answer": "Final polished summary..."}\n'
        )

        scratchpad: list[str] = [
            f"Goal: {goal}",
            proj_info,
        ]
        if sub_ctx:
            scratchpad.append(sub_ctx)
        past_eps = self.memory.find_similar_episodes(goal, limit=3)
        if past_eps:
            ep_lines = [
                f"- [{e.get('category', 'episode')}] {e.get('signature', '')[:80]} -> {e.get('resolution', '')[:140]}"
                for e in past_eps
            ]
            scratchpad.append("Past Resolved Episodes:\n" + "\n".join(ep_lines))

        plan: list[str] = []
        steps: list[dict[str, Any]] = []
        artifacts: list[str] = []
        sources: list[str] = []
        seen_calls: set[str] = set()
        json_retries = 0
        final_answer = ""
        llm_aborted = False

        for idx in range(1, max_steps + 1):
            if cancel_event is not None and cancel_event.is_set():
                msg = f"Autonomous goal #{run_id} cancelled after {len(steps)} step(s)."
                self.memory.update_goal_run(run_id, status="cancelled", plan=plan, steps=steps, final_reply=msg)
                self._emit_progress(on_progress, run_id, goal, "cancelled", plan, steps)
                return {
                    "ok": False,
                    "run_id": run_id,
                    "goal": goal,
                    "status": "cancelled",
                    "plan": plan,
                    "steps": steps,
                    "message": msg,
                    "speak_text": "Autonomous task stopped.",
                    "artifacts": artifacts,
                    "sources": sources,
                }
            prompt = "\n\n".join(scratchpad) + f"\n\nStep {idx}/{max_steps} decision (JSON only):"
            res = self.llm.generate(prompt, system_prompt=system_prompt, temperature=0.1, max_tokens=700)
            if not res.ok:
                llm_aborted = True
                break
            parsed = extract_json_object(res.text)
            if not parsed:
                if json_retries < 1 and idx < max_steps:
                    json_retries += 1
                    scratchpad.append(
                        f"Step {idx} Format Error: Response was not valid JSON. Output ONLY one JSON object with 'tool' or 'done'."
                    )
                    continue
                final_answer = res.text.strip()
                break

            if isinstance(parsed.get("plan"), list) and parsed["plan"]:
                plan = [str(p) for p in parsed["plan"][:8]]

            if parsed.get("done"):
                final_answer = str(parsed.get("answer", "")).strip()
                break

            tool_name = str(parsed.get("tool", "")).strip()
            args = parsed.get("args") if isinstance(parsed.get("args"), dict) else {}
            thought = str(parsed.get("thought", "")).strip()
            if not tool_name:
                final_answer = str(parsed.get("answer", res.text)).strip()
                break

            call_sig = f"{tool_name}:{json.dumps(args, sort_keys=True)}"
            if call_sig in seen_calls:
                scratchpad.append(f"Step {idx}: Repeated identical tool call {tool_name}; finish with what you observed.")
                continue
            seen_calls.add(call_sig)

            step_rec: dict[str, Any] = {
                "step": idx,
                "tool": tool_name,
                "args": args,
                "thought": thought,
                "status": "running",
                "summary": "",
            }
            steps.append(step_rec)
            self._emit_progress(on_progress, run_id, goal, "running", plan, steps)

            tool_out = self._execute_tool(tool_name, args)
            obs = str(tool_out.get("observation") or tool_out.get("message") or "")
            ok_step = bool(tool_out.get("ok", True))
            step_rec["status"] = "done" if ok_step else "error"
            step_rec["summary"] = obs[:260]
            artifacts.extend(tool_out.get("artifacts") or [])
            for src in tool_out.get("sources") or []:
                if src not in sources:
                    sources.append(src)

            recovery_hint = ""
            if not ok_step:
                self.memory.record_episode(
                    "react_tool_error",
                    f"{tool_name}: {obs[:140]}",
                    f"Tool '{tool_name}' failed; select a valid alternative tool from TOOL_CATALOG_PROMPT or fix args.",
                    ok=False,
                )
                recovery_hint = "\nRecovery Hint: The previous tool failed. Pick a valid tool from TOOL_CATALOG_PROMPT or adjust arguments."

            scratchpad.append(
                f"Step {idx} Thought: {thought}\nCalled: {tool_name}({json.dumps(args)})\nObservation:\n{obs[:1800]}{recovery_hint}"
            )
            self._emit_progress(on_progress, run_id, goal, "running", plan, steps)

        if not final_answer:
            if not llm_aborted and steps and self.llm is not None and hasattr(self.llm, "has_fast_llm") and self.llm.has_fast_llm():
                synth = self.llm.generate(
                    "Synthesize a clear final response summarizing what was completed for the user's goal:\n\n"
                    + "\n\n".join(scratchpad[-5:]),
                    system_prompt="You are ULTRON. Be direct, accurate, and concise.",
                    max_tokens=800,
                )
                final_answer = synth.text.strip() if synth.ok and synth.text.strip() else ""
            if not final_answer:
                if steps:
                    final_answer = "\n\n".join(
                        f"**Step {s['step']} (`{s['tool']}`)**: {s['summary']}" for s in steps
                    )
                else:
                    return self._run_deterministic_plan(run_id, goal, on_progress=on_progress)

        all_failed = bool(steps) and all(s.get("status") != "done" for s in steps) and llm_aborted
        final_status = "failed" if all_failed else "completed"
        self.memory.update_goal_run(run_id, status=final_status, plan=plan, steps=steps, final_reply=final_answer)
        self.memory.log_subconscious_event("GOAL", f"{final_status.title()} goal #{run_id} in {len(steps)} step(s).")
        self._emit_progress(on_progress, run_id, goal, final_status, plan, steps)

        trace_lines = "\n".join(
            f"- **Step {s['step']} (`{s['tool']}`)**: {'OK' if s['status'] == 'done' else 'Note'}"
            for s in steps
        )
        full_msg = f"{final_answer}\n\n" + (f"**Autonomous Execution ({len(steps)} steps):**\n{trace_lines}" if trace_lines else "")
        return {
            "ok": not all_failed,
            "run_id": run_id,
            "goal": goal,
            "status": final_status,
            "plan": plan,
            "steps": steps,
            "message": full_msg.strip(),
            "speak_text": final_answer[:320],
            "artifacts": artifacts,
            "sources": sources,
        }

    def _run_deterministic_plan(
        self,
        run_id: str,
        goal: str,
        on_progress: Callable[[dict[str, Any]], None] | None,
        cancel_event: Any = None,
    ) -> dict[str, Any]:
        """Decompose and execute multi-step goals deterministically without requiring an external LLM key."""
        clauses = [
            c.strip()
            for c in re.split(
                r"\s*(?:and\s+then|;\s*then|;|,\s*then|"
                r"\band\s+(?=(?:save|write|export|create|add|check|list|show|run|open|find|locate|capture|read|remember|summarize|organize|set|enable|disable|tell)\b))\s*",
                goal,
                flags=re.IGNORECASE,
            )
            if c.strip()
        ]
        if not clauses:
            clauses = [goal]

        planned_ops: list[tuple[str, str, dict[str, Any]]] = []
        save_report_requested = bool(re.search(r"\b(?:save|write|export|create)\s+(?:a\s+)?(?:report|summary|file|doc|cheatsheet|cheat\s*sheet)\b", goal, re.IGNORECASE))
        pending_action: PendingAction | None = None
        seen_themes: set[str] = set()
        extra_confirm_notes: list[str] = []

        for clause in clauses:
            cl = clause.lower().strip()
            if re.search(r"\b(?:turn|switch)\s+off\s+dark\s+(?:mode|theme)\b|\bdisable\s+dark\s+(?:mode|theme)\b|\blight\s+(?:mode|theme)\b", cl):
                seen_themes.add("light")
            elif re.search(r"\b(?:dark\s+(?:mode|theme)|(?:turn|switch)\s+off\s+light\s+(?:mode|theme)\b|\bdisable\s+light\s+(?:mode|theme)\b)", cl):
                seen_themes.add("dark")
        if "dark" in seen_themes and "light" in seen_themes:
            contradiction_msg = "Contradictory theme instructions detected (`Dark` vs `Light` mode) in the same goal — nothing was changed."
            self.memory.update_goal_run(run_id, status="blocked", plan=[], steps=[], final_reply=contradiction_msg)
            self._emit_progress(on_progress, run_id, goal, "blocked", [], [])
            return {
                "ok": False,
                "run_id": run_id,
                "goal": goal,
                "status": "blocked",
                "plan": [],
                "steps": [],
                "message": contradiction_msg,
                "speak_text": contradiction_msg,
                "artifacts": [],
                "sources": [],
                "pending_action": None,
            }

        for clause in clauses:
            cl = clause.lower().strip()
            if re.search(r"\b(?:system\s+health|cpu|ram|disk\s+space|pc\s+health|slow\s+pc|slow\s+computer|diagnose\s+(?:pc|system|performance))\b", cl):
                planned_ops.append(("Check Windows 11 system health", "system_health", {}))
            elif re.search(r"\b(?:open\s+windows|list\s+windows)\b", cl):
                planned_ops.append(("List open application windows", "list_windows", {}))
            elif re.search(r"\b(?:screenshot|look\s+at\s+screen|read\s+screen|capture\s+screen)\b", cl):
                planned_ops.append(("Capture & read screen", "screenshot_ocr", {}))
            elif re.search(r"\b(?:clipboard)\b", cl):
                planned_ops.append(("Read Windows clipboard", "read_clipboard", {}))
            elif re.search(r"\b(?:project\s+status|git\s+status)\b", cl):
                planned_ops.append(("Inspect active project status", "project_status", {}))
            elif re.search(r"\b(?:run\s+tests|run\s+project\s+tests|test\s+project)\b", cl):
                planned_ops.append(("Run active project unit tests", "project_run_tests", {}))
            elif m_find := re.search(r"\b(?:find|locate|search)\s+files?\s+(?:named\s+|for\s+|matching\s+)?(.+)$", clause, re.IGNORECASE):
                planned_ops.append((f"Search local files for '{m_find.group(1).strip()}'", "find_files", {"query": m_find.group(1).strip()}))
            elif m_task := re.search(r"\b(?:add|create)\s+(?:a\s+)?(?:task|todo)\s+(?:to\s+)?(.+)$", clause, re.IGNORECASE):
                planned_ops.append((f"Add Butler task: {m_task.group(1).strip()}", "add_task", {"title": m_task.group(1).strip()}))
            elif re.search(r"\b(?:list|show)\s+(?:my\s+)?tasks\b", cl):
                planned_ops.append(("List pending tasks", "list_tasks", {}))
            elif m_note := re.search(r"\b(?:save\s+(?:a\s+)?note|remember(?:\s+that)?)\s+(.+)$", clause, re.IGNORECASE):
                planned_ops.append((f"Save note to Butler memory", "add_note", {"content": m_note.group(1).strip()}))
            elif re.search(r"\b(?:rag|codebase|docs)\b", cl):
                planned_ops.append((f"Search RAG index for '{clause}'", "rag_query", {"query": clause}))
            elif re.search(r"\b(?:subconscious|what\s+do\s+you\s+know)\b", cl):
                planned_ops.append(("Recall subconscious knowledge", "subconscious_recall", {"query": clause}))
            elif re.search(r"\b(?:save|write|export|create)\s+(?:a\s+)?(?:report|summary|file|doc|cheatsheet|cheat\s*sheet)\b", cl):
                # Handled after gathering earlier observations
                continue
            elif re.search(r"\b(?:network\s+status|wifi\s+status|wi-?fi|ip\s+address|internet\s+connection)\b", cl):
                planned_ops.append(("Check Windows 11 network status", "network_status", {}))
            elif re.search(r"\b(?:organize\s+downloads|dark\s+mode|light\s+mode)\b", cl):
                if "organize" in cl:
                    cand_act = PendingAction(
                        action_id=str(uuid.uuid4())[:8],
                        title="Organize Downloads folder",
                        description="Finalize autonomous goal by organizing Downloads subfolders.",
                        risk=RiskLevel.CONFIRM,
                        executor=win11_settings.organize_downloads,
                    )
                else:
                    use_dark = ("dark" in cl) and not bool(
                        re.search(r"\b(?:turn|switch)\s+off\s+dark\b|\bdisable\s+dark\b", cl)
                    )
                    cand_act = PendingAction(
                        action_id=str(uuid.uuid4())[:8],
                        title=f"Switch Windows 11 to {'Dark' if use_dark else 'Light'} Mode",
                        description="Update Windows 11 app and system theme.",
                        risk=RiskLevel.CONFIRM,
                        executor=lambda d=use_dark: win11_settings.set_theme_mode(d),
                    )
                if pending_action is None:
                    pending_action = cand_act
                else:
                    extra_confirm_notes.append(f"Note: Secondary confirmation action queued separately — run `{cand_act.title}` individually.")
            else:
                planned_ops.append((f"Research online: {clause}", "web_surf_qa", {"question": clause}))

        if not planned_ops and save_report_requested:
            planned_ops.append((f"Research online: {goal}", "web_surf_qa", {"question": goal}))
        if not planned_ops:
            planned_ops.append((f"Research & evaluate: {goal}", "web_surf_qa", {"question": goal}))

        plan = [title for title, _, _ in planned_ops]
        if save_report_requested:
            plan.append("Write output report to outputs/tasks/")

        steps: list[dict[str, Any]] = []
        artifacts: list[str] = []
        sources: list[str] = []
        outputs: list[str] = []

        for idx, (title, tool_name, args) in enumerate(planned_ops, 1):
            if cancel_event is not None and cancel_event.is_set():
                msg = f"Autonomous goal #{run_id} cancelled after {len(steps)} step(s)."
                self.memory.update_goal_run(run_id, status="cancelled", plan=plan, steps=steps, final_reply=msg)
                self._emit_progress(on_progress, run_id, goal, "cancelled", plan, steps)
                return {
                    "ok": False,
                    "run_id": run_id,
                    "goal": goal,
                    "status": "cancelled",
                    "plan": plan,
                    "steps": steps,
                    "message": msg,
                    "speak_text": "Autonomous task stopped.",
                    "artifacts": artifacts,
                    "sources": sources,
                }
            step_rec: dict[str, Any] = {
                "step": idx,
                "title": title,
                "tool": tool_name,
                "args": args,
                "status": "running",
                "summary": "",
            }
            steps.append(step_rec)
            self._emit_progress(on_progress, run_id, goal, "running", plan, steps)

            res = self._execute_tool(tool_name, args)
            obs = str(res.get("observation") or res.get("message") or "")
            step_rec["status"] = "done" if res.get("ok", True) else "error"
            step_rec["summary"] = obs[:260]
            outputs.append(f"### Step {idx}: {title}\n{obs}")
            artifacts.extend(res.get("artifacts") or [])
            for src in res.get("sources") or []:
                if src not in sources:
                    sources.append(src)
            self._emit_progress(on_progress, run_id, goal, "running", plan, steps)

        if save_report_requested:
            slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", goal.lower()).strip("_")[:40] or "ultron_report"
            report_body = f"# ULTRON Autonomous Task Report\n\n**Goal:** {goal}\n\n" + "\n\n".join(outputs)
            rep_step = {
                "step": len(steps) + 1,
                "title": "Write output report to outputs/tasks/",
                "tool": "write_report",
                "args": {"filename": f"{slug}_{run_id}.md"},
                "status": "running",
                "summary": "",
            }
            steps.append(rep_step)
            rep_res = self._execute_tool("write_report", {"filename": f"{slug}_{run_id}.md", "content": report_body})
            rep_step["status"] = "done" if rep_res.get("ok") else "error"
            rep_step["summary"] = rep_res.get("observation", "")[:260]
            outputs.append(f"### Step {len(steps)}: Report Saved\n{rep_res.get('observation', '')}")
            artifacts.extend(rep_res.get("artifacts") or [])

        final_status = "awaiting_confirmation" if pending_action and self.config.require_confirmation else "completed"
        if pending_action and not self.config.require_confirmation:
            act_res = pending_action.executor()
            outputs.append(f"### Final System Step\n{act_res.get('message', 'Completed.')}")
            pending_action = None
        if extra_confirm_notes:
            outputs.extend(extra_confirm_notes)

        final_msg = f"**Autonomous Goal (`#{run_id}`): {goal}**\n\n" + "\n\n".join(outputs)
        self.memory.update_goal_run(run_id, status=final_status, plan=plan, steps=steps, final_reply=final_msg)
        self.memory.log_subconscious_event("GOAL", f"{final_status.title()} autonomous goal #{run_id} ({len(steps)} steps).")
        self._emit_progress(on_progress, run_id, goal, final_status, plan, steps)

        return {
            "ok": True,
            "run_id": run_id,
            "goal": goal,
            "status": final_status,
            "plan": plan,
            "steps": steps,
            "message": final_msg,
            "speak_text": f"Completed {len(steps)} autonomous steps for {goal[:80]}.",
            "artifacts": artifacts,
            "sources": sources,
            "pending_action": pending_action if self.config.require_confirmation else None,
        }

    def _execute_tool(self, tool_name: str, args: dict[str, Any]) -> dict[str, Any]:
        """Dispatch a typed autonomous tool safely and return standardized observation."""
        aliases = {
            "run_tests": "project_run_tests",
            "test_project": "project_run_tests",
            "search_web": "web_search",
            "web_qa": "web_surf_qa",
            "read_screen": "screenshot_ocr",
            "capture_screen": "screenshot_ocr",
            "check_health": "system_health",
            "get_clipboard": "read_clipboard",
            "save_report": "write_report",
            "open_url": "open_edge",
        }
        tool_name = aliases.get(tool_name, tool_name)
        try:
            if check_command_safety(json.dumps(args, ensure_ascii=False)) == RiskLevel.BLOCKED:
                return {"ok": False, "observation": "Blocked: destructive command parameters rejected."}

            # Chitti-inspired privacy isolation: after reading private email in a goal run, block outbound web requests
            if getattr(self, "_private_email_accessed", False) and tool_name in {"web_surf_qa", "web_search", "fetch_webpage", "open_edge"}:
                return {
                    "ok": False,
                    "observation": "Blocked for privacy: web requests cannot run after reading inbox email in the same goal run. Start a fresh request for web tasks.",
                }

            if tool_name == "read_inbox":
                from ultron.skills import email_skill

                res = email_skill.read_recent_emails(self.config.email, limit=5)
                if res.get("ok"):
                    self._private_email_accessed = True
                return {"ok": bool(res.get("ok")), "observation": str(res.get("message", ""))}
            if tool_name == "web_surf_qa":
                q = str(args.get("question") or args.get("query") or "")
                res = web_agent.answer_with_web_surf(q, self.config.web, llm_router=self.llm, user_name=self.config.user_name)
                return {
                    "ok": bool(res.get("ok")),
                    "observation": str(res.get("message", "")),
                    "sources": list(res.get("sources") or []),
                }

            if tool_name == "web_search":
                q = str(args.get("query", ""))
                res = web_agent.web_search(q, self.config.web, max_results=4)
                srcs = [h.get("url", "") for h in res.get("results", []) if h.get("url")]
                return {"ok": bool(res.get("ok")), "observation": str(res.get("message", "")), "sources": srcs}

            if tool_name == "fetch_webpage":
                url = str(args.get("url", ""))
                res = web_agent.fetch_webpage(url, self.config.web, max_chars=2500)
                return {
                    "ok": bool(res.get("ok")),
                    "observation": str(res.get("message", "")),
                    "sources": [res["url"]] if res.get("url") else [],
                }

            if tool_name == "system_health":
                import os

                snap = app_verifier.system_health_snapshot()
                drv = os.environ.get("SystemDrive", "C:") if os.name == "nt" else "/"
                msg = (
                    f"CPU {snap['cpu_percent']}% | RAM {snap['ram_percent']}% "
                    f"({snap['ram_used_gb']}/{snap['ram_total_gb']} GB) | {drv} {snap['c_free_gb']} GB free"
                )
                return {"ok": True, "observation": msg}

            if tool_name == "list_windows":
                res = win11_settings.list_open_windows()
                return {"ok": bool(res.get("ok")), "observation": str(res.get("message", ""))}

            if tool_name == "find_files":
                q = str(args.get("query", ""))
                extra = []
                if self.config.butler.active_project:
                    p = self.memory.get_project(self.config.butler.active_project)
                    if p:
                        extra.append(p["path"])
                res = win11_settings.find_local_files(q, extra_dirs=extra)
                return {"ok": bool(res.get("ok")), "observation": str(res.get("message", ""))}

            if tool_name == "screenshot_ocr":
                shot = win11_settings.capture_screenshot(self.config.output_dir)
                if not shot.get("ok"):
                    return {"ok": False, "observation": str(shot.get("message", ""))}
                p = shot["file_path"]
                txt = win11_settings.ocr_image(p)
                return {"ok": True, "observation": txt or f"Captured screenshot: {p}", "artifacts": [p]}

            if tool_name == "rag_query":
                q = str(args.get("query", ""))
                hits = self.rag.query(q, top_k=4, collection=self.config.butler.active_project)
                if not hits and self.config.butler.active_project:
                    hits = self.rag.query(q, top_k=4)
                obs = "\n".join(f"- {h['source_path']}: {h['content'][:320]}" for h in hits) or "No RAG matches found."
                return {"ok": True, "observation": obs}

            if tool_name == "rag_index":
                res = self.rag.index_directory(str(args.get("path", "")))
                return {"ok": bool(res.get("ok")), "observation": str(res.get("message", ""))}

            if tool_name == "project_status":
                proj = self.memory.get_project(self.config.butler.active_project) if self.config.butler.active_project else None
                if not proj:
                    projs = self.memory.list_projects()
                    proj = projs[0] if projs else None
                if not proj:
                    return {"ok": False, "observation": "No registered project found."}
                tasks = self.memory.list_tasks(status="pending", project_name=proj["name"])
                return {
                    "ok": True,
                    "observation": f"Project {proj['name']} at {proj['path']} ({proj['stack']}), {len(tasks)} pending task(s).",
                }

            if tool_name == "project_run_tests":
                proj = self.memory.get_project(self.config.butler.active_project) if self.config.butler.active_project else None
                if not proj:
                    return {"ok": False, "observation": "No active project registered."}
                res = AgentBuilder.run_project_tests(proj["path"])
                return {"ok": bool(res.get("ok")), "observation": str(res.get("message", ""))}

            if tool_name == "audit_code":
                raw_code = str(args.get("code", ""))
                clean = re.sub(r"^```(?:python)?\s*|\s*```$", "", raw_code.strip(), flags=re.IGNORECASE).strip()
                if not clean:
                    return {"ok": False, "observation": "Provide non-empty Python code to audit."}
                issues = AgentBuilder.audit_python_code(clean)
                obs = "; ".join(issues) if issues else "No static AST or syntax issues found."
                return {"ok": True, "observation": obs}

            if tool_name == "profile_data":
                res = data_processor.profile_dataset(str(args.get("path", "")), str(self.config.output_dir))
                if not res.get("ok"):
                    return {"ok": False, "observation": str(res.get("message", "Could not profile dataset."))}
                summary = (
                    f"{res.get('kind', 'data')}: {res.get('rows', res.get('lines', 0))} rows/lines, "
                    f"cols={res.get('column_names', [])}"
                )
                return {"ok": True, "observation": summary}

            if tool_name == "verify_app":
                res = app_verifier.verify_app(str(args.get("target", "")))
                if not res.get("ok"):
                    return {"ok": False, "observation": str(res.get("message", "Application not found or empty target."))}
                return {
                    "ok": True,
                    "observation": f"Verified `{res.get('target')}` (exe={res.get('executable_path') or 'registry/process'}, sha256={res.get('sha256', '')[:16]})",
                }

            if tool_name == "math_eval":
                val = eval_safe_math(str(args.get("expr", "")))
                if val is None:
                    return {"ok": False, "observation": "Could not evaluate math expression."}
                fmt = int(val) if float(val).is_integer() else round(val, 6)
                return {"ok": True, "observation": str(fmt)}

            if tool_name == "add_task":
                t = self.memory.add_task(str(args.get("title", "Untitled Task")), project_name=self.config.butler.active_project)
                return {"ok": True, "observation": f"Added task #{t['id']}: {t['title']}"}

            if tool_name == "complete_task":
                done = self.memory.complete_task(str(args.get("ref", "")))
                return {
                    "ok": bool(done),
                    "observation": f"Completed task #{done['id']}: {done['title']}" if done else "No matching pending task found.",
                }

            if tool_name == "list_tasks":
                ts = self.memory.list_tasks(status="pending")
                obs = "\n".join(f"- #{t['id']} {t['title']}" for t in ts) or "No pending tasks."
                return {"ok": True, "observation": obs}

            if tool_name == "add_note":
                n = self.memory.add_note(str(args.get("content", "")), project_name=self.config.butler.active_project)
                self.rag.add_text_document(f"note_{n['id']}", n["content"], collection="notes")
                return {"ok": True, "observation": f"Saved note #{n['id']} to memory & RAG."}

            if tool_name == "recall_notes":
                ns = self.memory.search_notes(str(args.get("query", "")))
                obs = "\n".join(f"- #{n['id']}: {n['content']}" for n in ns) or "No matching notes."
                return {"ok": True, "observation": obs}

            if tool_name == "subconscious_learn":
                rec = self.subconscious.learn_fact(
                    str(args.get("fact", "")),
                    kind=str(args.get("kind", "fact")),
                    topic=str(args.get("topic", "autonomous")),
                )
                if not rec or not rec.get("id"):
                    return {"ok": False, "observation": "Refused to store sensitive credential or secret in subconscious memory."}
                return {"ok": True, "observation": f"Subconscious learned #{rec.get('id')}: {rec.get('fact')}"}

            if tool_name == "subconscious_recall":
                txt = self.subconscious.recall_context(str(args.get("query", "")), limit=6)
                return {"ok": True, "observation": txt or "No matching subconscious memories."}

            if tool_name == "read_clipboard":
                res = win11_settings.get_clipboard()
                return {"ok": bool(res.get("ok")), "observation": str(res.get("text") or res.get("message", ""))}

            if tool_name == "write_report":
                from ultron.core.safety import is_within_dir

                tasks_dir = Path(self.config.output_dir).resolve() / "tasks"
                tasks_dir.mkdir(parents=True, exist_ok=True)
                raw_name = Path(str(args.get("filename", "ultron_report.md"))).name
                safe_name = re.sub(r"[^a-zA-Z0-9._-]+", "_", raw_name).strip("._") or "ultron_report.md"
                dest = (tasks_dir / safe_name).resolve()
                if not is_within_dir(dest, tasks_dir):
                    return {"ok": False, "observation": "Invalid report output path."}
                dest.write_text(str(args.get("content", "")), encoding="utf-8")
                return {"ok": True, "observation": f"Saved file `{dest}`.", "artifacts": [str(dest)]}

            if tool_name == "open_edge":
                res = edge_browser.open_url_in_edge(str(args.get("url", "")), self.config.web)
                return {"ok": bool(res.get("ok")), "observation": str(res.get("message", ""))}

            if tool_name == "open_app":
                from ultron.skills import launcher

                tgt = str(args.get("target", ""))
                if check_command_safety(tgt) == RiskLevel.BLOCKED:
                    return {"ok": False, "observation": f"Blocked destructive target `{tgt}`."}
            if tool_name == "open_app":
                tgt = str(args.get("target", "")).strip()
                if not tgt:
                    return {"ok": False, "observation": "Specify a non-empty target to open."}
                res = launcher.open_target(tgt, self.config.web)
                return {"ok": bool(res.get("ok")), "observation": str(res.get("message", ""))}

            if tool_name == "set_volume":
                raw_pct = args.get("percent")
                try:
                    pct = max(0, min(100, int(50 if raw_pct is None else raw_pct)))
                except (TypeError, ValueError):
                    pct = 50
                res = audio_devices.set_system_volume(pct)
                return {"ok": bool(res.get("ok")), "observation": str(res.get("message", ""))}

            if tool_name == "set_brightness":
                raw_pct = args.get("percent")
                try:
                    pct = max(0, min(100, int(70 if raw_pct is None else raw_pct)))
                except (TypeError, ValueError):
                    pct = 70
                res = win11_settings.set_brightness(pct)
                return {"ok": bool(res.get("ok")), "observation": str(res.get("message", ""))}

            if tool_name == "set_theme":
                res = win11_settings.set_theme_mode(bool(args.get("dark", True)))
                return {"ok": bool(res.get("ok")), "observation": str(res.get("message", ""))}

            if tool_name == "network_status":
                res = win11_settings.get_network_status()
                return {"ok": bool(res.get("ok")), "observation": str(res.get("message", ""))}

            if tool_name == "mcp_list":
                res = mcp_client.list_mcp_servers(self.config.mcp)
                return {"ok": bool(res.get("ok")), "observation": str(res.get("message", ""))}

            if tool_name == "mcp_call":
                srv = str(args.get("server", "")).strip()
                tl = str(args.get("tool", "")).strip()
                if not srv or not tl:
                    return {"ok": False, "observation": "Specify both MCP server name and tool name."}
                a = args.get("arguments") if isinstance(args.get("arguments"), dict) else {}
                res = mcp_client.call_mcp_tool(self.config.mcp, srv, tl, a, web_cfg=self.config.web)
                return {"ok": bool(res.get("ok")), "observation": str(res.get("message", ""))}

            return {"ok": False, "observation": f"Unknown tool '{tool_name}'."}
        except Exception as exc:
            return {"ok": False, "observation": f"Tool `{tool_name}` error: {exc}"}
