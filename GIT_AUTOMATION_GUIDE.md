# ULTRON Git Automation & Multi-Agent Session Guide

This guide describes ULTRON's hardened, non-destructive Git automation designed for **multi-laptop collaboration** across **Main**, **Antigravity**, and **OpenAI Codex**.

---

## 1. Repository & Worktree Architecture

- **GitHub Remote (`origin`):** `https://github.com/DevarapalliCharan359/ULTRON.git`
- **Container Folder (not a Git repo):** `C:\Users\DEVARAPALLI CHARAN\Desktop\Charan\Ai Projects\ultron`

| Role | Linked Worktree Path | Expected Branch | Automated Commits / Pushes? |
| --- | --- | --- | --- |
| **Main (Testing)** | `...\ultron\main` | `main` | **Never** (protected baseline) |
| **Antigravity (Backend / AI)** | `...\ultron\workspaces\ultron-antigravity` | `feature/llm-improvements` | Only after explicit `END_ULTRON_SESSION.ps1` + full verification |
| **OpenAI Codex (Voice / UI / Animations)** | `...\ultron\workspaces\ultron-codex` | `feature/voice-ui` | Only after explicit `END_ULTRON_SESSION.ps1` + full verification |

All three directories share one Git object database (`main\.git`) via linked Git worktrees, keeping working trees, staging indexes, `index.lock`, `.venv`, and session markers strictly isolated.

### Runtime State Directories (outside Git)
- **Persistent Locks:** `%USERPROFILE%\.ultron\locks\` (`global_git_sync.lock`)
- **Session Markers:** `%USERPROFILE%\.ultron\sessions\` (`antigravity.session.json`, `codex.session.json`, `*.session.lock`, and `archive\`)
- **Logs:** `%USERPROFILE%\.ultron\logs\git_sync.log`
- **Backups:** `%USERPROFILE%\.ultron\backups\`

---

## 2. Scripts (`scripts\git-workflow\`)

| Script | Responsibility |
| --- | --- |
| `_UltronGitCommon.ps1` | Shared core helpers: worktree-aware paths, `CommandLineToArgvW` UTF-8 `Invoke-GitRaw`, persistent exclusive locking (`Invoke-WithUltronFileLock`), NUL-delimited working-tree + index snapshot (`Get-WorkspaceSnapshot`), secret rules/redaction, strict CAS session transitions, and lock/session-safe `Sync-FeatureWorkspace`. |
| `START_ULTRON_SESSION.ps1` | Starts (or `-AttachExisting` attaches with identity verification to) an isolated `active` session. Supports read-only `-DryRun`. |
| `END_ULTRON_SESSION.ps1` | Explicitly completes an active session (capturing `HEAD`, full NUL-delimited snapshot digest, staged digest, and eligible paths) OR safely recovers an abandoned session (`-RecoverAbandoned -Reason "..."`). Supports read-only `-DryRun`. |
| `OPEN_ANTIGRAVITY_WORKSPACE.ps1` | Validates workspace/Git/session/app availability *before* creating a session, runs safe pre-session sync (never on an active session), prevents duplicate IDE windows, rolls back *only* a session it created if launch throws, and supports strictly read-only `-DryRun` and `-SkipSync`. |
| `OPEN_CODEX_WORKSPACE.ps1` | Same strict launcher workflow for OpenAI Codex (or `-VSCode`), keeping clipboard/launch untouched in `-DryRun`. |
| `SYNC_ANTIGRAVITY.ps1` / `SYNC_CODEX.ps1` | Manual lock-coordinated, session-safe sync wrappers around `Sync-FeatureWorkspace` (supports `-DryRun` and `-NoFetch`). |
| `SYNC_MAIN.ps1` | Lock-coordinated `--ff-only` updater for `main` from approved `origin/main` (supports `-DryRun`). |
| `AUTO_SYNC_ULTRON.ps1` | 3-hour scheduled worker (`ULTRON-AutoGitSync`, currently **Disabled**). Enforces explicit authorization, `-DryRun` immutability, separate `-FetchOnly` mode, isolated timed test runs, 25-step commit pipeline, and ordinary non-force push with `ls-remote` verification. |
| `TEST_GIT_AUTOMATION.ps1` | Isolated regression & multi-laptop test suite (runs strictly in temporary sandboxes with local bare remotes; never touches GitHub or live ULTRON repos). |
| `CHECK_ULTRON_STATUS.ps1` / `ULTRON_GIT_DASHBOARD.ps1` | Status inspection tools across all three worktrees. |
| `BACKUP_ULTRON.ps1` | Creates timestamped Git bundle + patch + untracked + `.env`/`.db` snapshots. |
| `REGISTER_AUTO_SYNC_TASK.ps1` | Task registration helper (**do not run** unless intentionally registering/enabling the task). |

---

## 3. Locking Architecture (Deadlock-Free, Persistent Handles)

- Every lock uses an exclusive OS file handle (`FileShare.None`) via `Invoke-WithUltronFileLock`.
- **Lock files are persistent and NEVER deleted on release.** Holding the exclusive handle — not file existence or PID contents — proves ownership. This eliminates the unlink/recreate double-lock race.
- Handles are always flushed and disposed inside `finally` blocks, so exceptions never leave locks stuck.
- **Consistent acquisition order (prevents deadlocks):**
  1. **Outer:** `global_git_sync.lock` (shared by `AUTO_SYNC_ULTRON.ps1`, `Sync-FeatureWorkspace`, `SYNC_ANTIGRAVITY.ps1`, `SYNC_CODEX.ps1`, `SYNC_MAIN.ps1`, and launcher pre-session sync).
  2. **Inner:** `<workspace>.session.lock` (`antigravity` before `codex` if both are ever touched).
- If a process crashes, the OS releases its file handle immediately; diagnostic timestamps inside the persistent lock file are informational only.

---

## 4. Session Lifecycle

```text
START  -->  ACTIVE  -->  COMPLETED (ready_for_auto_commit=true)  -->  COMMITTED (CAS)  -->  PUSHED & VERIFIED (CAS, ready=false)
              |
              +-->  RECOVERED (manual -RecoverAbandoned -Reason "...", unique archive, ready=false)
```

- **Creation:** Validates workspace identity, normalized path, Git top-level, expected remote, expected branch, repo integrity, schema version (`1`), zero active Git operations, and zero `index.lock`.
- **Attachment (`-AttachExisting`):** Validates session ID (if provided), workspace name, workspace path, branch, `git_common_dir`, and `state == "active"`. Increments `window_count` without resetting `started_at`.
- **Active-Session Protection:** `Sync-FeatureWorkspace` refuses to fast-forward or merge any workspace whose session is `active`, `invalid`/`corrupt`, or `completed` with pending `ready_for_auto_commit=true`.
- **Completion (`END_ULTRON_SESSION.ps1`):** Captures `HEAD` + full NUL-delimited snapshot digest (`status --porcelain=v1 -z -uall`, `ls-files -s -z`, `diff --cached --name-status -z -M`, and raw-byte SHA-256 of working-tree files). Rejects auto-commit authorization if any file is partially staged (`MM`/`AM`/`RM`) or an excluded file is staged.
- **Recovery (`-RecoverAbandoned -Reason "..."`):** Requires explicit non-empty reason, copies the prior marker to a unique timestamp + GUID filename under `sessions\archive\` (never overwrites), and sets `ready_for_auto_commit = false`. Uncommitted files are never deleted or auto-committed.
- **No Timeouts:** An `active` session never expires automatically.

---

## 5. Snapshot & Commit Authorization Pipeline

Snapshots use **NUL-delimited (`-z`) UTF-8 Git output** with `core.quotepath=false` and `CommandLineToArgvW` quoting to handle spaces, Unicode, quotes, binary files, deletions, renames, and index-only changes deterministically.

Excluded paths (never eligible for auto-commit): `.venv/`, `__pycache__/`, `*.py[cod]`, `.env` / `.env.*` (`.env.example` is explicitly allowed), `*.key`, `*.pem`, `*.pfx`, `*.p12`, `*.tmp`, `*.bak`, `*.db`, `*.sqlite*`, `dist/`, `build/`, `outputs/`, and `*.log` (except `CODEX_ACTIVITY_LOG.txt`).

**Automatic commit occurs ONLY when ALL 25 gates pass:**
1. Valid repo, top-level, remote, and expected feature branch (never `main`).
2. Session `completed`, `ready_for_auto_commit = true`, matching workspace/branch/path/ID.
3. Exact match of `completed_head_sha`, `completed_dirty_digest`, and `completed_staged_digest`.
4. Zero excluded staged files, zero partial staging (`MM`/`AM`/`RM`).
5. Secondary quiet-period check (`-SettleSeconds`, never authorizes commits alone).
6. Secret scan clean (logs filename + rule label only, never secret text).
7. Isolated timed tests pass (`PYTHONPYCACHEPREFIX` + temp `USERPROFILE`/`HOME` + API keys stripped; missing test suites fail; timed-out process trees are killed via `taskkill /T /F`).
8. **Post-test snapshot recalculation** matches pre-test snapshot exactly (aborts if tests mutated files).
9. Global lock held; session & repo revalidated; only approved eligible files staged (`git add --`, never `git add -A`).
10. Post-stage path set matches approved eligible paths exactly, **staged blob SHAs** match authorized index/expected Git blobs, zero excluded/extra files staged.
11. Final session authorization revalidation immediately before `git commit`.
12. Strict compare-and-update (`Update-UltronSessionCommittedHead`) checks session ID, previous HEAD, completion digest, branch, workspace path, and state. If CAS fails after commit, **push is aborted** and `RECOVERY_REQUIRED` is logged with the new commit SHA.

---

## 6. Push Safety & Divergence Handling

- **Never force-pushes** (`--force` / `--force-with-lease` are forbidden).
- **Never pushes `main` automatically.**
- Before pushing: revalidates workspace, branch, remote, session ID/state/`ready_for_auto_commit`, authorized commit SHA, clean working tree/index, zero locks/active ops, and `BehindRemote == 0`.
- If the remote branch advanced or rejects push as non-fast-forward: logs `REMOTE_BRANCH_DIVERGED` / `REMOTE_REJECTED_OR_DIVERGED` and stops safely.
- After ordinary `git push -u origin <branch>`: verifies remote 40-char SHA via `git ls-remote`, then calls strict CAS `Complete-UltronSessionAutoSync`. If that update fails after push, logs `RECOVERY_REQUIRED` instead of reporting success.

---

## 7. `-DryRun` vs. `-FetchOnly`

- **`-DryRun` (genuinely read-only):** Zero `fetch`, `merge`, `checkout`, `add`, `commit`, `push`, lock creation, session writes, bytecode generation, clipboard writes, or app launches.
  ```powershell
  .\AUTO_SYNC_ULTRON.ps1 -DryRun
  .\OPEN_ANTIGRAVITY_WORKSPACE.ps1 -DryRun
  .\OPEN_CODEX_WORKSPACE.ps1 -DryRun
  .\SYNC_ANTIGRAVITY.ps1 -DryRun
  ```
- **`-FetchOnly` (explicit network fetch only):** Acquires global lock, checks `main` locks/active ops, runs `git fetch origin --prune`, logs result, and exits without committing, merging, or pushing.
  ```powershell
  .\AUTO_SYNC_ULTRON.ps1 -FetchOnly
  ```

---

## 8. Multi-Laptop Workflow & Conflict Resolution

### Normal Workflow (Laptop A / Laptop B)
1. **Before work:** Run `.\CHECK_ULTRON_STATUS.ps1` (or `.\OPEN_ANTIGRAVITY_WORKSPACE.ps1` / `.\OPEN_CODEX_WORKSPACE.ps1`) to fetch and fast-forward/merge cleanly while no session is active.
2. **During work:** Keep session `active`. Automation will never alter or commit your branch.
3. **Finishing work:** Review `git status` and `git diff`, run tests, then either commit & push manually OR run:
   ```powershell
   .\END_ULTRON_SESSION.ps1 -Workspace Antigravity -Note "Summary of completed work"
   ```
4. **Switching laptops:** Confirm remote commit exists (`git ls-remote origin refs/heads/feature/llm-improvements`) before opening the other laptop and pulling (`.\SYNC_ANTIGRAVITY.ps1`).

### If Divergence or Conflicts Occur
- Never force-push or run `git reset --hard` / `git clean -fd`.
- Snapshot everything first: `.\BACKUP_ULTRON.ps1 -Label "pre_conflict"`.
- Inspect conflicts (`git status`, `git diff --merge`), resolve carefully preserving intent from both laptops/agents, re-run full `.venv` tests, and commit cleanly.

---

## 9. Running Tests & Checking Status

```powershell
# Run the isolated Git automation regression suite (zero GitHub touches)
cd "C:\Users\DEVARAPALLI CHARAN\Desktop\Charan\Ai Projects\ultron\workspaces\ultron-antigravity\scripts\git-workflow"
.\TEST_GIT_AUTOMATION.ps1 -IncludeRealDryRun

# Inspect all worktrees and recent logs
.\CHECK_ULTRON_STATUS.ps1
Get-Content "$env:USERPROFILE\.ultron\logs\git_sync.log" -Tail 40
Select-String -Path "$env:USERPROFILE\.ultron\logs\git_sync.log" -Pattern "\[ERROR\]|\[CONFLICT\]|\[SECURITY\]|\[RECOVERY_REQUIRED\]|\[POSTPONE\]"

# Read-only scheduled task check (task remains Disabled until you explicitly enable it)
Get-ScheduledTask -TaskName "ULTRON-AutoGitSync" | Select-Object TaskName, State
Get-ScheduledTaskInfo -TaskName "ULTRON-AutoGitSync" | Select-Object LastRunTime, LastTaskResult, NextRunTime
```

---

## 10. Recovery Runbooks

1. **Abandoned or crashed session:** `.\END_ULTRON_SESSION.ps1 -Workspace Antigravity -RecoverAbandoned -Reason "Describe cause"`. Review `git status` / `git diff` manually before committing or authorizing a new session.
2. **Corrupt session marker / schema mismatch:** Same `-RecoverAbandoned -Reason "Corrupt marker"` command (archives old file safely to `sessions\archive\`).
3. **`RECOVERY_REQUIRED` after commit (CAS failure):** Do not re-run blindly. Check `git log -1` and the session JSON in `%USERPROFILE%\.ultron\sessions\`, inspect the commit SHA logged in `git_sync.log`, recover the session marker, and push manually after verifying tests.
4. **`RECOVERY_REQUIRED` after push (session update failure):** Remote already holds the verified commit SHA. Recover the session marker (`-RecoverAbandoned -Reason "Post-push session update failed"`) after confirming `git status` is clean and remote SHA matches `HEAD`.
5. **Stale `index.lock`:** Confirm zero `git.exe` processes exist (`Get-Process -Name git -ErrorAction SilentlyContinue`), inspect the lock timestamp, and only then handle manually.
6. **Network/auth failure:** Local commits and edits remain untouched; run `.\AUTO_SYNC_ULTRON.ps1 -FetchOnly` once back online.
7. **Failed or timed-out test:** Check `diag=` in `git_sync.log`, reproduce in the workspace `.venv`, fix, and start/end a fresh session.
8. **Manual pre-launch override:** `.\OPEN_ANTIGRAVITY_WORKSPACE.ps1 -SkipSync` (displays a loud warning; still blocks wrong branch/remote/locks/conflicts and incompatible sessions).

---

## 11. Security Restrictions

- Never commit `.env`, API keys (`gsk_`, `AIza`, `sk-`, `hf_`, `ghp_`, `github_pat_`, `AKIA`, `xox*`, `ya29.`), private keys, or databases.
- Never print secrets in logs (`Protect-UltronLogText` redacts known token prefixes and secret hits report only file path + rule label).
- Never merge feature branches into `main` automatically; always review via GitHub Pull Request.
- Keep `ULTRON-AutoGitSync` **Disabled** until the upgraded scripts are reviewed, merged to `main`, synced via `SYNC_MAIN.ps1`, and verified with `.\AUTO_SYNC_ULTRON.ps1 -DryRun`.
