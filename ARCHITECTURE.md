# ULTRON — Autonomous Windows 11 AI Butler Architecture

## 1. High-Level Architecture

```mermaid
flowchart TD
    UI["PySide6 Neural HUD / Spotlight Mode / Tray / CLI"] --> Voice["Voice Engine (WinMM Mic/Speaker, Edge-TTS/System.Speech SSML, Whisper ASR)"]
    UI --> Brain["UltronBrain (Hybrid NLU, Contradiction Guard, Safe Math/Time, Multi-LLM Router)"]
    Voice <--> Brain

    Brain --> Butler["AI Butler (SQLite Memory, Episodic Recovery, Schedules, Audit/Undo, Projects)"]
    Brain --> Sub["Subconscious Engine (Habit & Preference Learning, Cognitive Feed, Awareness Pulse)"]
    Brain --> Auto["AutonomousTaskRunner (Plan -> Act -> Observe -> Verify ReAct & Deterministic Loop)"]
    Butler --> RAG["Hybrid RAG Engine (SQLite + Cached MiniLM Embeddings + TF-IDF Cosine)"]
    Butler --> Agent["Agentic Project Builder (Unified Diffs, Patch Edits, Undo, Test Verification)"]
    Brain --> LLMs["Multi-LLM Router (Claude, Gemini w/ 404 Fallback, OpenAI-Compat, Ollama, Transformers)"]

    Brain --> Safety["Safety & Confirmation Gate (SAFE / CONFIRM / BLOCKED)"]
    Safety --> Skills["Modular Windows 11, Edge, & Web Skills"]

    Skills --> S1["Secure Web Agent (HTTPS-only, SSRF Guard, Condensed Coding Search, Bing/DDG, SHA-256 Download)"]
    Skills --> S2["Edge Browser Controller (Default Profile Launch, History, CDP/Playwright Automation)"]
    Skills --> S3["Audio Devices (WinMM waveIn/waveOut, CoreAudio Volume/Mute)"]
    Skills --> S4["Win11 Settings & Control (Theme, Brightness, Power Plans, Lock/Sleep, Wi-Fi/DNS, Services, Processes, Env, Clipboard, Screenshot/OCR)"]
    Skills --> S5["Launcher, App Verifier & Updater (Registry, Start Menu, Authenticode, SHA-256, winget, pip)"]
    Skills --> S6["Data Processor, Email & MCP Client (pandas/matplotlib, IMAP/SMTP, JSON-RPC MCP)"]
```

## 2. Core Subsystems

1. **Interfaces (`ultron/ui/app.py`, `ultron/ui/chat_canvas.py`, `ultron/ui/theme.py`, `ultron/ui/widgets.py`, `ultron/ui/assets/web/ultron_anim.js`, `ultron/cli.py`)**: PySide6 6.12.1 dark-glass 3-column Neural Command Center HUD with 8-state audio-reactive `NeuralCoreWidget` (orbiting Thinking/Responding particles + window-inactivity pause), inline gradient `VoiceWaveformBar`, smooth-fading `ToastBanner`, `install_tab_fade_animation()`, dedicated **Personas** audition tab, hardware-accelerated WebGL QtWebEngine `ChatCanvasWidget` (offline bundled **Three.js** 3D neural particle/wireframe canvas, **GSAP** state timelines, **Motion** physics springs, **Rive** WASM state-machine adapter, Hero Core SVG, ambient aura & grid, animated mini-core chat avatars, `.session-fade` transitions, `■ Stop`, `↻` Regenerate, user `✎ Edit`, syntax-highlighted code Copy, Speak, inline step status), sidebar session search & context actions, Markdown chat export, Spotlight compact mode, responsive narrow breakpoints, tray persistence (`Ctrl+Alt+U`), confirmation cards, collapsible web sources, file drop, and 3-tab inspector (`Subconscious`, `Goals & Timers`, `Win11 Deck`).
2. **Cognitive & Memory Architecture (`ultron/core/brain.py`, `memory.py`, `subconscious.py`, `rag.py`)**:
   - **Short-Term Memory**: Per-session SQLite chat history + in-memory `Brain.history` and turn context tracking.
   - **Long-Term Memory**: Persistent tasks, notes, projects, DPAPI-encrypted credentials (`secrets.py`), sensitive-fact filtering (`is_sensitive_fact`), and subconscious user preferences/facts (including opt-in `include_preferences=True` for non-emotional AI Butler queries).
   - **Semantic Memory (`rag.py`)**: SQLite-backed chunks for multi-language codebases (`.py`, `.js`, `.ts`, `.java`, `.c`, `.cpp`, `.ps1`, `.md`, `.pdf`, `.docx` with 200 MB zip-bomb guard) tokenized across English & Indic scripts, ranked via cached MiniLM embeddings / Ollama / TF-IDF cosine, and wrapped via `<untrusted>` tags against indirect prompt injection.
   - **Voice & Streaming (`voice.py`)**: Real-time sentence voice streaming (`start_stream_speech`, `feed_stream`, `cut_speakable_prefix`) with spoken normalization, per-sentence emotional prosody/SSML/Edge-TTS modulation, lookahead prefetch, and barge-in cancellation.
   - **Episodic Memory**: Action audit/undo log, goal execution history, and error-to-solution episodes (`record_episode` / `find_similar_episodes`).
3. **Autonomous Execution (`ultron/core/task_runner.py`, `agent_builder.py`)**: ReAct JSON loop and multi-clause deterministic goal planner supporting system diagnostics, web research, file search, Windows controls, RAG queries, MCP tools, and report artifact generation.
4. **Safety & Evaluation (`ultron/core/safety.py`, `tests/test_ultron.py`, `tests/eval_intelligence.py`)**: Enforces `BLOCKED` / `CONFIRM` / `SAFE` boundaries and tracks progress across 30+ regression tests and a 20-category, 40-case (Dev + Held-Out Validation) intelligence evaluation suite.

## Universal AI Assistant Layer (Iteration 400+)
- `ultron/core/universal_assistant.py`: Adaptive response style classification (`comparison`, `concise`, `tutorial`, `code`, `troubleshooting`, `planning`, `creative`, `reasoning`, `balanced`), sliding-window conversation compaction for long multi-turn history, context-aware ambiguity clarification, follow-up simplification/reference helpers, inline code bug/optimization analyzer, and general-purpose offline fallbacks integrated into `AIButler.chat_with_context()` and `UltronBrain.process()`.
- `ultron/core/cognition.py`: Unified cognitive intent classification (`emotional_support`, `humor_sarcasm`, `casual_conversation`, `opinion_critique`, `troubleshooting_problem`, `logical_reasoning`, `coding_engineering`, `creative`, `knowledge_qa`, `system_command`), 5 selectable behaviour modes (`ultron_classic`, `friendly_companion`, `executive_concise`, `witty_strategist`, `calm_mentor`), spoken delivery rules, `<untrusted>` indirect prompt-injection wrapping, `is_sensitive_fact()` privacy filter, emotional profile & sarcasm/humor recognition, coreference-gated conversation subject tracking, temporary vs. persistent memory separation, adaptive system prompt generation, and full multi-turn parity across `AIButler.prepare_chat_payload()` and `LLMRouter.generate_stream()` (with pre-first-byte retry backoff). Also enforced Email-to-Web privacy isolation in `AutonomousTaskRunner` (`89 / 89 OK`).
