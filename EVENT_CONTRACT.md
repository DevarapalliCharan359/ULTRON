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
| `research` | `ResearchEngine.research()` started live multi-source search | Scanning / research pulse |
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
- `research`: `{"query": str, "mode": "general|docs|academic|news"}`
- `task_execution`: `{"goal": str}`
- `speaking`: `{"reason": str}` (e.g. `"voice_chat_active"`, `"explicit_request"`, `"brief_alert"`)
- `error`: `{"action": str, "error_kind": str}`
- `interrupted`: `{"action": str}`
- `idle`: `{"action": str}`

No API keys, credentials, or raw private files are ever included in event payloads.

## Voice Profile Metadata (No Voice Cloning)

`VoiceConfig.voice_profile` defaults to `"commanding_baritone"` (licensed deep mature masculine TTS voices such as default `en-US-GuyNeural`, or selectable `en-US-AndrewNeural` / `en-GB-RyanNeural` / `en-GB-ThomasNeural` via Edge-TTS or Windows `System.Speech` SSML — never cloning a real actor's voice). Speech output stays silent by default in text chat (`VoiceConfig.speech_mode = "silent_by_default"`).
