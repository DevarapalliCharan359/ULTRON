# ULTRON Improvements Log

Tracking verified architectural, intelligence, performance, and UX improvements across mission iterations.

- **Pre-Mission Checkpoint (`28326d9`)**:
  - NLU question-guard (`how to install...`, `how to convert...` no longer hijack Windows tools).
  - Greedy brace-safe JSON extraction (`json.JSONDecoder().raw_decode`).
  - Gemini `404 NOT_FOUND` auto-fallback & migration to `gemini-3.5-flash-lite`.
  - Condensed search queries + HTML boilerplate stripping for multi-line LeetCode/coding specs in `web_agent.py`.
- **Iteration 1**: Process-wide MiniLM embedding cache (`_EMBED_CACHE` in `transformers_engine.py`, `RR-2` sped up ~14x) + polyglot RAG indexing for C/C++/Java/C#/Go/Rust/Ruby/Kotlin/Swift (`rag.py`).
- **Iteration 2**: Persistent `episodic_memory` SQLite table (`record_episode`, `find_similar_episodes` in `memory.py`) + offline Python/exception traceback diagnosis (`_diagnose_traceback` in `brain.py`).
- **Iteration 3**: Compound `% of`, `% off` discounts, and local deterministic unit conversion (`_convert_units` across temperature, length, mass, and data storage in `brain.py`).
- **Iteration 4**: Contradiction detection in chained actions (`_run_chained_intents`), underspecified command clarification (`clarify` handler for email/volume/brightness/reminders), and expanded polite prefix matching (`brain.py`).
- **Iteration 5**: Turn-level device context retention (`_last_domain` + `make it louder/quieter/brighter/dimmer`) and `network_status` planning support in `AutonomousTaskRunner._run_deterministic_plan()` (`task_runner.py`).
- **Iteration 6**: Expanded `eval_intelligence.py` from 40 to 60 cases (+20 harder adversarial cases across belief revision, code chunking, math, polyglot debugging, and pronoun retention).
- **Iteration 7**: Subconscious belief revision & preference conflict reconciliation inside `ButlerMemory.upsert_subconscious_memory()` (`memory.py`).
- **Iteration 8**: Code- and Markdown-boundary-aware RAG chunk splitting (`def`/`class`/`function`/headings) in `_chunk_text()` (`rag.py`).
- **Iteration 9**: Percentage increase/decrease math, safe `sqrt()` + `^` exponents (`_eval_safe_math`), and polyglot JS/Java/C++/PowerShell error diagnosis (`_diagnose_traceback`) in `brain.py`.
- **Iteration 10**: Task pronoun context (`self._last_task_ref` → `complete it`), `slow pc` diagnosis planning in `task_runner.py`, and vetted public dataset documentation in `DATASETS.md`.
- **Iteration 11**: Expanded `eval_intelligence.py` from 60 to 80 cases (+20 V3 stress challenges across ReAct recovery, stats, memory cleanup, and safety).
- **Iteration 12**: Hardened PowerShell `remove-item` argument-order safety rules (`safety.py`) + added in-memory `_corpus_cache` to `RAGEngine.query()` (`rag.py`).
- **Iteration 13**: ReAct JSON self-correction retry + episodic tool-failure learning in `_run_llm_react_loop()` (`task_runner.py`).
- **Iteration 14**: Average/sum/median/factorial/primality/rate-word math, time unit conversions (`_convert_units`), and polite time/app prefixes (`brain.py`).
- **Iteration 15**: Normalized subconscious deduplication (`consolidate_subconscious`) and topic forgetting (`forget_subconscious_topic`) in `memory.py` + `brain.py`.
- **Iteration 16–17**: Expanded `eval_intelligence.py` to **100 cases**; added `local_files_only=True` cache-first HF load (`transformers_engine.py`, **2.1x benchmark speedup**); added `validate_proposed_files()` AST/JSON pre-write guard + patch warnings (`agent_builder.py`).
- **Iteration 18**: Duplicate pending-task check in `ButlerMemory.add_task()` + `summarize_conversation` intent (`memory.py`, `brain.py`).
- **Iteration 19–20**: Quantity/unit comparison solver (`_compare_quantities`), sequential inventory word-math parser, inline AST validator (`_validate_inline_code`), and `.py` file syntax diagnostics (`brain.py`).
- **Iteration 21–24**: Cross-file source-diverse RAG ranking (`rag.py`), episodic hint injection in ReAct scratchpads (`task_runner.py`), and `_dedup_text_bullets()` near-duplicate web claim suppression (`web_agent.py`).
- **Iteration 25**: Regression fix in `validate_proposed_files()` preserving sibling writes when skipping path-traversal entries; verified **100 / 100** V4 benchmark and **32 / 32 OK** regression suite.
- **Iterations 26–29**: Expanded `eval_intelligence.py` to **120 cases**; added `_solve_single_var_equation()` (linear & quadratic), GCD/LCM/combinations, transitive syllogism checking, and AST boolean logic evaluation (`brain.py`).
- **Iterations 30–32**: Added `AgentBuilder.audit_python_code()` static AST bug detector (`mutable` defaults, bare `except:`, unreachable statements), `"audit python: ..."` command, and exact `.json` line/column error diagnostics (`agent_builder.py`, `brain.py`).
- **Iterations 33–40**: Hardened MCP stdio/HTTP error handling (`mcp_client.py`), surfaced recurring unresolved error episodes in `SubconsciousEngine.pulse()` (`memory.py`, `subconscious.py`), and verified **120 / 120** V5 benchmark + **32 / 32 OK** regression tests.
- **Iterations 41–44**: Hardened `terminate_process()` against blank, single-char, and self-PID targets plus PowerShell service-name whitelist validation (`win11_settings.py`); added CRLF header-injection rejection, strict email regex, and IMAP timeout (`email_skill.py`); upgraded `_clean_for_speech()` for markdown links, checksums, arrows, and pipes (`voice.py`).
- **Iterations 45–55**: Exposed `audit_code` inside `AutonomousTaskRunner` (`task_runner.py`); added general multi-item purchase arithmetic, `ratio_split`, and `geometry_eval` (rectangle/circle/square/triangle) handlers (`brain.py`); expanded `eval_intelligence.py` to **140 cases** and verified **140 / 140** + **33 / 33 OK**.
- **Iterations 56–62**: Hardened `app_verifier` empty-target guards & dynamic system drive; restricted `launcher` Windows URI schemes strictly to `ms-settings:` and enforced `validate_url` SSRF protection for all HTTP/HTTPS opens (`launcher.py`); added Latin-1 fallback & strict `NaN`-free JSON sanitization in `data_processor.py`; eliminated >1200-char duplicate prompt turns in `butler.py`; unified key-value belief revision across notes & subconscious memory (`memory.py`, `brain.py`).
- **Iterations 63–70**: Added percentage change, compound interest, binary/hex/octal/decimal converter, polynomial/geometric sequence extrapolation (`_extrapolate_sequence`), and `IndexError`/`ValueError`/`RecursionError`/`MemoryError`/TypeScript (`TS2322`/`TS2339`)/`ENOENT` diagnostics (`brain.py`); expanded `eval_intelligence.py` to **160 cases** and verified **160 / 160** + **34 / 34 OK**.
