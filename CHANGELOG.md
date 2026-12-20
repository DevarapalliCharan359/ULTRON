# ULTRON Changelog

## [Unreleased] — High-Intelligence & Quality-Control Upgrade (20-12-2026)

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
