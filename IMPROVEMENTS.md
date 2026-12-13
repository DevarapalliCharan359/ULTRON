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
