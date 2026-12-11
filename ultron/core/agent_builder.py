"""Antigravity / Claude-style Agentic Project Builder with RAG + Multi-LLM planning."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

from ultron.core.llm_providers import LLMRouter, extract_json_object
from ultron.core.rag import RAGEngine


class AgentBuilder:
    """Plans, retrieves project context via RAG, drafts files, and stages safe workspace edits."""

    def __init__(self, llm: LLMRouter, rag: RAGEngine) -> None:
        self.llm = llm
        self.rag = rag

    def assist_project(
        self,
        goal: str,
        project_dir: str | Path | None = None,
        collection: str = "",
        provider_override: str = "",
        rag_top_k: int = 4,
    ) -> dict[str, Any]:
        """Use active LLM + RAG context to design changes or build project files."""
        context = self.rag.format_context(goal, top_k=rag_top_k, collection=collection)
        project_tree = ""
        if project_dir and Path(project_dir).is_dir():
            root = Path(project_dir)
            files = [
                str(p.relative_to(root))
                for p in root.rglob("*")
                if p.is_file() and ".git" not in p.parts and "__pycache__" not in p.parts
            ][:60]
            project_tree = "\n".join(files)

        sys_prompt = (
            "You are ULTRON's Antigravity-grade Project Architect & Coding Agent. "
            "Given the user's goal, optional project file list, and retrieved RAG context, produce a crisp plan and "
            "optionally propose concrete file writes as JSON if the user asked to build/generate code.\n"
            "If proposing file writes, return ONLY JSON matching:\n"
            '{"summary":"...","steps":["..."],"files":[{"path":"relative/path.py","content":"..."}]}\n'
            "If answering a question or architecture review without creating files, return clear Markdown."
        )
        user_prompt = f"Goal: {goal}\n"
        if project_tree:
            user_prompt += f"\nWorkspace Files:\n{project_tree}\n"
        if context:
            user_prompt += f"\nRetrieved RAG Context:\n{context}\n"

        res = self.llm.generate(
            user_prompt,
            system_prompt=sys_prompt,
            provider_override=provider_override,
            max_tokens=1800,
        )
        if not res.ok:
            return {
                "ok": False,
                "message": (
                    f"No LLM backend responded ({res.error}). "
                    "Configure Claude, Gemini, OpenAI, Ollama, or install HuggingFace `transformers` in Settings.\n\n"
                    + (f"Relevant local RAG matches:\n{context[:1200]}" if context else "")
                ),
                "proposed_files": [],
            }

        parsed = extract_json_object(res.text)
        if parsed and isinstance(parsed.get("files"), list):
            return {
                "ok": True,
                "provider": res.provider,
                "model": res.model,
                "summary": str(parsed.get("summary", "Generated project implementation plan.")),
                "steps": parsed.get("steps", []),
                "proposed_files": parsed["files"],
                "raw_text": res.text,
            }

        return {
            "ok": True,
            "provider": res.provider,
            "model": res.model,
            "summary": res.text,
            "steps": [],
            "proposed_files": [],
            "raw_text": res.text,
        }

    @staticmethod
    def apply_proposed_files(
        target_root: str | Path, files: list[dict[str, Any]]
    ) -> dict[str, Any]:
        """Write proposed files safely inside target_root (preventing path traversal)."""
        root = Path(target_root).expanduser().resolve()
        root.mkdir(parents=True, exist_ok=True)
        written: list[str] = []
        for entry in files:
            rel = str(entry.get("path", "")).strip().lstrip("\\/")
            content = str(entry.get("content", ""))
            if not rel:
                continue
            dest = (root / rel).resolve()
            try:
                dest.relative_to(root)
            except ValueError:
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(content, encoding="utf-8")
            written.append(str(dest))
        return {
            "ok": True,
            "written_count": len(written),
            "written_files": written,
            "message": f"Created/updated {len(written)} file(s) under {root}.",
        }

    @staticmethod
    def run_project_tests(project_dir: str | Path) -> dict[str, Any]:
        """Run unit tests inside a project directory."""
        root = Path(project_dir).expanduser().resolve()
        if not root.is_dir():
            return {"ok": False, "message": f"Project folder not found: {root}"}
        import sys

        proc = subprocess.run(
            [sys.executable, "-m", "unittest", "discover", "-v"],
            cwd=str(root),
            capture_output=True,
            text=True,
            timeout=90,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        out = (proc.stdout + "\n" + proc.stderr).strip()
        return {
            "ok": proc.returncode == 0,
            "returncode": proc.returncode,
            "raw_output": out[-3500:],
            "message": f"Tests {'passed' if proc.returncode == 0 else 'failed'} in {root.name}.\n```\n{out[-2500:]}\n```",
        }
