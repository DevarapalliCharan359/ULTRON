# ULTRON Multi-Agent Git & Workspace Development Workflow

## 1. Repository & Directory Topology

- **GitHub Source of Truth:** `https://github.com/DevarapalliCharan359/ULTRON.git`
- **Root Container (NOT a Git repo):** `C:\Users\DEVARAPALLI CHARAN\Desktop\Charan\Ai Projects\ultron`

| Role | Directory | Git Branch | Python Environment |
| --- | --- | --- | --- |
| **Main Testing Workspace** | `C:\Users\DEVARAPALLI CHARAN\Desktop\Charan\Ai Projects\ultron\main` | `main` | `main\.venv` |
| **Antigravity Workspace** | `C:\Users\DEVARAPALLI CHARAN\Desktop\Charan\Ai Projects\ultron\workspaces\ultron-antigravity` | `feature/llm-improvements` | `workspaces\ultron-antigravity\.venv` |
| **OpenAI Codex Workspace** | `C:\Users\DEVARAPALLI CHARAN\Desktop\Charan\Ai Projects\ultron\workspaces\ultron-codex` | `feature/voice-ui` | `workspaces\ultron-codex\.venv` |

All three directories share the same Git object database and commit history via Git Worktrees (`main\.git`), while keeping files, working trees, staged changes, and Python virtual environments 100% isolated.

---

## 2. Module Ownership Map

Based on inspection of `ultron\`, `tests\`, and `data\`:

### Antigravity (`feature/llm-improvements`)
- **Primary Modules:**
  - `ultron/core/llm_providers.py`, `ultron/core/brain.py`, `ultron/core/cognition.py`
  - `ultron/core/memory.py` (persistence, belief revision, search, backup), `ultron/core/subconscious.py`
  - `ultron/core/butler.py`, `ultron/core/rag.py`, `ultron/core/safety.py`
  - `ultron/core/transformers_engine.py`, `ultron/core/universal_assistant.py`, `ultron/core/task_runner.py`, `ultron/core/agent_builder.py`
  - `ultron/skills/web_agent.py`, `ultron/skills/mcp_client.py`, `ultron/skills/data_processor.py`
  - `data/*`, `DATASETS.md`, `INTELLIGENCE_BENCHMARK.md`, `tests/eval_intelligence.py`, `tests/eval_datasets.py`

### OpenAI Codex (`feature/voice-ui`)
- **Primary Modules:**
  - `ultron/core/voice.py`, `ultron/skills/audio_devices.py`, `VOICE_PROVIDER_EVALUATION.md`
  - `ultron/ui/app.py`, `ultron/ui/theme.py`, `ultron/ui/widgets.py`, `ultron/ui/chat_canvas.py`, `ultron/ui/avatar_data.py`
  - `ultron/ui/assets/*` (`ultron_anim.js`, Three.js/GSAP/Motion/Rive assets, SVGs)
  - `tests/test_animation_system.py`

### Shared Modules Requiring Coordination
When both agents need edits in a shared module (`ultron/config.py`, `ultron/core/memory.py`, `ultron/ui/app.py`, `tests/test_ultron.py`, `ULTRON_HISTORY.txt`, `ARCHITECTURE.md`):
1. Pull/merge the latest approved `main` into your feature branch first (`SYNC_ANTIGRAVITY.ps1` / `SYNC_CODEX.ps1`).
2. Keep edits strictly scoped to your domain section (e.g., `AppearanceConfig`/`VoiceConfig` vs `AIConfig`, Inspector memory trace vs layout/theme).
3. Never revert the other agent's merged helpers or APIs without explicit coordination.
4. Run full `unittest` + `compileall` before committing and opening/updating your PR.

---

## 3. Mandatory Pre-Task & Post-Task Agent Protocol

### Before Starting ANY New Task
1. Confirm you are in your assigned workspace (`workspaces\ultron-antigravity` or `workspaces\ultron-codex`) and branch (`feature/llm-improvements` or `feature/voice-ui`).
2. Verify `origin` points to `https://github.com/DevarapalliCharan359/ULTRON.git`.
3. Fetch GitHub (`git fetch origin --prune`) and inspect `origin/main` vs `HEAD`.
4. Check `git status`, staged files, unpushed commits, and any merge/rebase/conflict markers.
5. Run the workspace sync script (`main\scripts\git-workflow\SYNC_ANTIGRAVITY.ps1` or `SYNC_CODEX.ps1`) — never discard or force-overwrite uncommitted changes. If unfinished local work exists, preserve/commit/ask before syncing.
6. Activate and run checks strictly inside your workspace's own `.venv`.

### After Completing ANY Task
1. Save all changes only in your assigned workspace.
2. Inspect `git status` and `git diff` to ensure only intended files changed.
3. Run tests inside your own `.venv`:
   `.\.venv\Scripts\python.exe -m compileall -q ultron tests`
   `.\.venv\Scripts\python.exe -m unittest discover -s tests -v`
4. Commit your verified changes locally to your feature branch.
5. Push your feature branch cleanly (`git push -u origin <branch>`) — never force-push and never push unreviewed changes to `main`.
6. Create or update a Pull Request into `main` on GitHub.

---

## 4. Automation Scripts (`main\scripts\git-workflow\`)

- `CHECK_ULTRON_STATUS.ps1` — Full diagnostic status of `main`, `ultron-antigravity`, `ultron-codex`, remote sync, dirty files, unpushed commits, conflicts, and `.venv`.
- `SYNC_MAIN.ps1` — Safely fast-forwards `main\` to approved `origin/main`.
- `SYNC_ANTIGRAVITY.ps1` — Fetches `origin` and merges approved `origin/main` cleanly into `feature/llm-improvements` when working tree is clean.
- `SYNC_CODEX.ps1` — Fetches `origin` and merges approved `origin/main` cleanly into `feature/voice-ui` when working tree is clean.
- `BACKUP_ULTRON.ps1` — Saves timestamped `.bundle`, patches, untracked copies, and `.env`/`.db` backups under `%USERPROFILE%\.ultron\backups\`.
- `ULTRON_GIT_DASHBOARD.ps1` — Displays a side-by-side workspace status table and recent commit feed.
- `OPEN_ANTIGRAVITY_WORKSPACE.ps1` — Syncs cleanly when possible and launches Antigravity in `workspaces\ultron-antigravity`.
- `OPEN_CODEX_WORKSPACE.ps1` — Syncs cleanly when possible, copies workspace path, and opens OpenAI Codex (or `-VSCode`).

---

## 5. Pull Request & Conflict Resolution Rules

- **Strict Prohibition:** Never run `git reset --hard`, `git clean -fd`, `git push --force`, or silently delete/overwrite another contributor's work.
- **No Unreviewed Merges:** Never merge unreviewed feature branches directly into `main`. Review on GitHub PR -> Merge into `main` -> Run `SYNC_MAIN.ps1` -> Test in `main\` -> Sync the other agent's workspace (`SYNC_ANTIGRAVITY.ps1` / `SYNC_CODEX.ps1`).
- **If Conflicts Occur:** Stop immediately, run `BACKUP_ULTRON.ps1`, inspect both sides with `git diff --merge`, preserve intent from both agents, run full tests, and commit cleanly.

---

## 6. Integration Checklist Before Merging a PR to `main`

- [ ] Feature branch rebased/merged cleanly with latest `origin/main` (zero conflict markers).
- [ ] Only owned or coordinated shared modules modified (`git diff --stat main...HEAD`).
- [ ] No `.venv/`, `.env`, API keys, or temporary scratch files tracked in Git.
- [ ] `.\.venv\Scripts\python.exe -m compileall -q ultron tests` exits `0`.
- [ ] Relevant `unittest` suites pass in the agent's isolated `.venv`.
- [ ] After merging PR on GitHub, `main\scripts\git-workflow\SYNC_MAIN.ps1` succeeds and `main\.venv\Scripts\python.exe main.py` launches cleanly.
