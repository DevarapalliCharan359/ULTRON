# ULTRON Changelog

## [Unreleased] — Complete Intelligence & Autonomy Architecture Upgrade (22-12-2026)

### Added
- **ULTRON's Brain & Event Bus (`ultron/core/orchestrator.py`, `EVENT_CONTRACT.md`)**: Central `UltronOrchestrator` producing structured `ExecutionDecision` plans, thread-safe `EventBus` emitting `idle`/`listening`/`thinking`/`speaking`/`interrupted`/`task_execution`/`research`/`error` for the separate avatar developer, `self_check_response()` (arithmetic mismatch + contradiction + certainty checks), and `detect_explanation_style_preference()`.
- **Specialist Agents (`ultron/core/specialists.py`)**: 5-role `SpecialistCoordinator` (`research`, `coding`, `math`, `creative`, `sysadmin`) executing sequentially for 16 GB RAM efficiency and synthesizing under one ULTRON voice.
- **Verified Multi-Source Research (`ultron/core/research.py`)**: `ResearchEngine` with domain reliability scoring (`official_docs`, `academic`, `reference`, `reputable_news`, `community`, `web`), verified-only citations, and `general`/`docs`/`academic`/`news` expansion.
- **Permission-Gated Vision (`ultron/core/vision.py`)**: `VisionEngine` supporting uploaded images, OCR fallback, explicit-consent screenshots, and explicit-consent webcam boundary (off by default).
- **Awareness, Proactive Monitor & Calendar Boundary (`ultron/core/awareness.py`)**: `EnvironmentAwareness`, configurable `ProactiveMonitor`, and honest `CalendarAdapter` (`unavailable` until OAuth configured).
- **Tests (`tests/test_ultron.py`)**: Added `TestIntelligenceAndAutonomyUpgrade` (4 tests); verified **32 / 32 OK** across core, security, speech, verification, and Groq suites plus live Groq orchestrator check.

### Changed
- `ultron/config.py`: Added `MODEL_ROLES`, `AIConfig.role_models`, explicit `allow_provider_fallback`/`fallback_provider`, `VoiceConfig.voice_profile = "commanding_baritone"`, and `AwarenessConfig`.
- `ultron/core/llm_providers.py`: Added `select_model_for_role()` and explicit opt-in fallback provider support.
- `ultron/core/cognition.py`: Refined `ultron_classic` toward original ULTRON-inspired intellect (still subordinate to factual accuracy and emotional/crisis safety).
- `ultron/core/subconscious.py`: Added `resolve_project_continuity()` for `"continue working on <project/topic>"`.
- `ultron/core/task_runner.py`: Added `cancel_event` cancellation across ReAct and deterministic loops.
- `ultron/core/rag.py`: Added `.csv`, `.tsv`, and `.xlsx` spreadsheet ingestion.
- `ultron/core/brain.py`: Wired orchestrator, event bus, specialists, research, vision, awareness, proactive monitor, calendar status, and `self_check_response()` cleanly without modifying any frontend/animation file.

## Previous Upgrade — Text-First Intelligent Speech Behaviour (22-12-2026)

### Added
- **Speech Policy & Separate Spoken Summary Engine (`ultron/core/speech_policy.py`)**: Added `SPEECH_MODES` (`silent_by_default`, `voice_chat_only`, `speak_all`, `explicit_only`), `SPEECH_LENGTHS` (`very_short`, `short`, `conversational`), `classify_content_for_speech()` (code/table/log/long-technical detection), `is_explicit_speech_request()`, `is_explicit_silence_request()`, `is_replay_aloud_command()`, `decide_speech_permission()`, and `generate_spoken_summary()` (separate concise gentleman-style spoken response with `background=True` LLM calls and reasoning-model `max_tokens` headroom).
- **Preferences → Voice Settings (`ultron/config.py`, `ultron/ui/app.py`)**: Added `VoiceConfig.speech_mode` (default `silent_by_default`) and `VoiceConfig.speech_length` (default `short`) plus matching dropdowns in Settings.
- **Regression Suite (`tests/test_ultron.py`, `tests/test_ui_motion.py`)**: Added `TestIntelligentSpeechBehaviour` (4 tests) and updated `test_desktop_navigation_and_streaming` to assert silent text chat and active voice-chat playback (**33 / 33 OK**, 1 skipped; live Groq verification passed).

### Changed
- `UltronBrain.process()` and `_finalize()` (`ultron/core/brain.py`) now accept `interaction_mode` (`text` | `voice`) and `is_alert`, compute `should_speak` / `speech_reason` / `speech_mode`, handle `"read that aloud"` replay cleanly, and provide `build_spoken_response()`.
- `UltronWindow` (`ultron/ui/app.py`) and `run_cli()` (`ultron/cli.py`) stay silent on typed text chat by default, route mic/wake inputs as `interaction_mode="voice"`, synthesize spoken summaries asynchronously in the background after text display, guard `_on_action_executed()` via speech policy, and invalidate stale speech workers via `_speech_turn_id` on interruption.
- `compose_spoken_response()` (`ultron/core/voice.py`) now delegates to `generate_spoken_summary()`.

## Previous Upgrade — AI Provider Verification System (20-12-2026)

### Added
- **Provider Verification Module (`ultron/core/provider_verify.py`)**: Status constants (`CONNECTED`, `CONNECTING`, `DISCONNECTED`, `ERROR`), credential redaction (`sanitize_log_text`), error classifier (`auth`, `quota`, `rate_limit`, `model_unavailable`, `network`, `server`), thread-safe `AIRequestLogger` (`~/.ultron/ai_requests.jsonl`), and localhost-only HTTP `ProviderDiagnosticServer` (`http://127.0.0.1:51790/api/provider`, `/health`, `/api/provider/logs` with `credentials_exposed: false`).
- **UI Provider Indicator & Reply Handler Badges (`ultron/ui/app.py`)**: Added a compact, non-intrusive status pill in the top bar displaying active provider, exact model ID, and live connection state (`CONNECTED` / `CONNECTING` / `DISCONNECTED` / `ERROR`) with diagnostic tooltip, plus exact handler tags on AI replies.
- **In-Chat Diagnostic Command (`ultron/core/brain.py`)**: Added `provider status` / `verify provider` / `provider diagnostics` reporting exact configured vs actual provider, model, status, request counts, and latency without secrets.
- **Verification Tests (`tests/test_ultron.py`)**: Added `TestAIProviderVerificationSystem` (3 tests); verified live Groq `openai/gpt-oss-120b` request (`CONNECTED`, `748.69 ms` TTFT, `806.76 ms` total, `1 ok / 0 err`, zero credential exposure).

### Changed
- Disabled silent cross-provider switching and redundant double-calls on failed streams inside `LLMRouter` (`ultron/core/llm_providers.py`) and prevented failed providers from being disguised behind web search fallbacks (`ultron/core/brain.py`).
- Passed `background=True` from `SubconsciousEngine._distill_with_llm()` (`ultron/core/subconscious.py`) so background distillation logs accurately without flickering foreground `CONNECTED` status back to `CONNECTING`.

## Previous Upgrade — Groq Temporary AI Brain & Real-Time Pipeline Upgrade (20-12-2026)

### Added
- **Secure `.env` & Startup Validation (`ultron/config.py`, `.env.example`, `.gitignore`)**: Added stdlib `load_dotenv_file()` (never overwrites existing environment variables), `is_placeholder_secret()`, and `validate_startup_ai_config()` plus DPAPI protection for `groq_api_key`. Created `.env.example` (placeholders only) and gitignored `.env` / `.env.*` (`!.env.example` tracked).
- **Groq Provider Integration (`ultron/core/llm_providers.py`, `ultron/core/brain.py`, `ultron/ui/app.py`)**: Added Groq support against `https://api.groq.com/openai/v1/chat/completions` (`llama-3.3-70b-versatile` default), SSE streaming with `cancel_event`, HTTP `429` `Retry-After` backoff, `verify_groq_model()` (`GET /openai/v1/models`) suggesting accessible alternatives instead of silently switching models, startup notice in `UltronWindow` when `.env` key is missing/placeholder, and `"groq"` selector entries in Settings and sidebar combos.
- **Stage Latency Timestamps (`ultron/core/telemetry.py`, `ultron/core/brain.py`, `ultron/ui/app.py`)**: Added `api_request_start_ms`, `first_text_displayed_ms`, `speech_gen_start_ms`, `first_audio_received_ms`, and `first_audio_played_ms` to `TurnTelemetry`.
- **Groq & Real-Time Regression Suite (`tests/test_ultron.py`)**: Added `TestGroqProviderAndRealtimePipeline` (6 tests covering `.env`/`.gitignore`, model verification, SSE multi-turn/cancel/429/network failure/no OpenAI leak, placeholder startup guidance, witty-gentleman vs crisis zero-sarcasm directives, and incremental voice streaming + `barge_in()`). Full suite verified **115 / 115 OK**.

### Changed
- Updated `BEHAVIOUR_MODES["ultron_classic"]` and `build_adaptive_system_prompt()` in `ultron/core/cognition.py` to permanent witty, confident gentleman with light dry sarcasm during casual conversation (immediately dropping sarcasm during serious, distressing, or crisis moments; accuracy always beats wit).

## Previous Upgrade — High-Intelligence & Quality-Control Upgrade (20-12-2026)

### Added
- **Centralized Model Registry (`ultron/config.py`)**: Added `DEFAULT_MODEL_TIERS` (`fast`, `smart`, `coding`, `deep` for Gemini, Claude, OpenAI, and Ollama), `AIConfig.model_profiles` JSON overrides, `allow_model_fallback`, and `disclose_model_fallback`.
- **Quality Control & Grounding Verifier (`ultron/core/quality.py`)**: Zero-extra-LLM-call post-check stripping leaked `<think>` / `<reasoning>` tags, deduplicating repeated consecutive paragraphs, flagging unverified tool/action claims, flagging unverified time-sensitive answers when live web retrieval did not run, and disclosing model fallbacks transparently.
- **Comparison Option Coreference (`ultron/core/cognition.py`)**: Added `extract_comparison_options()` so follow-ups like `"Which one is better?"` resolve prior options (e.g., `PostgreSQL vs MongoDB`) cleanly.
- **Dedicated 14-Category Evaluation Suite (`tests/eval_nextgen_intelligence.py`)**: Repeatable benchmark covering General Knowledge, Logical Reasoning, Mathematics, Programming, Debugging, Science, Complex Explanations, Context Retention, Multi-Turn Conversations, Ambiguous Questions, Critical Thinking, Planning, Factual Accuracy, and Current-Information Retrieval, with JSON/Markdown reports and optional `--reference-provider` comparison.

### Changed
- Wired `route_tier` (`fast` / `normal` / `coding` / `deep`) end-to-end across `LLMRouter.generate()`, `_call_single()`, `_call_claude()`, `_call_gemini()`, `_call_openai()`, and `generate_stream()`.
- Enabled persistent `requests.Session()` keep-alive pooling in non-streaming `_call_claude()`, `_call_gemini()`, and `_call_openai()` as well as streaming SSE calls.
- Added `requested_model` and `fallback_from` fields on `LLMResult`, `quality_score` / `quality_flags` on `BrainResponse` and `TurnTelemetry`.

## Previous Milestones (18–20 Dec 2026)
- **Next-Gen Latency & Model Routing (`208fa89`)**: `FAST`/`SMART`/`DEEP` routing, HTTP keep-alive Session pooling, anti-robotic phrase polishing, `PerformanceTracker.report()` bottleneck diagnosis, `tts_first_audio_ms` measurement.
- **Low-Latency Conversational Pipeline (`f5ecdf7`)**: `ultron/core/telemetry.py`, incremental phrase/sentence TTS queue with Edge-TTS prefetching in `auto` mode, `barge_in()` VAD helper, `processing`/`interrupted` UI states, Acceptance Tests 1–8.
- **Unified Multi-Agent Merge (`fa5861e`)**: Integrated Codex UI/voice/GSAP animations (`ec0c5c9`) and Antigravity 5-layer memory, crisis safety, EI modes, and dataset pipeline (`213a90c`).
