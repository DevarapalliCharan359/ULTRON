# ULTRON — Autonomous Windows 11 AI Butler, Voice & Multi-LLM Assistant

**Mission Progress:** **340 / 1,000** validated improvement iterations completed (`BUG-001`–`BUG-090` resolved, **440 / 440 (100.0%)** across the 20-category intelligence suite, **56 / 56** on the curated GSM8K/HumanEval dataset harness, and **48 / 48 OK** in `unittest`).

This `README.md` documents the **original ULTRON codebase**, the **core technologies** it uses, the **exact mistakes, security flaws, and intelligence gaps** uncovered during real usage and continuous auditing, and **every change made across pre-mission commits and Iterations 0–340**.

---

## 1. What the Original ULTRON Had (`1430efd`, Dec 11, 2026)

ULTRON began as a modular Windows 11 desktop assistant written in Python (`~6,500` lines across 25 core/skill/test files):

- **Interfaces (`ultron/ui/app.py`, `ultron/cli.py`, `main.py`)**:
  - PySide6 dark-themed desktop HUD with a 3-panel Settings dialog (`AI & RAG`, `Voice & Audio`, `Safety, Web & Email`), wake-word toggle, microphone/speaker selectors, interactive confirmation buttons for medium-risk actions, and a terminal CLI (`--cli`, `--voice`, `--wake`).
- **Hybrid Orchestrator (`ultron/core/brain.py`, `ultron/core/safety.py`)**:
  - Keyword/regex intent router (`~55` discrete commands) paired with `SAFE` / `CONFIRM` / `BLOCKED` safety classification and multi-LLM fallback.
- **Voice & Audio (`ultron/core/voice.py`, `ultron/skills/audio_devices.py`)**:
  - WinMM `waveIn` / `waveOut` device enumeration and WAV capture/playback, CoreAudio COM system volume/mute control, `System.Speech` W3C SSML + `edge-tts` synthesis, wake-word detection, and local Whisper ASR.
- **Butler, Memory & Local RAG (`ultron/core/butler.py`, `memory.py`, `rag.py`, `transformers_engine.py`, `agent_builder.py`)**:
  - SQLite persistence (`projects`, `tasks`, `notes`, `chat_sessions`, `chat_messages`), local hybrid RAG (MiniLM dense embeddings + TF-IDF cosine over `.py`, `.txt`, `.md`, `.pdf`, `.docx`), and an Antigravity/Claude-style `AgentBuilder` proposing workspace file changes.
- **Multi-LLM Router (`ultron/core/llm_providers.py`)**:
  - Unified routing across Anthropic Claude, Google Gemini, OpenAI-compatible APIs, local Ollama, and local HuggingFace `transformers`.
- **Windows 11 & Web Skills (`ultron/skills/`)**:
  - `web_agent.py`: HTTPS search/fetch/download with SSRF validation and SHA-256 verification.
  - `win11_settings.py`: Windows theme (Dark/Light), power plans, Lock/Sleep, Wi-Fi/DNS, Services, Processes, Env vars, Clipboard, and Screenshots.
  - `launcher.py`, `app_verifier.py`, `system_updater.py`: Registry/Start Menu app discovery, Authenticode/SHA-256 verification, `psutil` health telemetry, and `winget` / `pip` / Windows Update wrappers.
  - `email_skill.py`, `data_processor.py`, `win11_architect.py`: SMTP/IMAP email, `pandas`/`matplotlib` CSV/Excel/JSON profiling, and Win11 project blueprints/scaffolds.

---

## 2. Technologies Stack (Original -> Evolved)

| Layer | Technologies Used |
| --- | --- |
| **Desktop GUI & Hotkeys** | **PySide6 (Qt 6.12+)**, 3-column Neural HUD, compact Spotlight mode, Windows tray persistence, AutoHotkey v1/v2 (`Ctrl+Alt+U`), Win32 `RegisterHotKey` + localhost IPC wake thread, embedded base64 avatar (`avatar_data.py`), WinRT/RapidOCR (`ocr_image`). |
| **Core Brain & Safety** | **Python 3.14 / 3.15**, `ast`-safe mathematical/boolean expression evaluators, regex + natural-language hybrid intent router, DPAPI `CryptProtectData` encrypted secret store (`secrets.py`), Windows `CONFIRM` / `BLOCKED` gate (`safety.py`). |
| **Memory, Subconscious & RAG** | **SQLite3** (per-session chat history, notes with belief revision, `episodic_memory`, `subconscious_memory`, `subconscious_feed`, `schedules`, `goal_runs`, `audit_log`), **Hybrid RAG** (cached `sentence-transformers/all-MiniLM-L6-v2` + pure-Python TF-IDF cosine + source diversity). |
| **AI & LLM Integrations** | **Anthropic Claude** (`anthropic`), **Google Gemini** (`google-genai` + header-authenticated REST/SSE streaming + `404` model fallback), **OpenAI-compatible** (`openai`), **Local Ollama**, **HuggingFace Transformers / PyTorch** (`torch`, `transformers`, `accelerate`, `sentencepiece`), **Model Context Protocol (MCP)** JSON-RPC over stdio & HTTP. |
| **Speech & Hardware Audio** | **Edge-TTS** (`edge-tts`), **Windows `System.Speech` SSML**, **Whisper ASR** (`faster-whisper` / HF `openai/whisper-tiny.en`), **WinMM (`winmm.dll`)** & **CoreAudio COM (`ctypes`)**. |
| **Windows 11, Edge & Web** | **PowerShell CIM/WMI & Win32 APIs** (`ctypes`), **Microsoft Edge** (Default Profile launch, Chromium SQLite History, CDP WebSocket/HTTP & Playwright DOM fallback), **requests**, **BeautifulSoup4**, **psutil**. |
| **Data & Developer Tooling** | **pandas**, **numpy**, **matplotlib**, **openpyxl**, **pypdf**, **Python `ast` static security/bug auditor**, unified diff patching with undo rollback. |
| **Testing & Benchmarks** | **`unittest`** (48 test suites), **20-Category Intelligence Benchmark** (`tests/eval_intelligence.py` — 440 Dev + Held-Out Val cases), **GSM8K & HumanEval Reproducible Harness** (`tests/eval_datasets.py` — 56 items). |

---

## 3. Original Mistakes, Failures & Weaknesses Found

Across early real-world usage and systematic code audits, the original ULTRON suffered from concrete failures across six areas:

1. **Routing, Chat & NLU Mistakes**:
   - Conversational coding questions (such as multi-line `myAtoi` specs or `"how to print hello world"`) fell past weak intent filters and printed the generic help banner or hijacked Windows/provider switchers (`"use gemini and ..."` changed the active provider without answering the question).
   - Declarative personal queries containing underscores/hyphens (`"what is my deploy_env?"`) missed `[a-z0-9\s]`, leaking private notes to live web search (`BUG-078`).
   - Contradictory chained commands (e.g., `"turn on dark mode and then turn off dark mode"`) executed blindly, while underspecified prompts (`"send email"`, `"set volume"`) or polite prefixes (`"could you please..."`) fell out to web search.
   - Lack of turn context caused follow-ups like `"make it louder"` or `"complete it"` to fail (`BUG-007`, `BUG-011`).
2. **Web Surfing, Browser & SSRF Flaws**:
   - Bing `ck/a` tracking URLs and off-topic dictionary hits appeared verbatim in answers, and ULTRON could not leverage the user's Microsoft Edge `User Data\Default` profile for JS-rendered channels (`Mrwhosetheboss`) or DOM scraping.
   - `fetch_webpage` / `download_file` followed HTTP `302` redirects (`allow_redirects=True`) to loopback metadata IPs (`BUG-043`), `validate_url()` failed to unwrap IPv4-mapped IPv6 (`[::ffff:127.0.0.1]`, `BUG-062`), `launcher` permitted dangerous `ms-*:` / `search-ms:` / `shell:` / `javascript:` schemes (`BUG-032`, `BUG-070`), and `web_search` crashed on stalled backends with `concurrent.futures.TimeoutError: 1 (of 3) futures unfinished` (`BUG-078`).
3. **LLM, Memory & Performance Bottlenecks**:
   - Hardcoded deprecated `gemini-2.5-flash` caused `404 NOT_FOUND`, Gemini API keys were passed in URL query strings (`BUG-039`, `BUG-058`), OpenAI `choices[0].message.content == None` crashed `AttributeError`, and naive `{...}` regex extraction broke ReAct JSON tool loops.
   - Every `TransformersEngine` reloaded MiniLM (`5–8s`, `BUG-001`), missing `local_files_only=True` added `~46s` in offline HuggingFace retries (`BUG-017`), and `transcribe_wav` loaded 150 MB Whisper weights even on 0-byte WAVs (`+123s`, `BUG-068`).
   - `ButlerMemory` accumulated conflicting preferences/notes (`BUG-008`, `BUG-049`), left forgotten topics inside `subconscious_feed` (`BUG-066`), duplicated `>1200`-char chat prompts (`BUG-034`), and blocked non-secret words like `"task-"` via naive `"sk-"` substring filtering (`BUG-066`).
4. **Windows Automation, Skill & Input-Validation Bugs**:
   - Wildcard/cwd/slice leaks on empty inputs: `terminate_process("   ")` (`BUG-026`), `verify_app("   ")` / `find_running_processes("")` (`BUG-031`), `focus_window("   ")` (`BUG-050`), `resolve_target("")` resolving cwd `Path("")` (`BUG-070`), `read_recent_emails(limit=0)` computing `ids[-0:]` to dump the entire inbox (`BUG-067`), and `app_verifier.list_installed_apps(limit=0)` / `win11_settings.list_services` missing bounds (`BUG-075`, `BUG-076`).
   - Security & injection gaps: PowerShell `remove-item ... -recurse` order bypass (`BUG-012`), POSIX `rm -rf /` gap (`BUG-056`), quoted `System32` & `-EncodedCommand` bypass (`BUG-040`), service/Wi-Fi SSID/SMTP CRLF injection (`BUG-027`, `BUG-028`, `BUG-075`), `winget` mid-string `--source` flag injection (`BUG-041`, `BUG-071`), PS1/Python template label injection (`BUG-073`), `TaskRunner._execute_tool` `open_app` safety bypass (`BUG-076`), and `AgentBuilder` writing syntactically invalid Python/JSON or corrupting missing files (`BUG-018`, `BUG-064`).
   - Blank/unclamped collection bounds & crashes: `find_local_files` case-sensitive skip dirs and `limit=0`, negative `list_open_windows` slices, malformed `undo_downloads` records crashing `AttributeError`, `ocr_image` spawning OCR on 0-byte files (`BUG-079`), `rag` blank doc insertion, negative `top_k` slicing, and non-list dense embedding JSON crashes (`BUG-080`).
5. **UI, Audio & Crash Bugs**:
   - `_render_markdown_html` mangled `[Label](https://...)` links and hardcoded `C:\` (`BUG-036`), `SettingsDialog` defaulted Gemini to deprecated `gemini-2.5-flash` (`BUG-054`), `run_wake_loop` tight-looped at 100% CPU on mic errors (`BUG-055`), `audio_devices` crashed on `NaN` COM volume or invalid WAV headers (`BUG-037`), `mcp_client` crashed on `result: None` or non-dict payloads (`BUG-042`, `BUG-072`), and `rag` split functions mid-body (`BUG-009`) and indexed `0` `.c`/`.cpp`/`.java` files (`BUG-002`).
6. **Baseline Intelligence Deficit**:
   - In Iteration 0, ULTRON scored **29 / 40 (72.5%)** (`17/20` Dev, `12/20` Val) with no episodic error memory (`BUG-003`), no offline Python/polyglot traceback debugger (`BUG-004`), and no local math/logic/coding utility suite (`BUG-005`).

---

## 4. Pre-Mission Evolution (`a6c5925` -> `28326d9`)

| Commit | Summary of Changes |
| --- | --- |
| `a6c5925` -> `1430efd` | Initial repository upload containing the 25 original core, skill, UI, CLI, and unit-test (`13` test cases) files plus `ARCHITECTURE.md`. |
| `45df53f` -> `a9f7bdf` | Added Microsoft Edge integration (`edge_browser.py`), Bing `ck/a` URL decoding & relevance filtering, collapsible Web Sources UI, Windows Audio/Edge profile settings, AutoHotkey `Ctrl+Alt+U` scripts (`scripts/`), and `test_ultron.py` expansion. |
| `41f37c3` | Embedded the custom ULTRON neural visor artwork (`ultron/ui/avatar_data.py`) directly into the PySide6 interface. |
| `98986dc` | Added Windows DPAPI secret storage (`secrets.py`), `SubconsciousEngine` (`subconscious.py`), `AutonomousTaskRunner` (`task_runner.py`), `mcp_client.py` (Model Context Protocol), action audit/undo log, scheduled tasks, live streaming HUD preview, Compact Spotlight Mode (`Ctrl+Alt+U` IPC + `Win32HotkeyFilter`), and Edge CDP DOM fallback. |
| `e9cc9b8` -> `2d7f45c` -> `84e3dc9` | Added NLU question-guard (preventing `"how to ..."` from hijacking system tools), `json.JSONDecoder().raw_decode()` brace-safe JSON extraction, `gemini-2.5-flash` -> `gemini-3.5-flash-lite` `404` auto-fallback, natural greetings/time/personal note recall, and fixed `launcher.py` / `task_runner.py` runtime bugs. |
| `28326d9` | **Baseline v2 Checkpoint**: Added condensed multi-line coding/LeetCode search query extraction and HTML boilerplate stripping (`web_agent.py`) so pasted coding problems (`myAtoi`) surf cleanly instead of hitting the fallback help banner. |

---

## 5. Complete 1,000-Iteration Development Changelog (Iterations 0–340)

Every batch follows **Measure Baseline -> Research/Audit -> Implement Clean Fix -> Intelligence Benchmark -> Full Regression (`unittest`) -> Document & Local Commit**:

- **Iteration 0 (Baseline Audit)**: Created 20-category evaluation suite (`tests/eval_intelligence.py`: 20 Dev + 20 Val). Measured **29 / 40 (72.5%)** (`35.4s`, RSS `470.1 MB`) and `30 / 30 OK` unit tests, pinpointing 11 category gaps (`CT-1`, `CT-2`, `MR-2`, `PR-2`, `DB-1`, `NLU-2`, `CR-2`, `CI-2`, `PL-2`, `PS-1`, `ER-2`).
- **Iteration 1 (V1 Embedding & Polyglot RAG)**: Added process-wide `_EMBED_CACHE` in `transformers_engine.py` (**14.7x faster** `RR-2`: `5.2s -> 0.35s`) and polyglot extensions (`.java`, `.c`, `.cpp`, `.h`, `.hpp`, `.cs`, `.go`, `.rs`, `.rb`, `.kt`, `.swift`) in `rag.py`. Score -> **30 / 40 (75.0%)**.
- **Iteration 2 (Episodic Memory & Offline Debugging)**: Added SQLite `episodic_memory` (`record_episode`, `find_similar_episodes`) in `memory.py` + `debug_error` / `_diagnose_traceback()` in `brain.py` for offline Python tracebacks.
- **Iteration 3 (Compound Math & Unit Conversions)**: Expanded `math_eval` with `% of`, `% off` discounts, and added `unit_convert` (`°C`/`°F`, length, mass, data `B..TB`).
- **Iteration 4 (Contradiction & Clarification Gates)**: Flagged contradictory chained actions in `_run_chained_intents()`, added `clarify` prompts for underspecified commands (`send email`, `set volume`, `set brightness`, timeless reminders), and handled polite prefixes.
- **Iteration 5 (Device Context & Planner Network Routing)**: Added `_last_domain` follow-up routing (`make it louder/quieter/brighter/dimmer`) and `network_status` clause planning (`task_runner.py`). Reached **40 / 40 (100.0%)** V1 (`37.5s`) + **32 / 32 OK**.
- **Iteration 6 (V2 Expansion — 60 Cases)**: Expanded benchmark to 60 harder cases; baseline scored **51 / 60 (85.0%)** exposing 9 gaps.
- **Iteration 7 (Subconscious Belief Revision)**: Added conflict resolution in `ButlerMemory.upsert_subconscious_memory()` so updated profile facts and opposed preferences supersede stale rows.
- **Iteration 8 (Boundary-Aware Code RAG Chunking)**: Upgraded `_chunk_text()` in `rag.py` to split along `def`/`async def`/`class`/`function`/access modifiers/Markdown headings without cutting functions mid-body.
- **Iteration 9 (Percentage Delta, Exponents/Roots & Polyglot Debug)**: Added `%` increase/decrease, `sqrt()` + `^` exponents in `_eval_safe_math()`, and JS/Java/C++/PowerShell traceback rules in `brain.py`.
- **Iteration 10 (Task Pronouns, Slow-PC Planner & Dataset Policy)**: Added `_last_task_ref` (`complete it`), `slow pc` planning in `task_runner.py`, and vetted GSM8K/MBPP/HumanEval/CoQA in `DATASETS.md`. Reached **60 / 60 (100.0%)** V2 (`51.2s`).
- **Iteration 11 (V3 Expansion — 80 Cases)**: Expanded benchmark to 80 cases; baseline scored **67 / 80 (83.8%)**, catching a PowerShell `remove-item` argument-order bypass (`DM-3`).
- **Iteration 12 (Security Regex & RAG Corpus Cache)**: Closed `remove-item` flag-order bypass in `safety.py` and added `_corpus_cache` in `rag.py` (saving `~11s`).
- **Iteration 13 (ReAct Self-Correction & Failure Learning)**: Added JSON format retry and episodic tool-failure recording/hints in `AutonomousTaskRunner._run_llm_react_loop()`.
- **Iteration 14 (Stats, Number Theory & Rate Math)**: Added `stat_eval` (`average`/`mean`/`sum`/`median`), `factorial_eval`, `prime_check`, rate × duration math, time units (`hr/min/sec/day/week`), and polite prefixes (`brain.py`).
- **Iteration 15 (Memory Consolidation & Forgetting)**: Added `consolidate_subconscious()` and `forget_subconscious_topic()` in `memory.py` + `brain.py`. Reached **80 / 80 (100.0%)** V3 (`53.3s`).
- **Iteration 16 (V4 Expansion — 100 Cases)**: Expanded benchmark to 100 cases; baseline scored **90 / 100 (90.0%)** (`120.0s`), exposing `~46s` HF Hub network stall.
- **Iteration 17 (Cache-First HF & Pre-Write AST Guard)**: Added `local_files_only=True` cache-first loading (`transformers_engine.py`, **2.1x speedup** `120.0s -> 58.2s`) and `validate_proposed_files()` AST/JSON gate (`agent_builder.py`) while preserving valid sibling writes.
- **Iteration 18 (Duplicate Task Guard & Session Summary)**: Added duplicate pending-task suppression in `add_task()` and `summarize_conversation` intent.
- **Iteration 19 (Comparisons & Inventory Word Math)**: Added `_compare_quantities()` (fractions, decimals, units) and sequential inventory (`starts/has -> sells/buys`) word problems.
- **Iteration 20 (Inline & Local File AST Validation)**: Added `_validate_inline_code()` and `.py` `ast.parse` diagnostics inside `_analyze_local_file()`.
- **Iterations 21–25 (Diverse RAG, Episode Hints, Dedup & V4 Verification)**: Diversified `RAGEngine.query()` across distinct files, injected solved episodes into ReAct scratchpads, added `_dedup_text_bullets()` in `web_agent.py`, and verified **100 / 100 (100.0%)** V4 (`58.2s`) + **32 / 32 OK**.
- **Iteration 26 (V5 Expansion — 120 Cases)**: Expanded benchmark to 120 cases; baseline scored **111 / 120 (92.5%)**.
- **Iterations 27–29 (Algebra, Number Theory & Logic)**: Added `_solve_single_var_equation()` (linear & quadratic), `_eval_safe_boolean()`, `syllogism_check`, `gcd_lcm`, and `comb_eval` (`nCr`) in `brain.py`.
- **Iterations 30–32 (Static Bug Auditor & JSON Pinpointing)**: Added `AgentBuilder.audit_python_code()` (mutable defaults, bare `except:`, unreachable code), `"audit python: ..."` chat command, and `.json` line/col syntax pinpoint in `_analyze_local_file()`.
- **Iterations 33–40 (MCP Resilience, Subconscious Failure Pulse & V5 Verification)**: Wrapped `_rpc_stdio()` / `_rpc_http()` cleanly in `mcp_client.py`, added `recurring_error_episodes()` alerts to `SubconsciousEngine.pulse()`, and verified **120 / 120 (100.0%)** V5 (`84.0s`) + **32 / 32 OK**.
- **Iterations 41–55 (V6 — 140 Cases; Security, Email, Speech & Solvers)**: Baseline **132 / 140 (94.3%)**. Hardened `terminate_process()` empty/single-char/self-PID guards & `_validate_service_text()` (`win11_settings.py`, Iter 43); added SMTP CRLF/regex validation & IMAP timeout (`email_skill.py`) + fixed `_clean_for_speech()` markdown/hex/pipe/arrow cleanup (`voice.py`, Iter 44); exposed `audit_code` in `task_runner.py` & added multi-item purchases, `ratio_split`, `geometry_eval` (`brain.py`, Iter 45–48). Verified **140 / 140 (100.0%)** (`94.1s`) + **33 / 33 OK** (`Iter 49–55`).
- **Iterations 56–70 (V7 — 160 Cases; Protocol SSRF, CSV/JSON & Discrete Math)**: Baseline **147 / 160 (91.9%)**. Hardened blank `app_verifier` targets + dynamic drive (Iter 58); blocked unsafe `ms-*` schemes (allowing only `ms-settings:`) & enforced `validate_url` in `launcher.py` (Iter 59, 67); added Latin-1 fallback, `NaN`-free JSON sanitization & duplicate row counts (`data_processor.py`, Iter 60, 67); fixed >1200-char prompt duplication in `butler.py` (Iter 61); unified `my <key> is <val>` belief revision into subconscious (`memory.py` + `brain.py`, Iter 62); added % change, compound interest, binary/hex/octal/dec bases, `_extrapolate_sequence()` polynomial/geometric induction, and `IndexError`/`ValueError`/`RecursionError`/`MemoryError`/TS/`ENOENT` rules (Iter 63–65). Verified **160 / 160 (100.0%)** (`111.1s`) + **34 / 34 OK** (`Iter 66–70`).
- **Iterations 71–85 (V8 — 180 Cases; UI, Audio, Edge, LLM Header Auth & Stats/Sequences)**: Baseline **165 / 180 (91.7%)**. Fixed `_render_markdown_html` links & dynamic drive telemetry (`ui/app.py`, Iter 73); guarded `NaN` volume & corrupt/0s WAVs (`audio_devices.py`, Iter 74); added Edge CDP port validation & `Default\History` fallback (`edge_browser.py`, Iter 75); moved Gemini key to `x-goog-api-key` header, added URL/null checks (`llm_providers.py`) + quoted path & `-EncodedCommand` guards (`safety.py`, Iter 76); added `eval`/`exec`/`shell=True`/swallowed-`pass` AST audits (`agent_builder.py`), fixed 4-term geometric vs 1-point cubic precedence (`2,6,18,54 -> 162`), and added `stdev`/`variance`/`min`/`max`/`range`/`product`, hypotenuse, modulo/speed, leap-year & network/TLS rules (Iter 77–80). Verified **180 / 180 (100.0%)** (`112.6s`, `10.6s` faster than V8 baseline) + **35 / 35 OK** (`Iter 81–85`).
- **Iterations 86–100 (V9 Milestone — 200 Cases; SSRF Redirects, Winget/DOCX & Logic)**: Baseline **186 / 200 (93.0%)**. Blocked blank/flag-injected `winget` args (`system_updater.py`) & bad env var names (`win11_settings.py`, Iter 88); guarded MCP `result: None` & `TransformersEngine` empty/missing inputs (Iter 89); added hop-by-hop `_safe_http_get()` blocking HTTP 302 SSRF redirects (`web_agent.py`, Iter 90); blocked DOCX XXE (`DOCTYPE`/`ENTITY`) & added `delete_collection()` (`rag.py`, Iter 91); added `ast.Compare` booleans, 2-point slopes, weighted averages, `nPr`, ISO date deltas, `JSONDecodeError`/`UnicodeDecodeError`/`NameError` diagnostics, and fixed `"forget topic <x>"` whitespace bug (`brain.py`, Iter 92–96). Verified **200 / 200 (100.0%)** (`106.8s`) + **36 / 36 OK** (`Iter 96–100`).
- **Iterations 101–120 (V10 — 220 Cases; Reproducible Datasets Harness, Planner & 3D Math)**: Baseline **213 / 220 (96.8%)** with new `tests/eval_datasets.py` (**16 / 16** GSM8K + HumanEval patterns). Extracted shared `eval_safe_math()` in `safety.py`; fixed `dark/light mode` branch & ReAct abort status in `task_runner.py` and exposed `profile_data`/`verify_app`/`math_eval`; guarded `cli.py` exceptions; flagged `/ 0` in `AgentBuilder`; added 3D cylinder/sphere/cube volumes, unit-price comparison, `format/minify json:`, and Git/Rust (`E0382`) rules. Verified **220 / 220 (100.0%)** (`113.8s`) + **16 / 16 Datasets** + **37 / 37 OK**.
- **Iterations 121–140 (V11 — 240 Cases; Note Revision, Downloads & Crypto/Mean)**: Baseline **230 / 240 (95.8%)**. Unified note belief revision in `add_note()` (`memory.py`); guarded `focus_window("")`, anti-clobber timestamps in `organize_downloads()`, and venv/git skip dirs in `find_local_files()` (`win11_settings.py`); fixed `open_in_edge` protocol checks & URL encoding; upgraded `eval_datasets.py` with live HumanEval `exec` tests (`16 / 16`); added Base64/SHA-256 (`encode_hash`), geometric/harmonic means, `% of`, simple interest, set inclusion-exclusion, and SQLite locked/HTTP 429 rules. Verified **240 / 240 (100.0%)** (`124.7s`) + **38 / 38 OK**.
- **Iterations 141–160 (V12 — 260 Cases; Schedules, Wake Backoff, POSIX Safety & Dev Tools)**: Baseline **249 / 260 (95.8%)** + Datasets **20 / 20**. Capped `add_schedule()` offsets (`1s..3650d`) & added `update_goal_run()` upsert (`memory.py`); updated `SettingsDialog` fallback model to `gemini-3.5-flash-lite` (`ui/app.py`); added wake-loop failure backoff (`voice.py`); blocked `rm -rf /` (`safety.py`); hardened `add_reminder`/`add_schedule`/`get_volume`; added Fibonacci, 2x2 determinants, discriminant, bitwise ops, HTTP status lookup, UUID v4, URL codec & `IntegrityError` rules. Verified **260 / 260 (100.0%)** (`174.1s`, RSS `494.5 MB`) + **20 / 20 Datasets** + **39 / 39 OK**.
- **Iterations 161–180 (V13 — 280 Cases; Streaming Priority, Butler Lifecycle & Symbolic Tools)**: Baseline **259 / 280 (92.5%)** + Datasets **24 / 24**. Fixed Gemini vision `x-goog-api-key`, `generate_stream` Gemini priority (`claude > gemini > openai > ollama`), `_validate_http_base`, null choices & empty-SSE fallback (`llm_providers.py`); shared `_validate_cdp_port()` (`edge_browser.py`); added `.close()` cleanup & dynamic drive labels (`memory.py`, `rag.py`, `butler.py`, `ui/app.py`); added 2x2 linear systems, CIDR subnets, Roman numerals, Cron explainer, bounded regex tester, set algebra, slugifier, hex codec & `no such table` rules. Verified **280 / 280 (100.0%)** (`133.2s`, **40.9s faster** than V12) + **24 / 24 Datasets** + **40 / 40 OK (`160.665s`)**.
- **Iterations 181–200 (200-Iteration Milestone / V14 — 300 Cases; IPv6 SSRF, Patches & Net/Crypto)**: Baseline **281 / 300 (93.7%)** + Datasets **28 / 28**. Unwrapped IPv4-mapped IPv6 addresses (`[::ffff:127.0.0.1]`) & enforced leaf basenames (`web_agent.py`); added `validate=True` DPAPI base64 check (`secrets.py`); added `try/finally` shutdown in `cli.py`; prevented missing/empty patch corruption & added `pickle.load(s)` AST warning (`agent_builder.py`); added innermost traceback frame extraction, prime factorization, range sums, dot product, matrix transpose, word stats, TCP/UDP port table, ROT13/Caesar, offline JWT inspector (unverified-signature warning), case converter, and JSON key extraction. Verified **300 / 300 (100.0%)** (`122.2s`) + **28 / 28 Datasets** + **41 / 41 OK**.
- **Iterations 201–220 (V15 — 320 Cases; Secret Filter Precision, Email Slice, Whisper Guard & Tools)**: Baseline **297 / 320 (92.8%)** (`302.4s`) + Datasets **32 / 32**. Replaced naive `"sk-"` check with regex `_looks_like_secret()` (preserving `"task-"` words while catching `ghp_`/`Bearer`/`AKIA`/`sk-`) & used dynamic `snap["drive"]` (`subconscious.py`); wiped forgotten topics from `subconscious_feed` (`memory.py`); fixed `read_recent_emails(limit=0)` `[-0:]` full-inbox slice leak (`email_skill.py`); added 0-byte WAV guard & `local_files_only=True` (`transformers_engine.py`, **cutting V15 suite time by 123.3s**); hardened scalar JSON & UTF-8 CSV (`data_processor.py`); added 2D matmul, margin/markup, popcount, Kelvin units, `PermissionError`/`OverflowError`, Base64url/SHA-512, boolean `implies`/`iff`/`xor`, IPv6 inspector, reverse/palindromes & URL query parser. Verified **320 / 320 (100.0%)** (`179.1s`) + **32 / 32 Datasets** + **42 / 42 OK (`201.708s`)**.
- **Iterations 221–240 (V16 — 340 Cases; URI Schemes, Winget Flags, MCP/Architect & UNIX/SemVer)**: Baseline **316 / 340 (92.9%)** (`218.4s`) + Datasets **36 / 36**. Blocked blank `resolve_target("")` cwd match & dangerous schemes (`search-ms:`, `shell:`, `javascript:`, `vbscript:`, `data:`, `hcp:`, `ftp:`) in `launcher.py`; rejected mid-string winget CLI flags (`system_updater.py`); guarded non-dict MCP payloads & disabled HTTP redirects (`mcp_client.py`); sanitized scaffold template labels via `_safe_label()` (`win11_architect.py`); added triangular numbers, divisors, Hamming distance, linear percentile, `chmod` decode, `EOFError`, MD5/HMAC-SHA256, epoch<->ISO, HTTP headers, text<->binary codec & SemVer compare. Verified **340 / 340 (100.0%)** (`195.2s`, **23.2s faster** than V16 baseline) + **36 / 36 Datasets** + **43 / 43 OK (`236.238s`)**.
- **Iterations 241–260 (V17 — 360 Cases; Bounds/Safety Gates, `CR-15` Note Recall & Web Timeout Fix)**: Baseline **336 / 360 (93.3%)** (`337.4s`) + Datasets **40 / 40**. Rejected blank `set_power_plan`, sanitized `wifi_control` SSID newlines, clamped `list_services` (`1..500`), added `%f` microseconds to screenshots (`win11_settings.py`); rejected blank `resolve_device` & bounded `record_wav_from_device` (`audio_devices.py`); clamped `list_installed_apps` & added `"drive"` key (`app_verifier.py`); enforced `RiskLevel.BLOCKED` / `open_app` / `is_within_dir` & secret `ok=False` in `task_runner.py`; fixed `CR-15` personal underscore/hyphen note recall (`brain.py`) and caught `concurrent.futures.TimeoutError` with non-blocking `pool.shutdown(wait=False, cancel_futures=True)` in `web_agent.web_search()`; added arithmetic/geometric series, cone/pyramid volumes, MAD stats, MIME table, ASCII `ord`/`chr`, mod congruence, acronyms, regex escape, `AssertionError` rules & `finally: brain.butler.close()` inside `run_benchmark()`. Verified **360 / 360 (100.0%)** (`179.2s`, **158.2s faster** than V17 baseline) + **40 / 40 Datasets** + **44 / 44 OK (`211.271s`)**.
- **Iterations 261–280 (V18 — 380 Cases; Win11/RAG/UI Bounds, Bayes/Radix/Schema/WinError & RSS Drop)**: Baseline **354 / 380 (93.2%)** (`188.6s`, `43/44` Datasets). Clamped `list_open_windows`/`find_local_files` limits (`1..500`), made `skip_dirs` case-insensitive (`.Venv`/`__PyCache__`), guarded malformed `undo_downloads` entries & short-circuited 0-byte `ocr_image()` (`win11_settings.py`); rejected blank `add_text_document()` inputs, clamped `query(top_k >= 1)`, and type-guarded dense JSON embeddings (`rag.py`); added IPC socket client `settimeout(1.0)` + `finally` socket close & active `_wake_worker` guard (`ui/app.py`); extended `distance between` to 3D points, added frequency-word & 2-dp cent formatting to `compound_interest` (fixing `12682.42` precision), arbitrary `base 2..36` conversions, Bayes posterior & screening PPV, JSON schema inference, Windows HRESULT/WinError lookup (`0x80070005`, `WinError 32`), HTML entity codec, and inline CSV-to-JSON (`brain.py`); added `finally: brain.butler.close()` to `run_dataset_suite()`. Verified **380 / 380 (100.0%)** (`192.6s`, **-121.9 MB RSS** `593.7 -> 471.8 MB`) + **44 / 44 Datasets** + **45 / 45 OK (`230.206s`)**.
- **Iterations 281–300 (300-Iteration Milestone / V19 — 400 Cases; Memory/LLM/Voice/Web Hardening & Cross/HMAC/DNS/HTTP)**: Baseline **374 / 400 (93.5%)** (`257.4s`, `46/48` Datasets). Guarded `complete_task('')`/`'#'` `LIKE '%%'` match, blank task/note/project inputs, negative SQLite `limit` dumps, invalid `run_at_iso` schedules, and SQLite LIKE `_`/`%` wildcards via `_escape_like()` (`memory.py`); validated Ollama HTTP URL & parsed embeddings once in `embed_texts()`, rejected 0-byte images & supported WebP/GIF MIME in `generate_with_image()` (`llm_providers.py`); clamped `VoiceEngine.listen_once` timeout (`1..60s`) (`voice.py`); routed `resolve_youtube_url()` through `_safe_http_get()` SSRF checks & guarded concurrent search futures (`web_agent.py`); fixed `debug_error` standalone `StopIteration` trigger and added `IntegrityError (FOREIGN KEY Constraint)`/`(UNIQUE Constraint)` rules, 3D vector cross product, 2D/3D midpoint, constant-time HMAC webhook verification, nested JSON path flattener, DNS record table, and HTTP method semantics (`brain.py`). Verified **400 / 400 (100.0%)** (`191.1s`, **66.4s faster** than V19 baseline) + **48 / 48 Datasets** + **46 / 46 OK (`226.151s`)**.
- **Iterations 301–320 (V20 — 420 Cases; Config/AST/Planner/Undo Hardening & Vertex/IQR/ExitCode/SQL)**: Baseline **393 / 420 (93.6%)** (`203.0s`, `50/52` Datasets). Guarded `config.load_config` against non-dict JSON root (`[1,2,3]`), restricted keys to `dataclasses.fields()`, skipped `None` over non-null defaults, and clamped `rag_top_k`/`timeout_sec`/`ipc_port`; excluded `bool` AST constants & huge base powers in `eval_safe_math()` (`safety.py`); fixed `"turn off dark mode"` contradiction miss & preserved primary `pending_action` in `_run_deterministic_plan()` (`task_runner.py`); guarded string negation & corrupted non-numeric undo payloads, and added torus volume, sphere surface area, trapezoid/ellipse area, quadratic vertex `(h,k)`, Tukey IQR stats, Linux/container exit codes (`137`/`143`/`139`/`127`), `CrashLoopBackOff`/`NoneType` `AttributeError` rules, and quote-preserving SQL formatter (`brain.py`). Verified **420 / 420 (100.0%)** (`200.4s`) + **52 / 52 Datasets** + **47 / 47 OK (`258.398s`)**.
- **Iterations 321–340 (V21 — 440 Cases; UI Autolinks/CRLF/Health/Avatar, Blank Guards & Prob/Color/Git)**: Baseline **411 / 440 (93.4%)** (`200.6s`, `54/56` Datasets). Guarded `add_task` and `remember_note` against blank-input `KeyError: 'id'` (`brain.py`); excluded `&gt;`/`&lt;`/`&quot;` from bare autolinks, added `\r?\n` CRLF support inside fenced code blocks, replaced hardcoded `Drive C:` alert with `snap.get("drive", "C:")`, and enabled `validate=True` base64 avatar decode (`ui/app.py`); added binomial PMF, Poisson PMF, z-score, CSS RGB<->Hex converter (`#RGB`/`#RRGGBB`), SameSite/HttpOnly/Secure/CORS preflight explainers, and Git merge conflict / interrupted rebase / detached HEAD offline diagnostics (`brain.py`). Verified **440 / 440 (100.0%)** (`211.1s`) + **56 / 56 Datasets** + **48 / 48 OK (`task-2700`)**.
- **Iterations 341–360 (V22 — 460 Cases; Settings/Link/Parser/Bounds Guards & INI/HTTP-Cache/Uniform/Exp/Quadratic)**: Baseline **429 / 460 (93.3%)** (`287.6s`, `58/60` Datasets). Added `SettingsDialog.validate_mcp_json()`, `None` audio combo & `_on_link_clicked()` guards (`ui/app.py`); filtered loopback/link-local SSRF URLs & empty titles in search parsers (`web_agent.py`); clamped `run_goal(max_steps)` (`task_runner.py`); clamped `set_volume`/`set_brightness`, guarded blank schedule/MCP/window/file inputs, added `ENOSPC`/`EADDRINUSE`/`WinError 10048` diagnostics, INI->JSON parser, HTTP `Cache-Control`/`ETag` guide, Uniform/Exponential moments, and Quadratic+Vieta solver (`brain.py`). Verified **460 / 460 (100.0%)** (`277.3s`) + **60 / 60 Datasets** + **48 / 48 OK (`73.3s`)**.

---

## 6. Benchmark & Regression Progression

| Milestone | Intelligence Benchmark | Dev / Val Split | Dataset Suite (`GSM8K + HumanEval`) | Unit Suite (`unittest`) | Benchmark Latency |
| --- | --- | --- | --- | --- | --- |
| **Iteration 0 (Baseline)** | **29 / 40 (72.5%)** | 17/20 Dev, 12/20 Val | — | 30 / 30 OK (`20.7s`) | 35.4s |
| **Iterations 1–5 (V1)** | **40 / 40 (100.0%)** | 20/20 Dev, 20/20 Val | — | 32 / 32 OK (`74.6s`) | 37.5s |
| **Iterations 6–10 (V2)** | **60 / 60 (100.0%)** | 29/29 Dev, 31/31 Val | Policy logged | 32 / 32 OK (`67.0s`) | 51.2s |
| **Iterations 11–15 (V3)** | **80 / 80 (100.0%)** | 38/38 Dev, 42/42 Val | — | 32 / 32 OK (`71.8s`) | 53.3s |
| **Iterations 16–25 (V4)** | **100 / 100 (100.0%)** | 50/50 Dev, 50/50 Val | — | 32 / 32 OK (`77.1s`) | 58.2s |
| **Iterations 26–40 (V5)** | **120 / 120 (100.0%)** | 58/58 Dev, 62/62 Val | — | 32 / 32 OK (`107.6s`) | 84.0s |
| **Iterations 41–55 (V6)** | **140 / 140 (100.0%)** | 68/68 Dev, 72/72 Val | — | 33 / 33 OK (`126.5s`) | 94.1s |
| **Iterations 56–70 (V7)** | **160 / 160 (100.0%)** | 77/77 Dev, 83/83 Val | — | 34 / 34 OK (`138.1s`) | 111.1s |
| **Iterations 71–85 (V8)** | **180 / 180 (100.0%)** | 88/88 Dev, 92/92 Val | — | 35 / 35 OK (`125.2s`) | 112.6s |
| **Iterations 86–100 (V9 Milestone)** | **200 / 200 (100.0%)** | 98/98 Dev, 102/102 Val | — | 36 / 36 OK (`129.0s`) | 106.8s |
| **Iterations 101–120 (V10)** | **220 / 220 (100.0%)** | 107/107 Dev, 113/113 Val | **16 / 16** | 37 / 37 OK (`140.0s`) | 113.8s |
| **Iterations 121–140 (V11)** | **240 / 240 (100.0%)** | 116/116 Dev, 124/124 Val | **16 / 16** (+live `exec`) | 38 / 38 OK (`159.6s`) | 124.7s |
| **Iterations 141–160 (V12)** | **260 / 260 (100.0%)** | 125/125 Dev, 135/135 Val | **20 / 20** | 39 / 39 OK (`189.7s`) | 174.1s |
| **Iterations 161–180 (V13)** | **280 / 280 (100.0%)** | 135/135 Dev, 145/145 Val | **24 / 24** | 40 / 40 OK (`160.7s`) | 133.2s |
| **Iterations 181–200 (V14 Milestone)** | **300 / 300 (100.0%)** | 145/145 Dev, 155/155 Val | **28 / 28** | 41 / 41 OK | 122.2s |
| **Iterations 201–220 (V15)** | **320 / 320 (100.0%)** | 155/155 Dev, 165/165 Val | **32 / 32** | 42 / 42 OK (`201.7s`) | 179.1s |
| **Iterations 221–240 (V16)** | **340 / 340 (100.0%)** | 165/165 Dev, 175/175 Val | **36 / 36** | 43 / 43 OK (`236.2s`) | 195.2s |
| **Iterations 241–260 (V17)** | **360 / 360 (100.0%)** | 175/175 Dev, 185/185 Val | **40 / 40** | **44 / 44 OK (`211.3s`)** | **179.2s** |
| **Iterations 261–280 (V18)** | **380 / 380 (100.0%)** | 185/185 Dev, 195/195 Val | **44 / 44** | **45 / 45 OK (`230.2s`)** | **192.6s** |
| **Iterations 281–300 (V19 Milestone)** | **400 / 400 (100.0%)** | 195/195 Dev, 205/205 Val | **48 / 48** | **46 / 46 OK (`226.2s`)** | **191.1s** |
| **Iterations 301–320 (V20)** | **420 / 420 (100.0%)** | 205/205 Dev, 215/215 Val | **52 / 52** | **47 / 47 OK (`258.4s`)** | **200.4s** |
| **Iterations 321–340 (V21)** | **440 / 440 (100.0%)** | 215/215 Dev, 225/225 Val | **56 / 56** | **48 / 48 OK** | **211.1s** |
| **Iterations 341–360 (V22)** | **460 / 460 (100.0%)** | 225/225 Dev, 235/235 Val | **60 / 60** | **48 / 48 OK (`73.3s`)** | **277.3s** |

*(Detailed logs are maintained in [`ARCHITECTURE.md`](ARCHITECTURE.md), [`ITERATION_LOG.md`](ITERATION_LOG.md), [`BUG_TRACKER.md`](BUG_TRACKER.md), [`IMPROVEMENTS.md`](IMPROVEMENTS.md), [`INTELLIGENCE_BENCHMARK.md`](INTELLIGENCE_BENCHMARK.md), [`DATASETS.md`](DATASETS.md), and [`TEST_RESULTS.md`](TEST_RESULTS.md).)*

---

## 7. Quick Start & Verification

```powershell
# Launch PySide6 Desktop HUD
.\.venv\Scripts\python.exe main.py

# Terminal CLI or Voice / Wake modes
.\.venv\Scripts\python.exe main.py --cli
.\.venv\Scripts\python.exe main.py --voice
.\.venv\Scripts\python.exe main.py --wake

# Full regression & intelligence verification
.\.venv\Scripts\python.exe -m compileall -q ultron tests
.\.venv\Scripts\python.exe -m unittest discover -s tests -p "*.py" -v
```
