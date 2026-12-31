"""Antigravity / Claude-style Agentic Project Builder with RAG + Multi-LLM planning."""

from __future__ import annotations

import difflib
import json
import shutil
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
            "optionally propose concrete file writes/edits as JSON if the user asked to build/generate/modify code.\n"
            "If proposing file writes or search-and-replace patches, return ONLY JSON matching:\n"
            '{"summary":"...","steps":["..."],"files":[{"path":"relative/path.py","content":"..."}]}\n'
            "Or for targeted edits: "
            '{"path":"relative/path.py","search":"exact old block","replace":"new block"}\n'
            "If answering a question or architecture review without modifying files, return clear Markdown."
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
    def preview_proposed_changes(
        target_root: str | Path, files: list[dict[str, Any]], max_chars: int = 2500
    ) -> str:
        """Render a unified diff preview for proposed file creates/edits."""
        root = Path(target_root).expanduser().resolve()
        chunks: list[str] = []
        for entry in files:
            rel = str(entry.get("path", "")).strip().lstrip("\\/")
            if not rel:
                continue
            dest = (root / rel).resolve()
            try:
                dest.relative_to(root)
            except ValueError:
                continue
            old_text = dest.read_text(encoding="utf-8", errors="replace") if dest.is_file() else ""
            if "search" in entry or "replace" in entry:
                search = str(entry.get("search", ""))
                if not dest.is_file() or not search or search not in old_text:
                    continue
                new_text = old_text.replace(search, str(entry.get("replace", "")), 1)
            else:
                new_text = str(entry.get("content", ""))
            diff = "".join(
                difflib.unified_diff(
                    old_text.splitlines(keepends=True),
                    new_text.splitlines(keepends=True),
                    fromfile=f"a/{rel}",
                    tofile=f"b/{rel}",
                    n=2,
                )
            )
            if diff:
                chunks.append(diff)
        joined = "\n".join(chunks).strip()
        return joined[:max_chars]

    @staticmethod
    def validate_proposed_files(
        target_root: str | Path, files: list[dict[str, Any]]
    ) -> list[str]:
        """Validate Python AST syntax and JSON syntax on proposed writes before touching disk."""
        import ast

        root = Path(target_root).expanduser().resolve()
        errors: list[str] = []
        for entry in files:
            rel = str(entry.get("path", "")).strip().lstrip("\\/")
            if not rel:
                continue
            dest = (root / rel).resolve()
            try:
                dest.relative_to(root)
            except ValueError:
                continue
            if "search" in entry or "replace" in entry:
                if not dest.is_file():
                    continue
                prev = dest.read_text(encoding="utf-8", errors="replace")
                search = str(entry.get("search", ""))
                if not search or search not in prev:
                    continue
                content = prev.replace(search, str(entry.get("replace", "")), 1)
            else:
                content = str(entry.get("content", ""))
            ext = dest.suffix.lower()
            if ext == ".py":
                try:
                    ast.parse(content, filename=rel)
                except SyntaxError as exc:
                    errors.append(f"Python syntax error in `{rel}` line {exc.lineno}: {exc.msg}")
            elif ext == ".json":
                try:
                    json.loads(content)
                except ValueError as exc:
                    errors.append(f"JSON syntax error in `{rel}`: {exc}")
        return errors

    @staticmethod
    def apply_proposed_files(
        target_root: str | Path, files: list[dict[str, Any]]
    ) -> dict[str, Any]:
        """Validate syntax, write/patch proposed files inside target_root, and record undo backups."""
        syntax_errors = AgentBuilder.validate_proposed_files(target_root, files)
        if syntax_errors:
            return {
                "ok": False,
                "written_count": 0,
                "written_files": [],
                "undo_entries": [],
                "errors": syntax_errors,
                "message": "Aborted write due to validation error(s): " + "; ".join(syntax_errors),
            }

        root = Path(target_root).expanduser().resolve()
        root.mkdir(parents=True, exist_ok=True)
        written: list[str] = []
        undo_entries: list[dict[str, Any]] = []
        warnings: list[str] = []
        for entry in files:
            rel = str(entry.get("path", "")).strip().lstrip("\\/")
            if not rel:
                continue
            dest = (root / rel).resolve()
            try:
                dest.relative_to(root)
            except ValueError:
                warnings.append(f"Skipped path outside workspace: {rel}")
                continue
            existed = dest.is_file()
            previous = dest.read_text(encoding="utf-8", errors="replace") if existed else ""
            if "search" in entry or "replace" in entry:
                search = str(entry.get("search", ""))
                if not existed:
                    warnings.append(f"Target file `{rel}` does not exist for patch — skipped.")
                    continue
                if not search:
                    warnings.append(f"Empty search block in `{rel}` — patch skipped.")
                    continue
                if search not in previous:
                    warnings.append(f"Search block not found in `{rel}` — patch skipped.")
                    continue
                content = previous.replace(search, str(entry.get("replace", "")), 1)
            else:
                content = str(entry.get("content", ""))
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(content, encoding="utf-8")
            import hashlib

            written_sha = hashlib.sha256(dest.read_bytes()).hexdigest().lower()
            written.append(str(dest))
            undo_entries.append(
                {
                    "path": str(dest),
                    "existed": existed,
                    "previous_content": previous,
                    "written_sha256": written_sha,
                }
            )
        return {
            "ok": True,
            "written_count": len(written),
            "written_files": written,
            "undo_entries": undo_entries,
            "warnings": warnings,
            "message": f"Created/updated {len(written)} file(s) under {root}."
            + (f" Warnings: {'; '.join(warnings)}" if warnings else ""),
        }

    @staticmethod
    def undo_file_changes(undo_entries: list[dict[str, Any]]) -> dict[str, Any]:
        """Restore or remove files modified by an earlier apply_proposed_files call."""
        restored = 0
        removed = 0
        for item in undo_entries:
            p = Path(str(item.get("path", "")))
            if item.get("existed"):
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(str(item.get("previous_content", "")), encoding="utf-8")
                restored += 1
            elif p.is_file():
                p.unlink(missing_ok=True)
                removed += 1
        return {
            "ok": True,
            "restored": restored,
            "removed": removed,
            "message": f"Reverted agent file writes ({restored} restored, {removed} removed).",
        }

    @staticmethod
    def preview_undo_entries(undo_entries: list[dict[str, Any]]) -> dict[str, Any]:
        """Generate dry-run unified diff preview and SHA-256 drift checks for reversible file actions."""
        import difflib
        import hashlib

        items: list[dict[str, Any]] = []
        has_drift = False
        for item in undo_entries or []:
            p = Path(str(item.get("path", "")))
            existed_before = bool(item.get("existed"))
            prev_content = str(item.get("previous_content", ""))
            expected_sha = str(item.get("written_sha256") or "").strip().lower()
            cur_exists = p.is_file()
            cur_content = ""
            cur_sha = ""
            if cur_exists:
                try:
                    raw = p.read_bytes()
                    cur_sha = hashlib.sha256(raw).hexdigest().lower()
                    cur_content = raw.decode("utf-8", errors="replace")
                except OSError:
                    pass
            drift = bool(expected_sha and cur_exists and cur_sha != expected_sha)
            if drift:
                has_drift = True
            target_content = prev_content if existed_before else ""
            diff_lines = list(
                difflib.unified_diff(
                    cur_content.splitlines(keepends=True),
                    target_content.splitlines(keepends=True),
                    fromfile=f"current:{p.name}",
                    tofile=f"undo:{p.name}" if existed_before else f"delete:{p.name}",
                )
            )
            items.append(
                {
                    "path": str(p),
                    "action": "restore" if existed_before else "delete",
                    "drift_detected": drift,
                    "current_sha256": cur_sha,
                    "expected_sha256": expected_sha,
                    "diff_preview": "".join(diff_lines)[:4000],
                }
            )
        return {"ok": True, "has_drift": has_drift, "items": items}

    @staticmethod
    def undo_file_changes_checked(
        undo_entries: list[dict[str, Any]],
        *,
        dry_run: bool = False,
        allow_drift: bool = False,
    ) -> dict[str, Any]:
        """Revert file changes after checking SHA-256 drift so newer edits are never silently clobbered."""
        preview = AgentBuilder.preview_undo_entries(undo_entries)
        if dry_run:
            return {**preview, "dry_run": True, "restored": 0, "removed": 0}
        if preview["has_drift"] and not allow_drift:
            return {
                "ok": False,
                "error": "Target file changed since recorded action; refusing undo to protect newer edits.",
                "has_drift": True,
                "items": preview["items"],
            }
        res = AgentBuilder.undo_file_changes(undo_entries)
        res["items"] = preview["items"]
        return res

    @staticmethod
    def audit_python_code(code: str) -> list[str]:
        """Run static AST analysis to detect syntax errors, mutable defaults, bare excepts, and unreachable code."""
        import ast

        if not isinstance(code, str) or not code.strip():
            return []
        issues: list[str] = []
        try:
            tree = ast.parse(code)
        except SyntaxError as exc:
            return [f"SyntaxError at line {exc.lineno} col {exc.offset or 1}: {exc.msg}"]

        def _check_block(stmts: list[ast.stmt]) -> None:
            terminated = False
            for st in stmts:
                if terminated:
                    issues.append(f"Unreachable statement at line {st.lineno} after return/raise/break/continue.")
                    break
                if isinstance(st, (ast.Return, ast.Raise, ast.Break, ast.Continue)):
                    terminated = True
                for child_attr in ("body", "orelse", "finalbody"):
                    sub = getattr(st, child_attr, None)
                    if isinstance(sub, list) and sub and all(isinstance(x, ast.stmt) for x in sub):
                        _check_block(sub)

        _check_block(tree.body)
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                all_defs = list(node.args.defaults) + [d for d in node.args.kw_defaults if d is not None]
                for d_val in all_defs:
                    if isinstance(d_val, (ast.List, ast.Dict, ast.Set)):
                        issues.append(
                            f"Mutable default argument in function `{node.name}` at line {node.lineno}; use `None` instead."
                        )
            elif isinstance(node, ast.ExceptHandler):
                if node.type is None:
                    issues.append(f"Bare `except:` clause at line {node.lineno}; catch specific exceptions.")
                if len(node.body) == 1 and isinstance(node.body[0], ast.Pass):
                    issues.append(f"Swallowed exception (`pass` inside except) at line {node.lineno}; log or handle explicitly.")
            elif isinstance(node, ast.Call):
                if isinstance(node.func, ast.Name) and node.func.id in {"eval", "exec"}:
                    issues.append(f"Security risk: dynamic `{node.func.id}()` call at line {node.lineno}; avoid arbitrary code execution.")
                elif isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name):
                    mod_fn = f"{node.func.value.id}.{node.func.attr}"
                    if mod_fn in {"pickle.load", "pickle.loads"}:
                        issues.append(f"Security risk: unsafe `{mod_fn}()` deserialization at line {node.lineno}; prefer JSON or signed payloads.")
                for kw in node.keywords:
                    if kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                        issues.append(f"Security risk: `shell=True` subprocess call at line {node.lineno}; pass an argument list instead.")
            elif isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Div, ast.FloorDiv, ast.Mod)):
                if isinstance(node.right, ast.Constant) and node.right.value == 0:
                    issues.append(f"ZeroDivision risk: literal divisor `0` at line {node.lineno}.")
        return issues

    @staticmethod
    def open_in_vscode(target: str | Path, line: int = 0) -> dict[str, Any]:
        """Open a file or folder in Visual Studio Code."""
        p = Path(str(target).strip().strip('"').strip("'")).expanduser()
        if not p.exists():
            return {"ok": False, "message": f"Path not found for VS Code: {p}"}
        code_exe = shutil.which("code.cmd") or shutil.which("code") or "code"
        args = [code_exe, "--goto", f"{p}:{line}"] if (line > 0 and p.is_file()) else [code_exe, str(p)]
        try:
            subprocess.Popen(args, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            return {"ok": True, "message": f"Opened `{p}` in VS Code."}
        except OSError as exc:
            return {"ok": False, "message": f"Could not launch VS Code: {exc}"}

    @staticmethod
    def run_project_tests(project_dir: str | Path) -> dict[str, Any]:
        """Run unit tests inside a project directory."""
        root = Path(project_dir).expanduser().resolve()
        if not root.is_dir():
            return {"ok": False, "message": f"Project folder not found: {root}"}
        import sys

        proc = subprocess.run(
            [sys.executable, "-B", "-m", "unittest", "discover", "-v"],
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

    def run_closed_loop_patch(
        self,
        target_root: str | Path,
        request: str,
        *,
        apply_changes: bool = False,
        rollback_on_fail: bool = True,
        max_fix_attempts: int = 1,
        test_cmd: list[str] | None = None,
        allow_roots: list[str | Path] | None = None,
    ) -> dict[str, Any]:
        """Preview-first closed-loop coding: propose -> diff -> apply (approved) -> test -> 1 fix pass -> checked undo."""
        root = Path(target_root).expanduser().resolve()
        if not root.is_dir():
            return {"ok": False, "error": f"Project folder not found: {root}"}
        if allow_roots:
            allowed = False
            for ar in allow_roots:
                try:
                    root.relative_to(Path(ar).expanduser().resolve())
                    allowed = True
                    break
                except ValueError:
                    continue
            if not allowed:
                return {"ok": False, "requires_permission": True, "error": f"Path '{root}' is outside approved project roots."}

        def _exec_tests() -> dict[str, Any]:
            if test_cmd:
                if not isinstance(test_cmd, list) or not all(isinstance(x, str) and x for x in test_cmd):
                    return {"ok": False, "returncode": -1, "raw_output": "Invalid test_cmd (must be non-empty list[str])."}
                proc = subprocess.run(
                    test_cmd,
                    cwd=str(root),
                    capture_output=True,
                    text=True,
                    timeout=90,
                    check=False,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                out = (proc.stdout + "\n" + proc.stderr).strip()
                return {"ok": proc.returncode == 0, "returncode": proc.returncode, "raw_output": out[-3500:]}
            return AgentBuilder.run_project_tests(root)

        plan = self.assist_project(root.name, request, project_path=root)
        proposed = list(plan.get("proposed_files") or [])
        if not proposed:
            return {
                "ok": False,
                "stage": "propose",
                "error": str(plan.get("reply") or "No file changes were proposed."),
            }

        val_errors = AgentBuilder.validate_proposed_files(root, proposed)
        if val_errors:
            return {"ok": False, "stage": "validate", "errors": val_errors, "message": "; ".join(val_errors)}

        preview = AgentBuilder.preview_proposed_changes(root, proposed)
        if not apply_changes:
            return {
                "ok": True,
                "stage": "preview",
                "requires_approval": True,
                "proposed_count": len(proposed),
                "diff_preview": preview,
                "summary": str(plan.get("reply") or "")[:1200],
            }

        applied = AgentBuilder.apply_proposed_files(root, proposed)
        if not applied.get("ok"):
            return {"ok": False, "stage": "apply", **applied}

        undo_stack: list[dict[str, Any]] = list(applied.get("undo_entries") or [])
        test_res = _exec_tests()
        attempts = 0
        while not test_res.get("ok") and attempts < max(0, int(max_fix_attempts or 0)):
            attempts += 1
            fix_prompt = (
                f"Original request:\n{request}\n\n"
                f"Test failure output after applying patch:\n{str(test_res.get('raw_output') or '')[:2500]}\n\n"
                "Propose minimal JSON file patches fixing ONLY the failing test(s)."
            )
            retry_plan = self.assist_project(root.name, fix_prompt, project_path=root)
            retry_files = list(retry_plan.get("proposed_files") or [])
            if not retry_files or AgentBuilder.validate_proposed_files(root, retry_files):
                break
            retry_applied = AgentBuilder.apply_proposed_files(root, retry_files)
            if not retry_applied.get("ok"):
                break
            undo_stack.extend(list(retry_applied.get("undo_entries") or []))
            test_res = _exec_tests()

        rolled_back = False
        rollback_info: dict[str, Any] = {}
        if not test_res.get("ok") and rollback_on_fail and undo_stack:
            # Roll back in reverse application order so multi-attempt edits revert cleanly
            rollback_info = AgentBuilder.undo_file_changes_checked(list(reversed(undo_stack)), dry_run=False, allow_drift=True)
            rolled_back = bool(rollback_info.get("ok"))

        return {
            "ok": bool(test_res.get("ok")),
            "stage": "verified" if test_res.get("ok") else ("rolled_back" if rolled_back else "failed"),
            "fix_attempts": attempts,
            "written_files": list(applied.get("written_files") or []),
            "diff_preview": preview,
            "test_result": test_res,
            "rolled_back": rolled_back,
            "rollback_info": rollback_info,
            "undo_entries": [] if rolled_back else undo_stack,
        }
