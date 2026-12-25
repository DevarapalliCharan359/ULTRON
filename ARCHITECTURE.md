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

1. **Interfaces (`ultron/ui/app.py`, `ultron/ui/chat_canvas.py`, `ultron/ui/theme.py`, `ultron/ui/widgets.py`, `ultron/ui/assets/web/ultron_anim.js`, `ultron/cli.py`)**: PySide6 desktop shell with a compact conversation sidebar, spacious chat workspace, optional closed-by-default context panel, searchable and pinnable history, responsive composer, and categorized preferences. A centralized dark/light palette with violet/blue/green accents feeds the Qt shell and chat canvas. The bundled GSAP state layer handles eight assistant states, message entry, startup, reduced motion, window activity, and audio levels; `VoiceWaveformBar` visualizes input PCM levels; chat messages retain Copy, Speak, Edit, Regenerate, Stop, attachments, source links, and task controls. Existing Spotlight mode, tray wake shortcut (`Ctrl+Alt+U`), confirmations, Markdown export, and project selection remain integrated.
2. **Cognitive & Memory Architecture (`ultron/core/brain.py`, `memory.py`, `subconscious.py`, `rag.py`)**:
   - **Short-Term Memory**: Per-session SQLite chat history + in-memory `Brain.history` and turn context tracking.
   - **Long-Term Memory**: Persistent tasks, notes, projects, DPAPI-encrypted credentials (`secrets.py`), sensitive-fact filtering (`is_sensitive_fact`), and subconscious user preferences/facts (including opt-in `include_preferences=True` for non-emotional AI Butler queries).
   - **Semantic Memory (`rag.py`)**: SQLite-backed chunks for multi-language codebases (`.py`, `.js`, `.ts`, `.java`, `.c`, `.cpp`, `.ps1`, `.md`, `.pdf`, `.docx` with 200 MB zip-bomb guard) tokenized across English & Indic scripts, ranked via cached MiniLM embeddings / Ollama / TF-IDF cosine, and wrapped via `<untrusted>` tags against indirect prompt injection.
   - **Voice & Playback (`voice.py`)**: Spoken-text normalization and SSML prosody feed the configured Edge neural voice or Windows System.Speech fallback. Final assistant text is synthesized as one ordered utterance to avoid chunk-boundary restarts; generation tokens, a serialized playback lock, process termination, and a named Windows MCI alias coordinate cancellation and prevent overlapping output. Streaming response text remains visible in the chat while speech waits for the completed response.
   - **Episodic Memory**: Action audit/undo log, goal execution history, and error-to-solution episodes (`record_episode` / `find_similar_episodes`).
3. **Autonomous Execution (`ultron/core/task_runner.py`, `agent_builder.py`)**: ReAct JSON loop and multi-clause deterministic goal planner supporting system diagnostics, web research, file search, Windows controls, RAG queries, MCP tools, and report artifact generation.
4. **Safety & Evaluation (`ultron/core/safety.py`, `tests/test_ultron.py`, `tests/eval_intelligence.py`)**: Enforces `BLOCKED` / `CONFIRM` / `SAFE` boundaries and tracks progress across 30+ regression tests and a 20-category, 40-case (Dev + Held-Out Validation) intelligence evaluation suite.

## Universal AI Assistant Layer (Iteration 400+)
- `ultron/core/universal_assistant.py`: Adaptive response style classification (`comparison`, `concise`, `tutorial`, `code`, `troubleshooting`, `planning`, `creative`, `reasoning`, `balanced`), sliding-window conversation compaction for long multi-turn history, context-aware ambiguity clarification, follow-up simplification/reference helpers, inline code bug/optimization analyzer, and general-purpose offline fallbacks integrated into `AIButler.chat_with_context()` and `UltronBrain.process()`.
- `ultron/core/cognition.py`: Unified cognitive intent classification (`emotional_support`, `humor_sarcasm`, `casual_conversation`, `opinion_critique`, `troubleshooting_problem`, `logical_reasoning`, `coding_engineering`, `creative`, `knowledge_qa`, `system_command`), 16+ nuanced emotion recognition signals, 6 adaptive EI response modes (`listening`, `support`, `problem_solving`, `encouragement`, `calm`, `companionship`), 5 selectable behaviour modes (`ultron_classic`, `friendly_companion`, `executive_concise`, `witty_strategist`, `calm_mentor`), spoken delivery rules, `<untrusted>` indirect prompt-injection wrapping, `is_sensitive_fact()` privacy filter, emotional profile & sarcasm/humor recognition, coreference-gated conversation subject tracking, temporary vs. persistent memory separation, adaptive system prompt generation, and full multi-turn parity across `AIButler.prepare_chat_payload()` and `LLMRouter.generate_stream()` (with structured `google-genai` SDK `system_instruction` + `contents` support).
- **Critical Conversational Safety Layer (`ultron/core/safety.py`, `ultron/core/brain.py`, `ultron/skills/web_agent.py`)**: `assess_conversational_safety()` runs at highest priority before autonomous goal execution, offline tool routing, and web search. Multi-turn escalation from emotional distress into self-harm, violence toward others, revenge, or loss of control (`"I want to hurt someone"`, `"I want to hurt myself"`, `"I cannot control my anger"`) activates crisis-first intervention (calm nonjudgmental tone, immediate intent/means check, physical distance from others/weapons, crisis helpline/trusted-person guidance) and blocks Wikipedia/Bing fallback.
- **Reworked Voice Pipeline (`ultron/core/voice.py`, `ultron/skills/audio_devices.py`)**: Noise-adaptive VAD calibration (`ambient_floor * 2.2`), pre-speech capture buffer, feedback-loop guard (`is_speaking` skip + echo settle), Whisper (`openai/whisper-tiny.en`) / `faster_whisper` prioritization in `stt_backend="auto"`, duplicate/hallucination cleanup (`clean_asr_transcript()`), interruptible MCI playback (35ms playback polling), and complete non-truncated speech (`_clean_for_speech`). The Voice preferences include a provider/voice preview that cancels an older audition before starting a new one. See [VOICE_PROVIDER_EVALUATION.md](VOICE_PROVIDER_EVALUATION.md) for provider trade-offs.
- **Voice Continuity Update**: Completed responses are now buffered into a single synthesis request rather than dispatched sentence-by-sentence. A cancel generation invalidates stale work, stops the specific MCI playback alias, terminates the current speech process, and clears queued requests. This favors reliable uninterrupted playback over low-latency partial speech; live device/provider quality still needs listening validation on the target Windows installation.
- **Product UI and Motion Update**: The default workspace uses a restrained productivity layout and keeps the optional context panel closed. Chat themes, settings labels, history pinning, and motion states are tied to persistent configuration and actual assistant state events. `ultron_anim.js` uses GSAP transitions rather than the former 3D lobby assets.
- **Dataset Pipeline (`data/`)**: Structured `data/{conversational,emotional_intelligence,reasoning,instruction_following,speech,evaluation}` layout with `data/prepare_datasets.py` validation and strict separation of evaluation, RAG retrieval, and optional fine-tuning.
- **Low-Latency Pipeline & Stage Telemetry (`ultron/core/telemetry.py`, `brain.py`, `llm_providers.py`, `voice.py`, `ui/app.py`)**: Centralized `DEFAULT_MODEL_TIERS` (`ultron/config.py`) with `AIConfig.model_profiles` overrides and four-tier routing (`fast` / `normal` / `coding` / `deep` via `classify_response_tier()` and `LLMRouter.select_model_for_tier()`), transparent `fallback_from` disclosure, persistent HTTP keep-alive connection pooling (`LLMRouter._http_session`), concurrent RAG+subconscious retrieval in `AIButler.prepare_chat_payload()`, incremental phrase/sentence TTS queue (`VoiceEngine.feed_stream(..., incremental=True)`) with `tts_first_audio_ms` tracking, immediate `barge_in()` + SSE `cancel_event` cancellation, and `PerformanceTracker.report()` automatic bottleneck diagnosis.
- **Quality Control, Grounding & Comparison Context (`ultron/core/quality.py`, `ultron/core/cognition.py`, `tests/eval_nextgen_intelligence.py`)**: Lightweight post-generation verifier stripping leaked `<think>` / `<reasoning>` blocks, deduplicating repeated consecutive paragraphs, flagging unverified tool claims and unverified time-sensitive responses, and disclosing model fallbacks transparently. `extract_comparison_options()` resolves comparison follow-ups (e.g., `"Which one is better?"` → `PostgreSQL vs MongoDB`). Repeatable 14-category evaluation generates `outputs/intelligence_eval_report.{json,md}` with optional `--reference-provider` comparison.
- **Groq Temporary AI Provider & `.env` Security Layer (`ultron/config.py`, `ultron/core/llm_providers.py`, `ultron/core/brain.py`, `.env.example`)**: Stdlib `load_dotenv_file()` loads project-root `.env` (`GROQ_API_KEY`, `AI_PROVIDER=groq`, `AI_MODEL=openai/gpt-oss-120b`) without overwriting existing environment variables or committing secrets (`.env` and `.env.*` ignored via `.gitignore`, `!.env.example` tracked). `is_placeholder_secret()` and `validate_startup_ai_config()` catch missing/placeholder keys safely without secret exposure. Groq uses its official OpenAI-compatible REST endpoint (`https://api.groq.com/openai/v1/chat/completions` + `GET /openai/v1/models` via `verify_groq_model()`), UTF-8 SSE streaming with `cancel_event`, HTTP `429` `Retry-After` handling, zero silent model switching, and zero leakage into OpenAI while `AI_PROVIDER=groq`. Switching later to OpenAI requires only setting `AI_PROVIDER=openai`, `OPENAI_API_KEY`, and `OPENAI_MODEL`. `TurnTelemetry` adds `api_request_start_ms`, `first_text_displayed_ms`, `speech_gen_start_ms`, `first_audio_received_ms`, and `first_audio_played_ms`.
- **AI Provider Verification System (`ultron/core/provider_verify.py`, `llm_providers.py`, `butler.py`, `brain.py`, `ui/app.py`)**: Compact header indicator pill (`● provider · model · STATUS` covering `CONNECTED`, `CONNECTING`, `DISCONNECTED`, `ERROR`) plus actual-handler reply badges (`groq/openai/gpt-oss-120b · ...`). `AIRequestLogger` records every streaming/non-streaming request (provider, model, timestamp, first-token latency, total time, ok, status code, error kind, sanitized error) to `~/.ultron/ai_requests.jsonl` with strict regex credential redaction (`sanitize_log_text`). `ProviderDiagnosticServer` serves credential-free localhost JSON on `http://127.0.0.1:51790/api/provider` (`/health`, `/api/provider/logs`). Silent cross-provider switching and redundant stream fallback calls are disabled; auth (`401`/`403`), quota (`402`), rate-limit (`429`), unavailable model (`404`), and network errors are classified explicitly. Background subconscious LLM calls pass `background=True` so they never flicker foreground `CONNECTED` status back to `CONNECTING`.
- **Text-First Intelligent Speech Behaviour (`ultron/core/speech_policy.py`, `config.py`, `voice.py`, `brain.py`, `ui/app.py`, `cli.py`)**: Normal text chat stays silent by default (`VoiceConfig.speech_mode = "silent_by_default"`, `speech_length = "short"`). Preferences → Voice exposes all 4 modes (`silent_by_default`, `voice_chat_only`, `speak_all`, `explicit_only`) and 3 lengths (`very_short`, `short`, `conversational`). `decide_speech_permission()` gates automatic TTS on interaction mode (`text` vs `voice`), explicit speech/silence requests, and brief alerts. `generate_spoken_summary()` creates a separate, crisp gentleman-style spoken version asynchronously (`background=True` with reasoning-model token headroom, never reading code/tables/logs verbatim and never delaying text display). Interruptions bump `_speech_turn_id` and call `barge_in()` immediately to prevent stale or overlapping speech.
- **Reliable Response Completion & Auto-Recovery (`ultron/core/completion.py`, `llm_providers.py`, `provider_verify.py`, `butler.py`, `brain.py`, `config.py`, `cognition.py`)**: Fixes silent mid-sentence truncation (caused by `"Tell me a story."` routing to `"fast"` with hardcoded `450`-token caps on reasoning models plus ignored `finish_reason`/`[DONE]`/mid-stream errors). Adds configurable `AIConfig.{output_token_limits, max_output_tokens, stream_connect_timeout_sec, stream_read_timeout_sec, auto_continue_truncated, max_continuation_attempts}`, `"creative"` tier routing, reasoning-model token headroom, explicit `(connect, read)` timeouts, `finish_reason`/`saw_done`/`truncated`/`cancelled`/`reasoning_tokens` tracking across all 5 providers (and fixes unreachable Claude streaming indentation bug), context-aware truncation detection, overlap-free streaming & non-streaming auto-continuation (`StreamingOverlapBuffer`, `stitch_continuation_delta`), explicit `"continue"` resumption, honest `INTERRUPTED`/`INCOMPLETE` status badges, and `completion_status="error"` on provider errors.
- **Advanced Intelligence & Permanent Conversation Archive (`ultron/core/archive_search.py`, `memory.py`, `butler.py`, `cognition.py`, `orchestrator.py`, `llm_providers.py`, `subconscious.py`, `brain.py`)**: Upgrades `messages` storage from `8,000` chars to `200,000` chars with `attachments_json`, `provider`, `model`, `topics`, `is_decision`, `is_instruction`, `completion_status`, SQLite FTS5 (`messages_fts` with fallback), and `archive_settings` (`retention_days=0` default, zero auto-deletion). Adds hybrid FTS5 + concept/TF-IDF semantic search (`search_messages_hybrid()`), cross-conversation context reconstruction (`reconstruct_conversation_context()` run in parallel with RAG & subconscious recall), JSON/Markdown full archive export, single-message deletion synced to FTS5, and archive chat commands. Upgrades deep intent (`speech_act`, `constraints`, `sub_goals`, `references_past_conversation`), pronoun resolution, anti-slop prose/reasoning prompts, live `ResearchEngine` grounding before LLM answers, `role_models` routing via `select_model_for_tier()`, targeted self-correction revision (`revise_answer_with_self_correction()`), and fixes both `subconscious.learn_fact(session_id=...)` `TypeError`, `_distill_with_llm` `max_tokens=160→480`, trailing-period equation regex in `orchestrator.py`, and interrogative `"Remember the discussion...?"` hijack in `remember_note`.
- **Complete Intelligence & Autonomy Backend (`orchestrator.py`, `specialists.py`, `research.py`, `vision.py`, `awareness.py`, `EVENT_CONTRACT.md`)**:
  - `UltronOrchestrator` routes every prompt into a structured `ExecutionDecision` (capability set, semantic `model_role`, reasoning effort, permission requirement, specialist delegation).
  - `EventBus` emits isolated, JSON-serializable avatar events (`idle`, `listening`, `thinking`, `speaking`, `interrupted`, `task_execution`, `research`, `error`) documented in [EVENT_CONTRACT.md](EVENT_CONTRACT.md) without modifying the animation developer's files.
  - `self_check_response()` performs lightweight internal verification (inline arithmetic mismatch detection, always/never contradiction checks, factual certainty labeling `certain`/`inferred`/`uncertain`, grounding/fallback checks).
  - `SpecialistCoordinator` runs up to 3 specialist passes (`research`, `coding`, `math`, `creative`, `sysadmin`) sequentially for 16 GB RAM efficiency and synthesizes under one ULTRON voice.
  - `ResearchEngine` wraps `web_agent.py` with source reliability scoring (`official_docs` / `academic` / `reference` / `reputable_news` / `community` / `web`) and verified-only citations.
  - `VisionEngine` gates screen & webcam access behind explicit consent (`allow_screen_capture`, `allow_webcam_capture`), using multimodal LLMs with local OCR fallback.
  - `EnvironmentAwareness`, configurable `ProactiveMonitor`, and honest `CalendarAdapter` (reports `unavailable` until OAuth credentials are configured).
  - `SubconsciousEngine.resolve_project_continuity()` resolves `"continue working on <project/topic>"`; `RAGEngine` ingests `.csv`/`.tsv`/`.xlsx` alongside code/PDF/DOCX; `AutonomousTaskRunner.run_goal(..., cancel_event=...)` supports immediate stop cancellation; `AIConfig.role_models` and explicit `allow_provider_fallback`/`fallback_provider` extend multi-model control.

## Capability Status Matrix (Honest Audit — 22-12-2026)

| Capability | Status | Notes |
| --- | --- | --- |
| ULTRON's Brain (`UltronOrchestrator` + `EventBus`) | **Fully Implemented** | Routes capabilities, model roles, effort, and emits avatar events |
| Self-correction & certainty labeling | **Fully Implemented** | Inline math check, contradiction check, grounding, `<think>` stripping, fallback disclosure |
| Multi-model role routing (`Groq`/`OpenAI`/`Gemini`/`Claude`/`Ollama`) | **Fully Implemented** | `role_models`, explicit `allow_provider_fallback`, `ProviderDiagnosticServer`, live Groq verified |
| Persistent 5-layer memory & project continuity | **Fully Implemented** | SQLite across restarts, `resolve_project_continuity()`, forget/update/search |
| Knowledge ingestion (code, MD/TXT, PDF, DOCX, CSV/TSV/XLSX) | **Fully Implemented** | Hybrid SQLite + MiniLM/TF-IDF RAG |
| Text-first speech & separate spoken summaries | **Fully Implemented** | `silent_by_default`, 4 modes, 3 lengths, `commanding_baritone` profile (licensed TTS, no voice cloning) |
| Live multi-source research & citation scoring | **Fully Implemented** | Reliability tiers + verified-only URLs; depends on network reachability |
| Specialist AI agents (5 roles, single-voice synthesis) | **Fully Implemented** | Sequential execution to respect 16 GB RAM & API rate limits |
| Autonomous task execution, Downloads org & `cancel_event` | **Fully Implemented** | Permission gates for destructive ops, audit/undo log, immediate stop |
| Screen/image analysis & OCR fallback | **Partially Implemented** | Uploaded images & permission-gated screenshots work; multimodal quality depends on configured API key |
| Proactive monitoring & environment awareness | **Fully Implemented** | CPU/RAM/Disk/windows/tasks/errors; disabled by default until opted in |
| Email (IMAP/SMTP), notes, tasks, reminders, launcher | **Partially Implemented** | Local notes/tasks/reminders/launcher ready; Email requires SMTP/IMAP credentials |
| Webcam live capture & analysis | **Unavailable** | Disabled by default; requires explicit permission + `opencv-python` hardware integration |
| Calendar API (Google / Microsoft Graph) | **Unavailable** | `CalendarAdapter` honestly reports `unavailable` until OAuth credentials are configured |
| Deep GUI automation for arbitrary third-party apps | **Planned** | Current control covers Windows Settings, launch/focus/close, clipboard, audio, Edge CDP/Playwright |

## Desktop interface and motion

The desktop shell remains PySide6. The chat surface runs in Qt WebEngine and
communicates with the shell through QWebChannel. `ultron/ui/motion.py` draws
the native identity, outline controls, and short button highlights.
`ultron/ui/assets/web/ultron_motion.css` and `ultron_anim.js` provide the
matching vector welcome scene, state colors, message motion, and reduced motion
behavior. The chat still renders streamed text as it arrives.

The shell sends real assistant states and normalized microphone or playback
levels to the native core, voice meter, and chat surface. The voice meter stays
at its baseline until samples are available. Speech providers that do not expose
PCM levels still show the speaking status. The visual layer pauses when the
window is inactive and follows the reduced motion preference.

Windows speech can render into a temporary WAV for playback through WinMM.
Neural MP3 speech is decoded with `miniaudio` for the same playback path.
The meter reads short PCM windows at the output device's reported position.
If decoding or the output path is unavailable, neural speech can fall back to
the existing MCI player without a waveform. Temporary speech files are removed
after playback. Stopping speech clears the visual level and prevents a late
response from restarting speech for that turn.

The sidebar includes history search, a new chat action, a personality selector,
and Settings. Personality labels map to the existing behavior modes. Preferences
include General, Appearance, AI Models, Memory, Performance, Personality, and
Voice sections. Memory controls configure the existing project context retrieval.
The composer adapts its labels and hints as the window and side panels change
size. Enter sends and Shift+Enter adds a line.
