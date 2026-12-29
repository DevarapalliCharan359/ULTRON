"""Restricted AST-guarded Python code & unit-test execution verifier.

Safety guarantees:
- Runs strictly inside a fresh temporary directory with isolated USERPROFILE/HOME/APPDATA/LOCALAPPDATA/PYTHONPYCACHEPREFIX.
- Strips live API keys and secret environment variables from the child process.
- Enforces an explicit stdlib import allowlist + dangerous call/attribute AST guard before execution.
- Hard timeout with Windows process-tree termination (taskkill /T /F /PID).
- Never reports 'Verified' unless code actually executed and passed.
"""

from __future__ import annotations

import ast
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

SAFE_STDLIB_IMPORTS: frozenset[str] = frozenset(
    {
        "__future__", "abc", "array", "base64", "bisect", "collections", "contextlib",
        "copy", "dataclasses", "datetime", "decimal", "difflib", "enum", "fractions",
        "functools", "hashlib", "heapq", "hmac", "io", "itertools", "json", "math",
        "numbers", "operator", "pprint", "queue", "random", "re", "statistics",
        "string", "struct", "textwrap", "threading", "time", "typing", "unittest",
        "warnings",
    }
)

BLOCKED_CALL_NAMES: frozenset[str] = frozenset(
    {
        "eval", "exec", "compile", "__import__", "breakpoint", "input",
        "globals", "locals", "vars", "getattr", "setattr", "delattr",
    }
)

BLOCKED_ATTR_NAMES: frozenset[str] = frozenset(
    {
        "system", "popen", "rmtree", "spawn", "fork", "execv", "execl",
        "__subclasses__", "__builtins__", "__globals__", "__code__",
        "__loader__", "__spec__",
    }
)

_SECRET_ENV_PATTERNS = re.compile(
    r"(?:API_KEY|SECRET|TOKEN|PASSWORD|CREDENTIAL|AUTH|PRIVATE_KEY|COOKIE)",
    re.IGNORECASE,
)
_FENCE_PY_RE = re.compile(r"```(?:python|py)\s*\r?\n(.*?)```", re.DOTALL | re.IGNORECASE)


@dataclass
class VerificationResult:
    """Honest, structured outcome of attempting to verify Python code/tests."""

    executed: bool = False
    verified: bool = False
    ok: bool = False
    blocked: bool = False
    timed_out: bool = False
    passed: int = 0
    failed: int = 0
    total: int = 0
    duration_ms: float = 0.0
    violations: list[str] = field(default_factory=list)
    stdout: str = ""
    stderr: str = ""
    badge: str = "Unverified"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def extract_python_blocks(text: str) -> list[str]:
    """Extract fenced Python blocks from markdown text without mutating indentation."""
    return [m.group(1) for m in _FENCE_PY_RE.finditer(text or "") if m.group(1).strip()]


def has_runnable_tests(code: str) -> bool:
    """Return True when Python source appears to define unittest cases or top-level asserts."""
    if not (code or "").strip():
        return False
    return bool(
        re.search(r"\bunittest\.TestCase\b|\bunittest\.main\s*\(|\bdef\s+test_\w+\s*\(", code)
        or re.search(r"(?m)^assert\s+", code)
    )


def audit_sandbox_ast(code: str) -> list[str]:
    """Return static security violations blocking unsafe imports, calls, or path escapes."""
    try:
        tree = ast.parse(code or "")
    except SyntaxError as exc:
        return [f"syntax_error: line {exc.lineno}: {exc.msg}"]

    violations: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root_mod = alias.name.split(".", 1)[0]
                if root_mod not in SAFE_STDLIB_IMPORTS:
                    violations.append(f"blocked_import: {alias.name}")
        elif isinstance(node, ast.ImportFrom):
            mod = (node.module or "").split(".", 1)[0]
            if node.level > 0 or mod not in SAFE_STDLIB_IMPORTS:
                violations.append(f"blocked_import_from: {node.module or '.'}")
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name):
                fn = node.func.id
                if fn in BLOCKED_CALL_NAMES:
                    violations.append(f"blocked_call: {fn}")
                elif fn == "open" and node.args:
                    first = node.args[0]
                    if isinstance(first, ast.Constant) and isinstance(first.value, str):
                        raw_p = first.value.replace("\\", "/")
                        if raw_p.startswith("/") or ".." in raw_p.split("/") or re.match(r"^[A-Za-z]:", raw_p):
                            violations.append(f"blocked_file_path: {first.value[:80]}")
            elif isinstance(node.func, ast.Attribute):
                if node.func.attr in BLOCKED_ATTR_NAMES:
                    violations.append(f"blocked_attr_call: {node.func.attr}")
        elif isinstance(node, ast.Attribute):
            if node.attr in {"__subclasses__", "__builtins__", "__globals__", "__code__"}:
                violations.append(f"blocked_dunder: {node.attr}")
    return violations


def _build_isolated_env(sandbox_dir: Path) -> dict[str, str]:
    app_roaming = sandbox_dir / "AppData" / "Roaming"
    app_local = sandbox_dir / "AppData" / "Local"
    pycache = sandbox_dir / "pycache"
    for d in (app_roaming, app_local / "Microsoft" / "Windows" / "PowerShell", pycache):
        d.mkdir(parents=True, exist_ok=True)
    env: dict[str, str] = {}
    for k, v in os.environ.items():
        if _SECRET_ENV_PATTERNS.search(k):
            continue
        env[k] = v
    env["USERPROFILE"] = str(sandbox_dir)
    env["HOME"] = str(sandbox_dir)
    env["APPDATA"] = str(app_roaming)
    env["LOCALAPPDATA"] = str(app_local)
    env["TEMP"] = str(sandbox_dir)
    env["TMP"] = str(sandbox_dir)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONPYCACHEPREFIX"] = str(pycache)
    env["PYTHONNOUSERSITE"] = "1"
    return env


def _parse_unittest_counts(stdout: str, stderr: str) -> tuple[int, int, int]:
    combined = f"{stdout}\n{stderr}"
    m_ran = re.search(r"Ran\s+(\d+)\s+test", combined)
    total = int(m_ran.group(1)) if m_ran else 0
    failed = 0
    m_fail = re.search(r"failures=(\d+)", combined)
    m_err = re.search(r"errors=(\d+)", combined)
    if m_fail:
        failed += int(m_fail.group(1))
    if m_err:
        failed += int(m_err.group(1))
    if failed == 0 and re.search(r"\bFAILED\b", combined):
        failed = max(1, total)
    passed = max(0, total - failed)
    return passed, failed, total


def _kill_process_tree(pid: int) -> None:
    if os.name == "nt":
        try:
            subprocess.run(
                ["taskkill", "/T", "/F", "/PID", str(pid)],
                capture_output=True,
                timeout=5,
                check=False,
            )
            return
        except Exception:
            pass
    try:
        os.kill(pid, 9)
    except OSError:
        pass


def verify_python_code(
    code: str,
    *,
    timeout_sec: float = 10.0,
    allow_execution: bool = True,
    python_exe: str | None = None,
) -> VerificationResult:
    """Statically audit and (when allowed) execute Python code inside an isolated temp sandbox."""
    src = (code or "").strip()
    if not src:
        return VerificationResult(badge="Unverified (empty code)")

    violations = audit_sandbox_ast(src)
    if violations:
        return VerificationResult(
            executed=False,
            verified=False,
            ok=False,
            blocked=True,
            violations=violations,
            badge=f"Blocked: {violations[0]}",
        )

    if not allow_execution:
        return VerificationResult(
            executed=False,
            verified=False,
            ok=True,
            badge="Unverified (execution disabled by policy)",
        )

    tmp_dir = Path(tempfile.mkdtemp(prefix="ultron_code_verify_"))
    script_path = tmp_dir / "snippet.py"
    harness_path = tmp_dir / "_run_harness.py"
    t0 = time.perf_counter()
    try:
        script_path.write_text(src + "\n", encoding="utf-8")
        # Ensure unittest suites run cleanly even if snippet omits `if __name__ == '__main__': unittest.main()`
        harness_code = (
            "import runpy, sys, unittest\n"
            "ns = runpy.run_path('snippet.py', run_name='__main__')\n"
            "if 'unittest' in sys.modules and not any(v is unittest.main for v in ()): pass\n"
        )
        # Simpler reliable harness: if snippet defines unittest.TestCase subclasses and didn't call unittest.main, run them.
        if "unittest.TestCase" in src and "unittest.main(" not in src:
            harness_code = (
                "import runpy, sys, unittest\n"
                "ns = runpy.run_path('snippet.py', run_name='ultron_snippet')\n"
                "loader = unittest.TestLoader()\n"
                "suite = unittest.TestSuite()\n"
                "for val in ns.values():\n"
                "    if isinstance(val, type) and issubclass(val, unittest.TestCase) and val is not unittest.TestCase:\n"
                "        suite.addTests(loader.loadTestsFromTestCase(val))\n"
                "if suite.countTestCases() > 0:\n"
                "    res = unittest.TextTestRunner(verbosity=2).run(suite)\n"
                "    sys.exit(0 if res.wasSuccessful() else 1)\n"
            )
        else:
            harness_code = "import runpy\nrunpy.run_path('snippet.py', run_name='__main__')\n"
        harness_path.write_text(harness_code, encoding="utf-8")

        py = python_exe or sys.executable
        env = _build_isolated_env(tmp_dir)
        proc = subprocess.Popen(
            [py, "-I", "-B", str(harness_path)],
            cwd=str(tmp_dir),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        try:
            stdout, stderr = proc.communicate(timeout=max(0.5, float(timeout_sec)))
        except subprocess.TimeoutExpired:
            _kill_process_tree(proc.pid)
            try:
                stdout, stderr = proc.communicate(timeout=2)
            except Exception:
                stdout, stderr = "", ""
            dur = round((time.perf_counter() - t0) * 1000.0, 2)
            return VerificationResult(
                executed=True,
                verified=False,
                ok=False,
                timed_out=True,
                duration_ms=dur,
                stdout=(stdout or "")[:2000],
                stderr=(stderr or "")[:2000],
                badge=f"Failed: timed out after {timeout_sec:g}s",
            )

        dur = round((time.perf_counter() - t0) * 1000.0, 2)
        passed, failed, total = _parse_unittest_counts(stdout or "", stderr or "")
        ok = proc.returncode == 0
        if ok and total > 0:
            badge = f"Verified: {passed}/{total} tests passed"
        elif ok:
            badge = "Verified: ran cleanly (no assertions/tests counted)"
        elif total > 0:
            badge = f"Failed: {failed}/{total} tests failed"
        else:
            badge = f"Failed: exit code {proc.returncode}"
        return VerificationResult(
            executed=True,
            verified=ok,
            ok=ok,
            passed=passed,
            failed=failed,
            total=total,
            duration_ms=dur,
            stdout=(stdout or "")[:3000],
            stderr=(stderr or "")[:3000],
            badge=badge,
        )
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def verify_reply_python_blocks(
    reply_text: str,
    *,
    timeout_sec: float = 10.0,
    allow_execution: bool = True,
) -> VerificationResult:
    """Combine fenced Python blocks when a response splits implementation and unit tests across blocks."""
    blocks = extract_python_blocks(reply_text)
    if not blocks:
        return VerificationResult(badge="Unverified (no Python blocks)")
    combined = "\n\n".join(blocks)
    if not has_runnable_tests(combined) and len(blocks) == 1:
        return verify_python_code(combined, timeout_sec=timeout_sec, allow_execution=allow_execution)
    return verify_python_code(combined, timeout_sec=timeout_sec, allow_execution=allow_execution)


def verify_and_revise_code_reply(
    draft_text: str,
    *,
    user_text: str,
    llm_router: Any = None,
    allow_execution: bool = False,
    timeout_sec: float = 10.0,
) -> tuple[str, VerificationResult, bool]:
    """Optionally verify self-generated Python code/tests and perform at most one silent fix pass."""
    blocks = extract_python_blocks(draft_text)
    if not blocks:
        return draft_text, VerificationResult(badge="Unverified"), False
    res = verify_reply_python_blocks(draft_text, timeout_sec=timeout_sec, allow_execution=allow_execution)
    if res.ok or res.blocked or not res.executed or llm_router is None:
        return draft_text, res, False

    diag = (res.stderr or res.stdout or res.badge)[:2000]
    try:
        rev = llm_router.generate(
            (
                f"Original user request:\n{user_text[:1500]}\n\n"
                f"Draft answer with Python code:\n{draft_text[:6000]}\n\n"
                f"Sandbox verification failure:\n{diag}\n\n"
                "Fix ONLY the bug(s) causing the failure. Keep formatting, explanations, and tests accurate. "
                "Return ONLY the corrected final answer."
            ),
            system_prompt="You are ULTRON fixing a verified code or unit-test bug. Return ONLY the corrected answer.",
            temperature=0.1,
            max_tokens=2048,
            background=True,
        )
        if not getattr(rev, "ok", False) or not (getattr(rev, "text", "") or "").strip():
            return draft_text, res, False
        candidate = rev.text.strip()
        recheck = verify_reply_python_blocks(candidate, timeout_sec=timeout_sec, allow_execution=allow_execution)
        if recheck.ok or (recheck.executed and recheck.failed < res.failed):
            return candidate, recheck, True
    except Exception:
        pass
    return draft_text, res, False
