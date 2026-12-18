# ULTRON speech provider review

Reviewed 18 December 2026. This records the available trade-offs; ULTRON does not send speech to a paid provider unless its backend is selected and the required account credentials are supplied.

| Provider | Voice and latency | Cost / access | ULTRON fit |
| --- | --- | --- | --- |
| **Edge neural speech (`edge-tts`)** | Neural voices, adjustable rate and pitch; output is assembled in order before playback. The package calls Microsoft's Edge online speech service, but is a community wrapper rather than an official Microsoft API. | No API key or separate plan is configured in ULTRON. Requires internet and service availability. | Keep as the current `auto` neural path for its quality-to-cost balance. Gracefully falls back if synthesis fails. |
| **Windows System.Speech** | Local speech synthesis, immediate cancellation by stopping its process, and no network round trip. Voice quality and available voices depend on Windows. | Included with Windows; no TTS API credential. | Keep as the offline/device fallback. |
| **Azure AI Speech** | Official neural voices, SSML controls, and streaming/non-streaming formats. | Account, region and key required; synthesis is billed per character. | Strong reliability candidate for a later official cloud adapter, but requires a user-owned Azure resource. |
| **ElevenLabs** | Natural expressive voices, voice design, and low-latency Flash/Turbo models. | API/account required; metered credits and paid plans for larger usage. | Potential premium opt-in once the user supplies a key and chooses a budget. No credentials are present, so it is not enabled. |
| **OpenAI speech** | Promptable tone, accent and emotion; streaming is available. | API key and metered usage required. | Do not add now: current speech docs announce the `tts-1`, `tts-1-hd`, and `gpt-4o-mini-tts` shutdown on 6 January 2027 and point new integrations to Realtime, which would add migration work immediately. |
| **Piper (OHF-Voice)** | Local neural synthesis with no network latency after model load. | Local runtime and voice files; each voice has separate licensing, and the current engine is GPL-3.0-or-later. | Useful offline option only after selecting and reviewing a specific model's license and packaging implications. |

## Current decision

Keep the existing switchable `auto`, `edge_tts`, and `system_speech` paths. `auto` tries Edge neural synthesis, then uses Windows speech if the provider is unavailable or synthesis fails. Fresh configurations default to the male British English `en-GB-RyanNeural`; the former stock Andrew default migrates to Ryan on next app start, while other saved voice choices are preserved. The editable selector also includes `en-GB-ThomasNeural` and keeps custom IDs available. The Preferences preview auditions the currently selected provider, voice and pitch without saving it; a new audition cancels the old one.

Long completed responses are buffered as one utterance, with no character truncation in the speech pipeline. This avoids sentence-by-sentence request restarts; it also means speech begins after the final response is ready. Provider streaming quality, pronunciation, and naturalness should be auditioned through the Voice preview on the target Windows machine because they depend on service availability and installed audio hardware.

## References

- [edge-tts project](https://github.com/rany2/edge-tts)
- [Azure Speech text-to-speech](https://learn.microsoft.com/en-us/azure/ai-services/Speech-Service/text-to-speech) and [pricing](https://azure.microsoft.com/en-us/pricing/details/speech/)
- [ElevenLabs pricing](https://elevenlabs.io/pricing)
- [OpenAI text-to-speech lifecycle and guide](https://developers.openai.com/api/docs/guides/text-to-speech)
- [Piper engine](https://github.com/OHF-Voice/piper1-gpl), [voice licensing](https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/LICENSING.md)
