# ULTRON Backend-to-Avatar Event Contract

For the frontend/animation developer integrating the animated ULTRON avatar **without modifying backend logic**.

## Subscribing in Python

```python
unsubscribe = brain.events.subscribe(on_ultron_event)
# Call unsubscribe() on shutdown.
```

`brain.events.last_event` returns the latest emitted packet at any time. Subscriber exceptions are isolated so UI errors never interrupt backend reasoning or tasks.

## Event Names

| Event | Trigger | Typical Avatar Behaviour |
| --- | --- | --- |
| `idle` | Turn completed without speaking or system returned to standby | Calm ambient core |
| `listening` | Voice capture / wake-word listening started *(UI/voice hook)* | Mic pulse / audio-reactive ring |
| `thinking` | `UltronOrchestrator.decide()` routed a user request | Active neural reasoning motion |
| `speaking` | Speech policy approved spoken output for this turn | Audio-reactive waveform / speaking glow |
| `interrupted` | User stopped generation, muted speech, or cancelled a task | Crisp stop / transition back to `idle` or `listening` |
| `task_execution` | Autonomous goal execution started or progressed | Working / progress ring |
| `research` | Legacy alias kept for backward compatibility (prefer `researching`) | Scanning / research pulse |
| `researching` | Live web search, `web_surf` webpage fetch, `ResearchEngine.research()`, `WebsiteMonitor.check_site()`, or `fetch_youtube_transcript()` started (restores `thinking` / `idle` on completion/error) | Scanning / research pulse |
| `code_update_available` | On-disk Git commit or `ultron/**/*.py` fingerprint changed since startup | Non-blocking restart banner (UI handoff) |
| `error` | Provider error, blocked command, or execution failure | Alert / needs-attention indicator |

## Payload Schema

Every event emits a JSON-serializable dictionary:

```json
{
  "event": "thinking",
  "state": "thinking",
  "source": "orchestrator",
  "timestamp": "2026-12-22T17:20:00.123456+00:00",
  "payload": {
    "capability": "coding",
    "model_role": "programming"
  }
}
```

Common `payload` fields by event:
- `thinking`: `{"capability": str, "model_role": str}`
- `researching`: `{"query": str, "mode": "general|docs|academic|news|web_surf|youtube|monitor", "stage": "search|webpage_fetch|youtube_transcript|website_check|done"}`
- `code_update_available`: `{"running_commit": str, "disk_commit": str, "restart_recommended": bool, "reason": str}`
- `research`: `{"query": str, "mode": "general|docs|academic|news"}` *(legacy alias)*
- `task_execution`: `{"goal": str}`
- `speaking`: `{"reason": str}` (e.g. `"voice_chat_active"`, `"explicit_request"`, `"brief_alert"`)
- `error`: `{"action": str, "error_kind": str}`
- `interrupted`: `{"action": str}`
- `idle`: `{"action": str}`

No API keys, credentials, or raw private files are ever included in event payloads.

## Voice Profile Metadata (No Voice Cloning)

`VoiceConfig.voice_profile` defaults to `"commanding_baritone"` (licensed deep mature masculine TTS voices such as default `en-US-GuyNeural`, or selectable `en-US-AndrewNeural` / `en-GB-RyanNeural` / `en-GB-ThomasNeural` via Edge-TTS or Windows `System.Speech` SSML — never cloning a real actor's voice). Speech output stays silent by default in text chat (`VoiceConfig.speech_mode = "silent_by_default"`).

## Response Completion Metadata (UI Continuation Hook)

`BrainResponse` now exposes completion reliability fields for the chat UI without altering existing streaming callbacks:
- `completion_status`: `"completed"` | `"truncated"` | `"stream_interrupted"` | `"cancelled"` | `"error"`
- `finish_reason`: provider finish/stop reason (e.g. `"stop"`, `"length"`, `"end_turn"`, `"max_tokens"`)
- `truncated`: `bool` (`True` when cut off and automatic recovery did not finish it)
- `recovered`: `bool` (`True` when automatic continuation completed the response transparently)
- `continuation_attempts`: `int`
- `can_continue`: `bool` (`True` when sending `"continue"` or clicking a future UI Continue button can resume seamlessly from the exact stopping point)

Recommended optional frontend enhancement for the UI developer: render an inline **Continue** button on assistant messages where `can_continue === true && completion_status !== "completed"` that submits `"continue"` (the backend handles overlap-free resumption automatically). Note: `chat_canvas.py`'s existing `ultronUpdateStream` / `ultronFinishStream` JS handlers were verified free of buffering truncation defects.

## Learning Dashboard Backend API (For Future UI Integration)

No UI redesign was performed here. The UI developer can call either the Python methods on `brain.butler.learning` or attach `learning_api=brain.butler.learning` to `ProviderDiagnosticServer` (localhost-only `127.0.0.1:51790`):

- `GET /api/learning/status` → `learning.dashboard_status()` (counts, RAG stats, recent async jobs, errors, retention days)
- `GET /api/learning/collections` → `learning.dashboard_collections()`
- `GET /api/learning/history?limit=50` → `learning.dashboard_history(limit)`
- `GET /api/learning/documents?collection=...` → `learning.dashboard_documents(collection)`
- `GET /api/learning/search?q=...` → `learning.dashboard_search(query)`
- `GET /api/learning/errors` → `learning.dashboard_errors()`
- Python-only mutating methods: `learning.dashboard_source_detail(knowledge_id)`, `learning.dashboard_delete(target)`, `learning.learn_document(path, async_ingest=True)`, `learning.export_knowledge("json"|"markdown")`

## ULTRON CORE Backend API (For Future UI Integration — Read-Only, No Credentials)

Attach `core_api=brain.butler.core` to `ProviderDiagnosticServer` (`127.0.0.1:51790`):

- `GET /api/core/status` → `core.status_summary()` (core readiness, Groq provider/model, KG/task/research/site/workflow/device counts, predictive diagnostics, `local_models_enabled: false`)
- `GET /api/core/diagnostics` → `core.diagnostics.run_report()` (LLM, API logs, DB `PRAGMA quick_check`, RAG, filesystem, voice, streaming, task failures, RAM/storage)
- `GET /api/core/kg?scope=` → Knowledge Graph stats, entities, relations (`explicit`/`inferred`), and open contradictions
- `GET /api/core/tasks?state=` → Persistent resumable tasks (`pending`/`running`/`paused`/`awaiting_approval`/`failed`/`completed`/`cancelled`)
- `GET /api/core/research` → Multi-stage research projects and citations
- `GET /api/core/sites` → Monitored websites (pause/resume/delete via Python API)
- `GET /api/core/workflows` → Reusable automation workflows
- `GET /api/core/twin` → Digital Environment Twin nodes + privacy-controlled activity log
- `GET /api/core/devices` → Registered cross-device clients (never exposes tokens or hashes)

## Provider Failover & Safe Filesystem Writes (Backend)

- **Opt-in failover metadata (`last_request_meta` / `/api/provider`):** `failover_used`, `failover_from`, `failover_reason`, `failover_chain` (controlled by `AIConfig.allow_provider_fallback`, `failover_chain`, and `failover_on_statuses=[429, 404]`; disabled by default so providers never switch silently).
- **Permission-gated write tools (`FilesystemTool`):** `fs_create_file`, `fs_write_file`, and `fs_patch_file` always stage a unified diff preview + single-use `approval_token` (secret-checked, allowlist-restricted, TOCTOU hash-verified). Only explicit approval (`approve write <token>`, `PendingAction` confirmation bar, or `approve_pending_write(token)`) applies atomically and records an `agent_build` undo entry in `action_audit`.
- **CalendarAdapter (`CalendarConfig`):** Supports local RFC 5545 `.ics` files (`provider="ics"`) or env-referenced Google Calendar OAuth bearer token (`provider="google_calendar"`, `google_token_env="GOOGLE_CALENDAR_TOKEN"` — never stored in `config.json`).

## Memory Control Plane & Runtime Metadata API (`127.0.0.1:51790`, No Credentials)
Attach `memory_api=brain.butler.memory` to `ProviderDiagnosticServer`:
- `/api/provider` now includes `runtime`: `{pid, started_at, running_commit, disk_commit, code_update_available, restart_recommended, reason}`.
- `GET /api/memory/list?pinned=0|1&limit=50`, `GET /api/memory/search?q=...`, `GET /api/memory/contradictions?status=open`
- `POST /api/memory/edit`, `POST /api/memory/pin`, `POST /api/memory/forget`, `POST /api/memory/prune`, `POST /api/memory/contradictions/resolve`
