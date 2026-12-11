"""Hybrid NLU, Multi-LLM, AI Butler & Tool-Routing Brain for ULTRON."""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ultron.config import UltronConfig, save_config
from ultron.core.butler import AIButler
from ultron.core.llm_providers import extract_json_object
from ultron.core.safety import PendingAction, RiskLevel, check_command_safety, is_within_dir
from ultron.core.voice import compose_spoken_response
from ultron.skills import (
    app_verifier,
    audio_devices,
    data_processor,
    email_skill,
    launcher,
    system_updater,
    web_agent,
    win11_architect,
    win11_settings,
)


@dataclass
class BrainResponse:
    """Structured response returned by UltronBrain."""

    reply: str
    speak_text: str = ""
    pending_action: PendingAction | None = None
    artifacts: list[str] = field(default_factory=list)


class UltronBrain:
    """Routes user text/voice requests across Windows 11 skills, AI Butler, RAG, and LLMs."""

    def __init__(self, config: UltronConfig) -> None:
        self.config = config
        self.butler = AIButler(config)
        self.history: list[dict[str, str]] = []

    def process(self, user_text: str) -> BrainResponse:
        """Process a user query and execute or stage the appropriate skill."""
        text = user_text.strip()
        if not text:
            return BrainResponse(
                reply="I didn't catch that. Please say or type a command.",
                speak_text="I didn't catch that.",
            )

        self.history.append({"role": "user", "content": text})
        self.butler.memory.log_message("user", text)

        if check_command_safety(text) == RiskLevel.BLOCKED:
            msg = "Blocked: that command matches a destructive system operation."
            return BrainResponse(reply=msg, speak_text=msg)

        # 1. Deterministic fast intent routing
        intent = self._route_offline_intent(text)
        if intent is not None:
            res = self._execute_intent(intent, original_text=text)
            return self._finalize(res)

        # 2. LLM structured tool routing (Claude / Gemini / OpenAI / Ollama / Transformers)
        llm_intent = self._try_llm_route(text)
        if llm_intent is not None and llm_intent.get("action") != "chat":
            res = self._execute_intent(llm_intent, original_text=text)
            return self._finalize(res)

        # 3. Conversational AI Butler response enriched with RAG + Memory
        chat_res = self.butler.chat_with_context(text)
        if chat_res.get("ok"):
            reply = str(chat_res["message"])
            speak = compose_spoken_response(
                reply, llm_router=self.butler.llm, user_name=self.config.user_name
            )
            return self._finalize(BrainResponse(reply=reply, speak_text=speak))

        if llm_intent is not None and llm_intent.get("action") == "chat":
            reply = str(llm_intent.get("reply", "Ready for your command."))
            return self._finalize(BrainResponse(reply=reply, speak_text=reply))

        # 4. Offline capability fallback
        rag_note = ""
        if chat_res.get("rag_context"):
            rag_note = f"\n\n**Matching Local RAG Context:**\n{chat_res['rag_context'][:900]}"
        reply = (
            "I'm **ULTRON**, online and ready for Windows 11, Web, Audio, Butler, and Multi-LLM operations.\n\n"
            "Try commands like:\n"
            "- `daily briefing` / `add task Finish API tests` / `remember that ...`\n"
            "- `register project C:\\path\\to\\repo` / `index rag C:\\path\\to\\repo` / `build feature ...`\n"
            "- `search web latest python 3.15 features` / `fetch https://example.com`\n"
            "- `list audio devices` / `use microphone ...` / `set volume to 40%`\n"
            "- `dark mode` / `light mode` / `power plans` / `flush dns` / `take screenshot`\n"
            "- `list llms` / `use claude` / `ask claude ...` / `ask transformers ...`\n"
            "- `open chrome` / `verify app vscode` / `check updates` / `process data file.csv`"
            + rag_note
        )
        return self._finalize(
            BrainResponse(
                reply=reply,
                speak_text="I am Ultron. Ask me about your projects, web tasks, Windows settings, audio devices, or AI workflows.",
            )
        )

    def _finalize(self, res: BrainResponse) -> BrainResponse:
        if not res.speak_text and res.reply:
            res.speak_text = compose_spoken_response(
                res.reply, llm_router=self.butler.llm, user_name=self.config.user_name
            )
        self.history.append({"role": "assistant", "content": res.reply})
        self.butler.memory.log_message("assistant", res.reply)
        return res

    def _route_offline_intent(self, text: str) -> dict[str, Any] | None:
        low = text.lower().strip()

        if low in {"help", "commands", "what can you do", "who are you", "hi", "hello", "hey ultron", "ultron"}:
            return {"action": "help"}

        # --- Butler: briefing, projects, tasks, notes ---
        if any(p in low for p in ("daily briefing", "morning briefing", "status briefing", "butler briefing")):
            return {"action": "daily_briefing"}

        reg_proj = re.search(
            r"^(?:register|add|open)\s+project\s+[\"']?([a-zA-Z]:\\[^\n\"']+|~[^\n\"']+|[^\s]+)[\"']?(?:\s+as\s+(.+))?$",
            text,
            re.IGNORECASE,
        )
        if reg_proj:
            return {"action": "register_project", "path": reg_proj.group(1), "name": reg_proj.group(2) or ""}

        if re.search(r"\b(?:list|show)\s+projects\b", low):
            return {"action": "list_projects"}

        use_proj = re.search(r"^(?:use|switch\s+to)\s+project\s+(.+)$", text, re.IGNORECASE)
        if use_proj:
            return {"action": "use_project", "name": use_proj.group(1).strip()}

        if re.search(r"\bproject\s+status\b", low):
            return {"action": "project_status"}

        add_task = re.search(r"^(?:add|create|new)\s+(?:a\s+)?(?:task|todo|reminder)\s+(.+)$", text, re.IGNORECASE)
        if add_task:
            return {"action": "add_task", "title": add_task.group(1).strip()}

        if re.search(r"\b(?:list|show)\s+(?:my\s+)?(?:tasks|todos|reminders)\b", low):
            return {"action": "list_tasks"}

        done_task = re.search(r"^(?:complete|finish|done)\s+task\s+(.+)$", text, re.IGNORECASE)
        if done_task:
            return {"action": "complete_task", "ref": done_task.group(1).strip()}

        rem_note = re.search(r"^(?:remember(?:\s+that)?|save\s+note|note)\s+(.+)$", text, re.IGNORECASE)
        if rem_note:
            return {"action": "remember_note", "content": rem_note.group(1).strip()}

        recall = re.search(r"^(?:recall|search\s+notes|show\s+notes)(?:\s+(.+))?$", text, re.IGNORECASE)
        if recall:
            return {"action": "recall_notes", "query": (recall.group(1) or "").strip()}

        # --- Multi-LLM, Transformers, RAG, Agentic Builder ---
        if re.search(r"\b(?:list|show|check)\s+(?:llms|models|providers|ai\s+backends)\b", low):
            return {"action": "list_llms"}

        use_llm = re.search(r"^(?:use|switch\s+(?:ai|llm)\s+to)\s+(auto|claude|gemini|openai|ollama|transformers|offline)\b", low)
        if use_llm:
            return {"action": "set_llm", "provider": use_llm.group(1)}

        ask_prov = re.search(r"^ask\s+(claude|gemini|openai|ollama|transformers)\s+(.+)$", text, re.IGNORECASE)
        if ask_prov:
            return {"action": "ask_llm", "provider": ask_prov.group(1).lower(), "prompt": ask_prov.group(2).strip()}

        idx_rag = re.search(r"^(?:index\s+(?:rag|knowledge|codebase)|rag\s+index)\s+[\"']?(.+?)[\"']?$", text, re.IGNORECASE)
        if idx_rag:
            return {"action": "index_rag", "path": idx_rag.group(1).strip()}

        q_rag = re.search(r"^(?:search\s+(?:rag|knowledge)|rag\s+query|query\s+rag)\s+(.+)$", text, re.IGNORECASE)
        if q_rag:
            return {"action": "query_rag", "query": q_rag.group(1).strip()}

        if re.search(r"\b(?:rag\s+status|knowledge\s+status)\b", low):
            return {"action": "rag_stats"}

        if re.search(r"^(?:run|execute)\s+project\s+tests\b", low):
            return {"action": "run_project_tests"}

        build_proj = re.search(
            r"^(?:build\s+feature|build\s+with\s+agent|agent\s+build|code\s+task)\s+(.+)$",
            text,
            re.IGNORECASE,
        )
        if build_proj:
            return {"action": "agent_build", "goal": build_proj.group(1).strip()}

        # --- Audio Devices & System Volume ---
        if re.search(r"\b(?:list|show)\s+(?:audio\s+devices|microphones|mics|speakers)\b", low):
            return {"action": "list_audio"}

        use_mic = re.search(r"^(?:use|select|set)\s+(?:mic|microphone)\s+(.+)$", text, re.IGNORECASE)
        if use_mic:
            return {"action": "select_mic", "query": use_mic.group(1).strip()}

        use_spk = re.search(r"^(?:use|select|set)\s+(?:speaker|audio\s+output|output\s+device)\s+(.+)$", text, re.IGNORECASE)
        if use_spk:
            return {"action": "select_speaker", "query": use_spk.group(1).strip()}

        if re.search(r"\b(?:get|check|what\s+is)\s+(?:the\s+)?volume\b", low):
            return {"action": "get_volume"}

        set_vol = re.search(r"\bset\s+(?:system\s+)?volume\s+(?:to\s+)?(\d{1,3})%?\b", low)
        if set_vol:
            return {"action": "set_volume", "percent": int(set_vol.group(1))}

        if re.search(r"\b(?:mute\s+(?:system|audio|sound|volume)|mute)\b", low) and "unmute" not in low:
            return {"action": "set_mute", "muted": True}
        if re.search(r"\b(?:unmute\s+(?:system|audio|sound|volume)|unmute)\b", low):
            return {"action": "set_mute", "muted": False}

        # --- Secure Web Access ---
        dl_match = re.search(r"^download\s+(https?://\S+)(?:\s+as\s+([^\s]+))?$", text, re.IGNORECASE)
        if dl_match:
            return {"action": "download_url", "url": dl_match.group(1), "filename": dl_match.group(2) or ""}

        fetch_match = re.search(r"^(?:fetch|read|browse|scrape)\s+(https?://\S+|[a-z0-9.-]+\.[a-z]{2,}(?:/\S*)?)$", text, re.IGNORECASE)
        if fetch_match:
            return {"action": "fetch_url", "url": fetch_match.group(1)}

        web_search_m = re.search(r"^(?:search\s+(?:the\s+)?(?:web|internet)|web\s+search|google|look\s+up)\s+(.+)$", text, re.IGNORECASE)
        if web_search_m:
            return {"action": "web_search", "query": web_search_m.group(1).strip()}

        web_task_m = re.search(r"^(?:web\s+task|research\s+online)\s+(.+)$", text, re.IGNORECASE)
        if web_task_m:
            return {"action": "web_task", "instruction": web_task_m.group(1).strip()}

        # --- Windows 11 Settings & System Changes ---
        if re.search(r"\b(?:enable|switch\s+to|set)\s+dark\s+mode\b|^dark\s+mode$", low):
            return {"action": "set_theme", "dark": True}
        if re.search(r"\b(?:enable|switch\s+to|set)\s+light\s+mode\b|^light\s+mode$", low):
            return {"action": "set_theme", "dark": False}
        if re.search(r"\b(?:check|get)\s+(?:windows\s+)?theme\b", low):
            return {"action": "get_theme"}
        if re.search(r"\b(?:list|show)\s+power\s+plans\b|^power\s+plans$", low):
            return {"action": "list_power_plans"}
        pwr_set = re.search(r"^(?:set|switch)\s+power\s+plan\s+(?:to\s+)?(.+)$", text, re.IGNORECASE)
        if pwr_set:
            return {"action": "set_power_plan", "query": pwr_set.group(1).strip()}
        if low in {"lock pc", "lock screen", "lock workstation", "lock windows"}:
            return {"action": "power_action", "mode": "lock"}
        if low in {"sleep pc", "put pc to sleep"}:
            return {"action": "power_action", "mode": "sleep"}
        if low in {"restart pc", "reboot pc"}:
            return {"action": "power_action", "mode": "restart"}
        if low in {"shutdown pc", "shut down pc"}:
            return {"action": "power_action", "mode": "shutdown"}
        if re.search(r"\b(?:network\s+status|wifi\s+status|ip\s+address)\b", low):
            return {"action": "network_status"}
        if re.search(r"\bflush\s+dns\b", low):
            return {"action": "flush_dns"}
        if re.search(r"\bdisconnect\s+wi-?fi\b", low):
            return {"action": "wifi_control", "op": "disconnect", "ssid": ""}
        wifi_conn = re.search(r"^connect\s+wi-?fi\s+(?:to\s+)?(.+)$", text, re.IGNORECASE)
        if wifi_conn:
            return {"action": "wifi_control", "op": "connect", "ssid": wifi_conn.group(1).strip()}
        svc_list = re.search(r"^(?:list|show)\s+services(?:\s+(?:matching|like)\s+(.+))?$", text, re.IGNORECASE)
        if svc_list:
            return {"action": "list_services", "query": (svc_list.group(1) or "").strip()}
        svc_ctrl = re.search(r"^(start|stop|restart)\s+service\s+(.+)$", text, re.IGNORECASE)
        if svc_ctrl:
            return {"action": "control_service", "op": svc_ctrl.group(1).lower(), "name": svc_ctrl.group(2).strip()}
        kill_proc = re.search(r"^(?:kill|stop|terminate)\s+process\s+(.+)$", text, re.IGNORECASE)
        if kill_proc:
            return {"action": "kill_process", "target": kill_proc.group(1).strip()}
        env_m = re.search(r"^set\s+env\s+([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.+)$", text, re.IGNORECASE)
        if env_m:
            return {"action": "set_env", "name": env_m.group(1), "value": env_m.group(2).strip()}
        if re.search(r"\b(?:get|read|show)\s+clipboard\b", low):
            return {"action": "get_clipboard"}
        clip_set = re.search(r"^copy\s+to\s+clipboard\s+(.+)$", text, re.IGNORECASE)
        if clip_set:
            return {"action": "set_clipboard", "text": clip_set.group(1)}
        if re.search(r"\b(?:take\s+screenshot|capture\s+screen|screenshot)\b", low):
            return {"action": "screenshot"}

        # --- Original ULTRON intents ---
        if any(p in low for p in ("system health", "pc health", "cpu usage", "ram usage", "memory usage", "disk space")):
            return {"action": "system_health"}

        if re.search(r"\b(check|read|fetch|open)\b.*\b(email|emails|inbox|mail)\b", low) and "send" not in low:
            if low.strip() in {"open gmail", "open outlook", "open mail"}:
                return {"action": "open", "target": low.replace("open ", "").strip()}
            return {"action": "read_email"}

        email_match = re.search(
            r"(?:send\s+(?:an\s+)?email|email)\s+(?:to\s+)?([^\s,;]+@[^\s,;]+)(.*)",
            text,
            re.IGNORECASE,
        )
        if email_match:
            to_addr = email_match.group(1).strip()
            rest = email_match.group(2).strip()
            subject = "Message from ULTRON"
            body = rest
            sub_match = re.search(r"subject\s*[:=]?\s*(.+?)(?=\s+body\s*[:=]|\s*$)", rest, re.IGNORECASE)
            body_match = re.search(r"body\s*[:=]?\s*(.+)$", rest, re.IGNORECASE)
            if sub_match:
                subject = sub_match.group(1).strip().strip('"\'')
            if body_match:
                body = body_match.group(1).strip().strip('"\'')
            elif sub_match:
                body = ""
            return {"action": "send_email", "to": to_addr, "subject": subject, "body": body}

        conv_match = re.search(r"\bconvert\s+[\"']?(.+?)[\"']?\s+to\s+(csv|json|xlsx)\b", text, re.IGNORECASE)
        if conv_match:
            return {"action": "convert_data", "path": conv_match.group(1).strip(), "format": conv_match.group(2).lower()}

        data_match = re.search(
            r"\b(?:process|analyze|analyse|profile|inspect|summarize)\s+(?:data|dataset|file|csv|json|excel)?\s*[\"']?([a-zA-Z]:\\[^\n\"']+|~[^\n\"']+|\S+\.(?:csv|tsv|json|jsonl|xlsx|xls|txt|log))[\"']?",
            text,
            re.IGNORECASE,
        )
        if data_match:
            return {"action": "process_data", "path": data_match.group(1).strip()}

        scaffold_match = re.search(
            r"\b(?:scaffold|create|generate|build)\s+(?:a\s+)?(?:windows\s*11|win11)?\s*(?:project|app|architecture)\s+(?:for|named|called)?\s*(.+)$",
            text,
            re.IGNORECASE,
        )
        if (scaffold_match and "architecture" in low) or (
            scaffold_match and ("scaffold" in low or "win11" in low or "windows 11" in low)
        ):
            topic = scaffold_match.group(1).strip()
            if any(w in low for w in ("scaffold", "create", "build", "generate")):
                return {"action": "scaffold_win11", "project": topic}
            return {"action": "design_win11", "topic": topic}

        if re.search(r"\b(?:design|show|explain)\s+(?:an?\s+)?(?:windows\s*11|win11)?\s*architecture(?:\s+for\s+(.+))?$", low):
            m = re.search(r"architecture(?:\s+for\s+(.+))?$", text, re.IGNORECASE)
            topic = (m.group(1) if m and m.group(1) else "ULTRON Windows 11 Assistant").strip()
            return {"action": "design_win11", "topic": topic}

        if re.search(r"\b(?:list|show)\s+installed\s+apps(?:\s+(?:matching|for|like)\s+(.+))?$", low):
            m = re.search(r"(?:matching|for|like)\s+(.+)$", text, re.IGNORECASE)
            return {"action": "list_apps", "query": m.group(1).strip() if m else ""}

        verify_match = re.search(r"\b(?:verify|check\s+app|inspect\s+app)\s+(?:app\s+)?(.+)$", text, re.IGNORECASE)
        if verify_match:
            target = verify_match.group(1).strip()
            if "update" in target.lower():
                return {"action": "check_updates"}
            return {"action": "verify_app", "target": target}

        if re.search(r"\b(?:check|list|show)\s+(?:for\s+)?(?:system\s+|app\s+|winget\s+)?updates\b", low):
            return {"action": "check_updates"}
        if re.search(r"\b(?:check|list)\s+pip\s+(?:updates|outdated)\b", low):
            return {"action": "check_pip"}
        if re.search(r"\b(?:run|start|trigger)\s+windows\s+update\b", low):
            return {"action": "windows_update"}
        search_pkg = re.search(r"\bsearch\s+(?:winget|package|app)\s+(.+)$", text, re.IGNORECASE)
        if search_pkg:
            return {"action": "search_package", "query": search_pkg.group(1).strip()}
        install_pkg = re.search(r"\binstall\s+(.+)$", text, re.IGNORECASE)
        if install_pkg:
            return {"action": "install_package", "package": install_pkg.group(1).strip()}
        upgrade_pkg = re.search(r"\b(?:upgrade|update)\s+(.+)$", text, re.IGNORECASE)
        if upgrade_pkg:
            return {"action": "upgrade_package", "target": upgrade_pkg.group(1).strip()}

        open_match = re.search(r"^(?:please\s+)?(?:open|launch|start|run)\s+(.+)$", text, re.IGNORECASE)
        if open_match:
            return {"action": "open", "target": open_match.group(1).strip()}

        return None

    def _execute_intent(self, intent: dict[str, Any], original_text: str) -> BrainResponse:
        action = intent.get("action", "")

        if action == "help":
            reply = (
                "**ULTRON Command Reference (AI Butler + Windows 11)**\n"
                "- **Butler & Work**: `daily briefing`, `register project <path>`, `project status`, `add task <title>`, `list tasks`, `complete task <id>`, `remember that <note>`, `recall <query>`\n"
                "- **Multi-LLM, Transformers & RAG**: `list llms`, `use claude|gemini|openai|ollama|transformers`, `ask claude <prompt>`, `index rag <folder>`, `rag query <query>`, `build feature <goal>`, `run project tests`\n"
                "- **Secure Web**: `search web <query>`, `fetch <url>`, `download <url>`, `web task <instruction>`\n"
                "- **Audio & Voice**: `list audio devices`, `use microphone <name|id>`, `use speaker <name|id>`, `get volume`, `set volume to 50%`, `mute` / `unmute`\n"
                "- **Windows 11 Settings**: `dark mode`, `light mode`, `power plans`, `set power plan <name>`, `network status`, `flush dns`, `list services`, `take screenshot`, `get clipboard`\n"
                "- **Apps & Data**: `open <app/settings/url>`, `verify app <name>`, `system health`, `check updates`, `install <pkg>`, `check inbox`, `process data <path>`"
            )
            return BrainResponse(reply=reply, speak_text="Here are the Windows 11, web, audio, butler, and AI capabilities I can run for you.")

        # --- Butler ---
        if action == "daily_briefing":
            res = self.butler.daily_briefing()
            return BrainResponse(reply=res["message"], speak_text=res["speak_text"])

        if action == "register_project":
            res = self.butler.register_project(str(intent.get("path", "")), str(intent.get("name", "")))
            return BrainResponse(reply=res["message"])

        if action == "list_projects":
            projs = self.butler.memory.list_projects()
            if not projs:
                return BrainResponse(reply="No projects registered yet. Run `register project <path>`.")
            active = self.config.butler.active_project
            lines = [
                f"- **{p['name']}**{' (ACTIVE)' if p['name'] == active else ''} — `{p['path']}` [{p['stack']}]"
                for p in projs
            ]
            return BrainResponse(reply="**Registered Projects:**\n" + "\n".join(lines))

        if action == "use_project":
            res = self.butler.set_active_project(str(intent.get("name", "")))
            return BrainResponse(reply=res["message"])

        if action == "project_status":
            res = self.butler.project_status()
            return BrainResponse(reply=res["message"])

        if action == "add_task":
            active = self.config.butler.active_project
            task = self.butler.memory.add_task(str(intent.get("title", "")), project_name=active)
            return BrainResponse(reply=f"Added task **#{task['id']}**: {task['title']}")

        if action == "list_tasks":
            tasks = self.butler.memory.list_tasks(status="pending")
            if not tasks:
                return BrainResponse(reply="All caught up — no pending tasks.")
            lines = [
                f"- **[#{t['id']}]** {t['title']}" + (f" (`{t['project_name']}`)" if t["project_name"] else "")
                for t in tasks
            ]
            return BrainResponse(reply="**Pending Tasks:**\n" + "\n".join(lines))

        if action == "complete_task":
            done = self.butler.memory.complete_task(str(intent.get("ref", "")))
            if not done:
                return BrainResponse(reply="Could not find a matching pending task.")
            return BrainResponse(reply=f"Completed task **#{done['id']}**: {done['title']}")

        if action == "remember_note":
            note = self.butler.memory.add_note(
                str(intent.get("content", "")), project_name=self.config.butler.active_project
            )
            self.butler.rag.add_text_document(
                f"note_{note['id']}", note["content"], collection="notes"
            )
            return BrainResponse(reply=f"Saved note #{note['id']} to Butler memory & RAG.")

        if action == "recall_notes":
            notes = self.butler.memory.search_notes(str(intent.get("query", "")))
            if not notes:
                return BrainResponse(reply="No matching notes found.")
            lines = [f"- **#{n['id']}** ({n['created_at']}): {n['content']}" for n in notes]
            return BrainResponse(reply="**Saved Notes:**\n" + "\n".join(lines))

        # --- Multi-LLM / Transformers / RAG / Agentic Builder ---
        if action == "list_llms":
            provs = self.butler.llm.available_providers()
            lines = [
                f"- **{p['name']}**: {'READY' if p['ready'] else 'Not configured/installed'} (`{p['model']}`)"
                for p in provs
            ]
            return BrainResponse(
                reply=f"**AI Backends (active mode: `{self.config.ai.provider}`):**\n" + "\n".join(lines)
            )

        if action == "set_llm":
            prov = str(intent.get("provider", "auto")).lower()
            self.config.ai.provider = prov
            save_config(self.config)
            return BrainResponse(reply=f"Active AI provider set to **`{prov}`**.")

        if action == "ask_llm":
            prov = str(intent.get("provider", ""))
            prompt = str(intent.get("prompt", ""))
            res = self.butler.chat_with_context(prompt, provider_override=prov)
            if res.get("ok"):
                return BrainResponse(reply=f"**[{res['provider']} / {res['model']}]**\n\n{res['message']}")
            return BrainResponse(reply=f"LLM request failed ({prov}): {res.get('error')}")

        if action == "index_rag":
            target = str(intent.get("path", ""))
            res = self.butler.rag.index_directory(target)
            return BrainResponse(reply=res["message"])

        if action == "query_rag":
            q = str(intent.get("query", ""))
            hits = self.butler.rag.query(q, top_k=self.config.ai.rag_top_k)
            if not hits:
                return BrainResponse(reply=f"No RAG matches found for `{q}`.")
            lines = [
                f"- `{h['source_path']}` (score={h['score']})\n  > {h['content'][:220].replace(chr(10), ' ')}"
                for h in hits
            ]
            return BrainResponse(reply=f"**RAG Results for `{q}`:**\n" + "\n".join(lines))

        if action == "rag_stats":
            st = self.butler.rag.stats()
            if not st["collections"]:
                return BrainResponse(reply="RAG index is empty. Run `index rag <folder>` or `register project <folder>`.")
            lines = [f"- **{c['collection']}**: {c['files']} files, {c['chunks']} chunks" for c in st["collections"]]
            return BrainResponse(reply=f"**RAG Knowledge Base ({st['total_chunks']} total chunks):**\n" + "\n".join(lines))

        if action == "agent_build":
            goal = str(intent.get("goal", ""))
            proj = self.butler.get_active_project()
            proj_path = proj["path"] if proj else str(Path(self.config.output_dir) / "agent_project")
            coll = proj["name"] if proj else ""
            res = self.butler.builder.assist_project(goal, project_dir=proj_path, collection=coll)
            if not res.get("ok"):
                return BrainResponse(reply=res["message"])
            proposed = res.get("proposed_files") or []
            if not proposed:
                return BrainResponse(reply=f"**[{res.get('provider')}]**\n\n{res['summary']}")
            file_list = "\n".join(f"  - `{f.get('path')}`" for f in proposed)
            pending = PendingAction(
                action_id=str(uuid.uuid4())[:8],
                title=f"Apply {len(proposed)} agent-generated file(s) to {Path(proj_path).name}",
                description=f"Summary: {res['summary']}\nTarget: `{proj_path}`\nFiles:\n{file_list}",
                risk=RiskLevel.CONFIRM,
                executor=lambda: self.butler.builder.apply_proposed_files(proj_path, proposed),
            )
            return self._confirm_or_run(pending)

        if action == "run_project_tests":
            proj = self.butler.get_active_project()
            if not proj:
                return BrainResponse(reply="No active project registered. Use `register project <path>`.")
            proj_path = proj["path"]
            pending = PendingAction(
                action_id=str(uuid.uuid4())[:8],
                title=f"Run tests in project '{proj['name']}'",
                description=f"Execute `python -m unittest discover -v` inside `{proj_path}`.",
                risk=RiskLevel.CONFIRM,
                executor=lambda: self.butler.builder.run_project_tests(proj_path),
            )
            return self._confirm_or_run(pending)

        # --- Audio Devices ---
        if action == "list_audio":
            devs = audio_devices.list_audio_devices()
            ins = "\n".join(f"  - `[{d['id']}]` {d['name']} ({d['channels']} ch)" for d in devs["inputs"]) or "  - None detected"
            outs = "\n".join(f"  - `[{d['id']}]` {d['name']} ({d['channels']} ch)" for d in devs["outputs"]) or "  - None detected"
            reply = (
                f"**Connected Audio Devices:**\n"
                f"- **Active Microphone**: `{self.config.voice.input_device_name or 'Windows Default'}` (id={self.config.voice.input_device_id})\n"
                f"- **Active Speaker**: `{self.config.voice.output_device_name or 'Windows Default'}` (id={self.config.voice.output_device_id})\n"
                f"- **Microphones (Inputs)**:\n{ins}\n"
                f"- **Speakers / Headsets (Outputs)**:\n{outs}"
            )
            return BrainResponse(reply=reply)

        if action == "select_mic":
            q = str(intent.get("query", ""))
            dev = audio_devices.resolve_device("input", q)
            if not dev:
                return BrainResponse(reply=f"No connected microphone matched '{q}'. Run `list audio devices`.")
            self.config.voice.input_device_id = int(dev["id"])
            self.config.voice.input_device_name = str(dev["name"])
            save_config(self.config)
            return BrainResponse(reply=f"Selected microphone: **{dev['name']}** (`id={dev['id']}`).")

        if action == "select_speaker":
            q = str(intent.get("query", ""))
            dev = audio_devices.resolve_device("output", q)
            if not dev:
                return BrainResponse(reply=f"No connected speaker matched '{q}'. Run `list audio devices`.")
            self.config.voice.output_device_id = int(dev["id"])
            self.config.voice.output_device_name = str(dev["name"])
            save_config(self.config)
            return BrainResponse(reply=f"Selected speaker output: **{dev['name']}** (`id={dev['id']}`).")

        if action == "get_volume":
            res = audio_devices.get_system_volume()
            return BrainResponse(reply=res["message"])

        if action == "set_volume":
            pct = int(intent.get("percent", 50))
            pending = PendingAction(
                action_id=str(uuid.uuid4())[:8],
                title=f"Set Windows volume to {pct}%",
                description=f"Change system master volume to {pct}%.",
                risk=RiskLevel.CONFIRM,
                executor=lambda: audio_devices.set_system_volume(pct),
            )
            return self._confirm_or_run(pending)

        if action == "set_mute":
            muted = bool(intent.get("muted", True))
            pending = PendingAction(
                action_id=str(uuid.uuid4())[:8],
                title=f"{'Mute' if muted else 'Unmute'} system audio",
                description=f"{'Mute' if muted else 'Unmute'} Windows master audio output.",
                risk=RiskLevel.CONFIRM,
                executor=lambda: audio_devices.set_system_mute(muted),
            )
            return self._confirm_or_run(pending)

        # --- Secure Web Access (all external web actions gated by confirmation per policy) ---
        if action == "web_search":
            q = str(intent.get("query", ""))
            pending = PendingAction(
                action_id=str(uuid.uuid4())[:8],
                title=f"Search web for '{q}'",
                description=f"Send TLS-verified search query `{q}` via DuckDuckGo.",
                risk=RiskLevel.CONFIRM,
                executor=lambda: web_agent.web_search(q, self.config.web),
            )
            return self._confirm_or_run(pending)

        if action == "fetch_url":
            url = str(intent.get("url", ""))
            pending = PendingAction(
                action_id=str(uuid.uuid4())[:8],
                title=f"Fetch webpage '{url}'",
                description=f"Securely fetch and extract text from `{url}` over HTTPS.",
                risk=RiskLevel.CONFIRM,
                executor=lambda: web_agent.fetch_webpage(url, self.config.web),
            )
            return self._confirm_or_run(pending)

        if action == "download_url":
            url = str(intent.get("url", ""))
            fname = str(intent.get("filename", ""))
            pending = PendingAction(
                action_id=str(uuid.uuid4())[:8],
                title=f"Download file from '{url}'",
                description=f"Download securely into `{Path(self.config.output_dir) / 'downloads'}` with SHA-256 verification.",
                risk=RiskLevel.CONFIRM,
                executor=lambda: web_agent.download_file(url, self.config.output_dir, self.config.web, fname),
            )
            return self._confirm_or_run(pending)

        if action == "web_task":
            inst = str(intent.get("instruction", ""))
            pending = PendingAction(
                action_id=str(uuid.uuid4())[:8],
                title=f"Run web task: {inst[:50]}",
                description=f"Search the internet securely and summarize findings for: `{inst}`.",
                risk=RiskLevel.CONFIRM,
                executor=lambda: web_agent.execute_web_task(inst, self.config.web, self.butler.llm),
            )
            return self._confirm_or_run(pending)

        # --- Windows 11 Settings & Changes ---
        if action == "get_theme":
            return BrainResponse(reply=win11_settings.get_theme_mode()["message"])

        if action == "set_theme":
            dark = bool(intent.get("dark", True))
            pending = PendingAction(
                action_id=str(uuid.uuid4())[:8],
                title=f"Switch Windows 11 to {'Dark' if dark else 'Light'} Mode",
                description="Update `AppsUseLightTheme` and `SystemUsesLightTheme` in HKCU Personalize.",
                risk=RiskLevel.CONFIRM,
                executor=lambda: win11_settings.set_theme_mode(dark),
            )
            return self._confirm_or_run(pending)

        if action == "list_power_plans":
            return BrainResponse(reply=win11_settings.list_power_plans()["message"])

        if action == "set_power_plan":
            q = str(intent.get("query", ""))
            pending = PendingAction(
                action_id=str(uuid.uuid4())[:8],
                title=f"Activate power plan matching '{q}'",
                description=f"Run `powercfg /setactive` for `{q}`.",
                risk=RiskLevel.CONFIRM,
                executor=lambda: win11_settings.set_power_plan(q),
            )
            return self._confirm_or_run(pending)

        if action == "power_action":
            mode = str(intent.get("mode", "lock"))
            pending = PendingAction(
                action_id=str(uuid.uuid4())[:8],
                title=f"Windows Power Action: {mode.upper()}",
                description=f"Execute Windows `{mode}` action.",
                risk=RiskLevel.CONFIRM,
                executor=lambda: win11_settings.power_action(mode),
            )
            return self._confirm_or_run(pending)

        if action == "network_status":
            return BrainResponse(reply=win11_settings.get_network_status()["message"])

        if action == "flush_dns":
            pending = PendingAction(
                action_id=str(uuid.uuid4())[:8],
                title="Flush Windows DNS cache",
                description="Run `ipconfig /flushdns`.",
                risk=RiskLevel.CONFIRM,
                executor=win11_settings.flush_dns,
            )
            return self._confirm_or_run(pending)

        if action == "wifi_control":
            op = str(intent.get("op", ""))
            ssid = str(intent.get("ssid", ""))
            pending = PendingAction(
                action_id=str(uuid.uuid4())[:8],
                title=f"Wi-Fi {op} {ssid}".strip(),
                description=f"Modify Wi-Fi connection via `netsh wlan`.",
                risk=RiskLevel.CONFIRM,
                executor=lambda: win11_settings.wifi_control(op, ssid),
            )
            return self._confirm_or_run(pending)

        if action == "list_services":
            return BrainResponse(reply=win11_settings.list_services(str(intent.get("query", "")))["message"])

        if action == "control_service":
            op = str(intent.get("op", ""))
            name = str(intent.get("name", ""))
            pending = PendingAction(
                action_id=str(uuid.uuid4())[:8],
                title=f"{op.title()} Windows service '{name}'",
                description=f"Execute PowerShell `{op.title()}-Service -Name {name}`.",
                risk=RiskLevel.CONFIRM,
                executor=lambda: win11_settings.control_service(name, op),
            )
            return self._confirm_or_run(pending)

        if action == "kill_process":
            target = str(intent.get("target", ""))
            pending = PendingAction(
                action_id=str(uuid.uuid4())[:8],
                title=f"Terminate process '{target}'",
                description=f"Terminate non-system process matching `{target}`.",
                risk=RiskLevel.CONFIRM,
                executor=lambda: win11_settings.terminate_process(target),
            )
            return self._confirm_or_run(pending)

        if action == "set_env":
            name = str(intent.get("name", ""))
            val = str(intent.get("value", ""))
            pending = PendingAction(
                action_id=str(uuid.uuid4())[:8],
                title=f"Set user environment variable '{name}'",
                description=f"Write `{name}={val}` to `HKCU\\Environment`.",
                risk=RiskLevel.CONFIRM,
                executor=lambda: win11_settings.set_user_env_var(name, val),
            )
            return self._confirm_or_run(pending)

        if action == "get_clipboard":
            return BrainResponse(reply=win11_settings.get_clipboard()["message"])

        if action == "set_clipboard":
            txt = str(intent.get("text", ""))
            pending = PendingAction(
                action_id=str(uuid.uuid4())[:8],
                title="Update Windows Clipboard",
                description="Copy provided text to the Windows clipboard.",
                risk=RiskLevel.CONFIRM,
                executor=lambda: win11_settings.set_clipboard(txt),
            )
            return self._confirm_or_run(pending)

        if action == "screenshot":
            res = win11_settings.capture_screenshot(self.config.output_dir)
            artifacts = [res["file_path"]] if res.get("file_path") else []
            return BrainResponse(reply=res["message"], artifacts=artifacts)

        # --- Original ULTRON skills ---
        if action == "system_health":
            snap = app_verifier.system_health_snapshot()
            procs = "\n".join(
                f"  - `{p['name']}` (PID {p['pid']}): {p['memory_mb']} MB"
                for p in snap["top_memory_processes"]
            )
            reply = (
                "**Windows 11 System Health**\n"
                f"- **CPU Usage**: {snap['cpu_percent']}%\n"
                f"- **RAM**: {snap['ram_used_gb']} / {snap['ram_total_gb']} GB ({snap['ram_percent']}%)\n"
                f"- **C: Free Space**: {snap['c_free_gb']} / {snap['c_total_gb']} GB\n"
                f"- **Top Memory Processes**:\n{procs}"
            )
            speak = f"CPU is at {snap['cpu_percent']} percent. RAM usage is {snap['ram_percent']} percent. Drive C has {snap['c_free_gb']} gigabytes free."
            return BrainResponse(reply=reply, speak_text=speak)

        if action == "open":
            target = str(intent.get("target", "")).strip()
            res = launcher.open_target(target)
            return BrainResponse(reply=res["message"], speak_text=res["message"])

        if action == "list_apps":
            q = str(intent.get("query", ""))
            apps = app_verifier.list_installed_apps(filter_query=q, limit=25)
            if not apps:
                msg = f"No installed apps matched '{q}'." if q else "No installed apps found in registry."
                return BrainResponse(reply=msg, speak_text=msg)
            lines = [f"- **{a['name']}** (`{a['version']}`) — {a['publisher']}" for a in apps]
            return BrainResponse(reply=f"**Installed Apps ({len(apps)} shown):**\n" + "\n".join(lines))

        if action == "verify_app":
            target = str(intent.get("target", ""))
            res = app_verifier.verify_app(target)
            if not res["ok"]:
                msg = f"Verification failed: could not find `{target}` in installed apps, PATH, or running processes."
                return BrainResponse(reply=msg, speak_text=msg)
            parts = [f"**App Verification: `{res['target']}`**"]
            if res["installed_matches"]:
                m = res["installed_matches"][0]
                parts.append(f"- **Registry Entry**: {m['name']} (v{m['version']}, {m['publisher']})")
            if res["executable_path"]:
                parts.append(f"- **Executable**: `{res['executable_path']}`")
            if res["sha256"]:
                parts.append(f"- **SHA-256**: `{res['sha256'][:24]}...`")
            sig = res.get("authenticode") or {}
            if sig:
                parts.append(f"- **Digital Signature**: {sig.get('status', 'Unknown')} ({sig.get('signer') or 'No signer'})")
            procs = res["running_processes"]
            parts.append(f"- **Running Processes**: {len(procs)} active")
            sig_status = sig.get("status", "checked") if sig else "checked"
            return BrainResponse(
                reply="\n".join(parts),
                speak_text=f"Verified {target}. Signature status is {sig_status}. {len(procs)} active processes.",
            )

        if action == "check_updates":
            res = system_updater.check_winget_updates()
            out = res.get("raw_output") or res.get("message", "")
            return BrainResponse(reply=f"**Available Winget Updates:**\n```\n{out[:3500]}\n```", speak_text="Here are the available updates from winget.")

        if action == "check_pip":
            res = system_updater.check_pip_outdated()
            out = res.get("raw_output") or "All pip packages are up to date."
            return BrainResponse(reply=f"**Outdated Python Packages:**\n```\n{out}\n```")

        if action == "search_package":
            q = str(intent.get("query", ""))
            res = system_updater.search_winget_package(q)
            return BrainResponse(reply=f"**Winget Search (`{q}`):**\n```\n{res.get('raw_output', '')}\n```")

        if action == "install_package":
            pkg = str(intent.get("package", "")).strip()
            pending = PendingAction(
                action_id=str(uuid.uuid4())[:8],
                title=f"Install '{pkg}' via winget",
                description=f"Run `winget install {pkg}` on Windows 11.",
                risk=RiskLevel.CONFIRM,
                executor=lambda: system_updater.install_winget_package(pkg),
            )
            return self._confirm_or_run(pending)

        if action == "upgrade_package":
            target = str(intent.get("target", "all")).strip()
            clean_target = "all" if target.lower() in {"all", "all apps", "everything", "system", "apps"} else target
            pending = PendingAction(
                action_id=str(uuid.uuid4())[:8],
                title=f"Upgrade '{clean_target}' via winget",
                description=f"Run `winget upgrade` for `{clean_target}` on Windows 11.",
                risk=RiskLevel.CONFIRM,
                executor=lambda: system_updater.upgrade_winget_packages(clean_target),
            )
            return self._confirm_or_run(pending)

        if action == "windows_update":
            pending = PendingAction(
                action_id=str(uuid.uuid4())[:8],
                title="Trigger Windows 11 Update Scan",
                description="Run `UsoClient.exe StartInteractiveScan` and open Windows Update settings.",
                risk=RiskLevel.CONFIRM,
                executor=lambda: (launcher.open_target("windows update"), system_updater.trigger_windows_update_scan())[1],
            )
            return self._confirm_or_run(pending)

        if action == "read_email":
            res = email_skill.read_recent_emails(self.config.email, limit=5)
            if not res["ok"]:
                return BrainResponse(reply=res["message"], speak_text=res["message"])
            msgs = res.get("messages", [])
            if not msgs:
                return BrainResponse(reply="Your inbox is empty.", speak_text="Your inbox is empty.")
            lines = [f"- **{m['subject']}**\n  From: {m['from']} | {m['date']}" for m in msgs]
            return BrainResponse(reply="**Recent Inbox Messages:**\n" + "\n".join(lines))

        if action == "send_email":
            to_addr = str(intent.get("to", ""))
            subject = str(intent.get("subject", "Message from ULTRON"))
            body = str(intent.get("body", ""))
            pending = PendingAction(
                action_id=str(uuid.uuid4())[:8],
                title=f"Send Email to {to_addr}",
                description=f"To: {to_addr}\nSubject: {subject}\nBody: {body or '(empty)'}",
                risk=RiskLevel.CONFIRM,
                executor=lambda: email_skill.send_email(self.config.email, to_addr, subject, body),
            )
            return self._confirm_or_run(pending)

        if action == "process_data":
            path = str(intent.get("path", ""))
            res = data_processor.profile_dataset(path, self.config.output_dir)
            if not res["ok"]:
                return BrainResponse(reply=res["message"], speak_text=res["message"])
            if res["kind"] == "text":
                reply = (
                    f"**Text Analysis: `{res['file']}`**\n"
                    f"- Lines: {res['lines']} | Words: {res['words']} | Chars: {res['chars']}\n"
                    f"```\n{res['preview']}\n```"
                )
                return BrainResponse(reply=reply)
            artifacts = [res["chart_path"]] if res.get("chart_path") else []
            summary_json = json.dumps(res["numeric_summary"], indent=2) if res["numeric_summary"] else "{}"
            reply = (
                f"**Dataset Profile: `{res['file']}`**\n"
                f"- **Shape**: {res['rows']} rows x {res['columns']} columns\n"
                f"- **Columns**: {', '.join(res['column_names'])}\n"
                f"- **Missing Values**: {res['missing_values'] or 'None'}\n"
                f"- **Numeric Summary**:\n```json\n{summary_json}\n```"
            )
            if artifacts:
                reply += f"\n- **Chart Saved**: `{artifacts[0]}`"
            return BrainResponse(reply=reply, artifacts=artifacts)

        if action == "convert_data":
            src = str(intent.get("path", ""))
            fmt = str(intent.get("format", "json"))
            res = data_processor.convert_dataset(src, fmt, self.config.output_dir)
            artifacts = [res["output_file"]] if res.get("output_file") else []
            return BrainResponse(reply=res["message"], artifacts=artifacts)

        if action == "design_win11":
            topic = str(intent.get("topic", "Windows 11 App"))
            return BrainResponse(reply=win11_architect.generate_architecture_blueprint(topic))

        if action == "scaffold_win11":
            proj = str(intent.get("project", "win11_app"))
            dest_root = Path(self.config.output_dir)
            pending = PendingAction(
                action_id=str(uuid.uuid4())[:8],
                title=f"Scaffold Windows 11 Project '{proj}'",
                description=f"Create project structure, PowerShell setup, and Task Scheduler template under `{dest_root}`.",
                risk=RiskLevel.CONFIRM,
                executor=lambda: win11_architect.scaffold_windows11_project(proj, str(dest_root)),
            )
            return self._confirm_or_run(pending)

        return BrainResponse(reply=f"Unhandled action for: {original_text}", speak_text="I am not sure how to run that action.")

    def _confirm_or_run(self, pending: PendingAction) -> BrainResponse:
        if not self.config.require_confirmation:
            result = pending.executor()
            msg = result.get("message") or result.get("raw_output") or json.dumps(result, indent=2)
            return BrainResponse(reply=str(msg), speak_text=pending.title + " completed.")
        return BrainResponse(
            reply=f"**Confirmation Required:** {pending.title}\n\n{pending.description}",
            speak_text=f"Confirmation required: {pending.title}. Please confirm or cancel.",
            pending_action=pending,
        )

    def _try_llm_route(self, user_text: str) -> dict[str, Any] | None:
        if self.config.ai.provider == "offline":
            return None

        system_prompt = (
            "You are ULTRON, an advanced Windows 11 AI Butler. Return ONLY a JSON object with one of these actions: "
            '{"action":"open","target":"..."} | '
            '{"action":"web_search","query":"..."} | '
            '{"action":"fetch_url","url":"..."} | '
            '{"action":"web_task","instruction":"..."} | '
            '{"action":"list_audio"} | '
            '{"action":"set_volume","percent":50} | '
            '{"action":"set_theme","dark":true} | '
            '{"action":"daily_briefing"} | '
            '{"action":"add_task","title":"..."} | '
            '{"action":"agent_build","goal":"..."} | '
            '{"action":"verify_app","target":"..."} | '
            '{"action":"system_health"} | '
            '{"action":"check_updates"} | '
            '{"action":"install_package","package":"..."} | '
            '{"action":"read_email"} | '
            '{"action":"send_email","to":"...","subject":"...","body":"..."} | '
            '{"action":"process_data","path":"..."} | '
            '{"action":"design_win11","topic":"..."} | '
            '{"action":"scaffold_win11","project":"..."} | '
            '{"action":"chat","reply":"..."}.'
        )
        res = self.butler.llm.generate(
            f"User: {user_text}", system_prompt=system_prompt, temperature=0.1, max_tokens=450
        )
        if not res.ok:
            return None
        return extract_json_object(res.text)
