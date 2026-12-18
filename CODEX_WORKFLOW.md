# ULTRON Codex workflow

## Assignment

Work only in `C:\Users\DEVARAPALLI CHARAN\Desktop\Charan\Ai Projects\ultron\workspaces\ultron-codex` on `feature/voice-ui`.
The remote is `https://github.com/DevarapalliCharan359/ULTRON.git`.
Verify that this directory is a Git worktree. Stop if the path, branch, or remote is wrong.
The main and Antigravity worktrees are outside the scope of normal development.
Do not create a second repository or copy the project.

## Before every task

1. Record the full new prompt in `CODEX_ACTIVITY_LOG.txt` before implementation. Give revisions their own entry and reference the earlier prompt.
2. Check the current directory, repository root, remote, branch, worktree list, HEAD, status, log, staged and unstaged diffs, untracked files, and branch tracking.
3. Run `git fetch origin --prune`. Inspect `origin/main` and compare it with HEAD using `git rev-list --left-right --count origin/main...HEAD`. Inspect feature-branch tracking and any in-progress merge or rebase.
4. If HEAD already contains the fetched main, no integration is needed. If the worktree is clean and main has new commits, merge `origin/main` into the feature branch while preserving feature commits. Verify the result.
5. If local work would make synchronization unsafe, leave it intact and ask for a decision. Never blindly stash, reset, or overwrite it. Examine conflicts and resolve them only when the intended result is clear. Otherwise report the conflicting files and wait.
6. Inspect the updated architecture, relevant interfaces, dependencies, and tests before editing. Use Antigravity changes only after they reach main or the user explicitly authorizes their integration.

## Responsibilities and coordination

Codex owns voice, audio, speech recognition, text-to-speech, animation, voice-related UI, and interface interactions.
Antigravity owns LLM integrations, reasoning, conversational logic, memory, and core AI architecture.
Preserve existing features, settings, shortcuts, and interfaces. Inspect callers before changing shared interfaces, document necessary changes, and test integration.
If work requires an Antigravity-owned change, describe the dependency and coordinate it instead of redesigning that module independently.

Keep animations responsive and lightweight on Windows 11. Consider the Ryzen 5 8645HS, 16 GB RAM, and NVIDIA GPU target. Prefer native Windows and the existing Python environment. Avoid Docker or WSL dependencies for features that run natively.

## Implementation and testing

Plan a focused change and record meaningful milestones. Run relevant tests using the project's configured Python environment and check affected UI and voice behavior where practical.
Report actual results, including failures, unavailable audio or network checks, and performance observations. Preserve existing unrelated work.
Record files created, modified, or deleted, reasons for deletions, dependencies, architecture decisions, known issues, and test results in the activity log.

## Saving and publishing

1. Inspect `git status`, `git diff`, and `git diff --staged`. Check intended files for secrets, unrelated changes, and accidental configuration edits.
2. Stage only explicitly named task files. Never use a broad add command when unrelated work exists. If unrelated files are already staged, preserve their staged content and use `git commit --only -- <intended paths>` after staging new intended files.
3. Create a descriptive commit on `feature/voice-ui`. Verify the commit contains only the intended files and that previous staged and unstaged work remains intact.
4. Push normally to `origin feature/voice-ui`. Never push to main or force-push. Inspect the remote branch and verify it contains the commit.
5. Create or update a pull request from `feature/voice-ui` to `main`. Record its URL and status. The user must review and approve it. Never merge it automatically.
6. Append commit, upload, and pull-request results to the activity log. Commit and push a final log update if needed. Record any unresolved publishing issue accurately.

## Data protection

Never discard uncommitted work, delete branches without approval, or modify the other worktrees.
Do not run `git reset --hard` without explicit permission, run `git clean -fd`, or force-push.
Do not commit credentials, tokens, passwords, or other secrets. If a prompt contains one, redact the secret and note the redaction in the entry.
Do not overwrite historical records. Treat existing staged work as belonging to its owner until its inclusion is explicitly authorized.

## Activity logging

Keep one append-only plain-text file, `CODEX_ACTIVITY_LOG.txt`.
Give each new prompt a sequential number, date and time, exact available wording, objective, affected components, status, and clarifications.
Record follow-ups separately. Mark incomplete or reconstructed history and its source.
Append numbered change entries with the related prompt, timestamp, actual changes and files, decisions, dependencies, tests and results, known issues, local save, commit, branch, push, PR, and merge status.
Distinguish planned, implemented, tested, saved, committed, uploaded, awaiting review, and merged work. Append corrections and later status updates rather than editing past entries.
Report the latest fetched main commit, synchronization result, files, tests, performance considerations, local and remote status, PR, prompt and change numbers, and remaining issues after each task.
