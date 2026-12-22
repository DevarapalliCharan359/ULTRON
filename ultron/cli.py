"""Terminal chat and voice CLI mode for ULTRON."""

from __future__ import annotations

import json

from ultron.config import load_config
from ultron.core.brain import UltronBrain
from ultron.core.voice import VoiceEngine, strip_wake_word


def run_cli(voice_mode: bool = False, wake_mode: bool = False) -> int:
    """Interactive terminal loop for ULTRON chat and voice."""
    cfg = load_config()
    brain = UltronBrain(cfg)
    voice = VoiceEngine(cfg.voice, transformers_engine=brain.butler.llm.transformers)

    print("ULTRON AI Butler CLI Online (Windows 11). Type 'help', 'mic' to speak, or 'exit' to quit.")
    if wake_mode:
        print(f"Wake-word capture active (say '{cfg.voice.wake_word} <command>').")
    elif voice_mode:
        print("Voice capture mode active.")

    try:
        while True:
            turn_mode = "text"
            try:
                if wake_mode:
                    turn_mode = "voice"
                    heard = voice.listen_once(timeout_sec=4)
                    if not heard.ok:
                        continue
                    matched, cmd = strip_wake_word(heard.text, cfg.voice.wake_word)
                    if not matched:
                        continue
                    if not cmd:
                        voice.speak("Yes, listening.")
                        follow = voice.listen_once()
                        if not follow.ok:
                            continue
                        user_text = follow.text
                    else:
                        user_text = cmd
                    print(f"\nYou (wake voice): {user_text}")
                elif voice_mode:
                    turn_mode = "voice"
                    print("\n[Listening...]")
                    heard = voice.listen_once()
                    if not heard.ok:
                        print(f"[Voice] {heard.error}")
                        user_text = input("You (type or 'exit'): ").strip()
                    else:
                        user_text = heard.text
                        print(f"You (voice): {user_text}")
                else:
                    user_text = input("\nYou: ").strip()
            except (EOFError, KeyboardInterrupt):
                print("\nULTRON offline.")
                return 0

            if not user_text:
                continue
            if user_text.lower() in {"exit", "quit", "bye"}:
                print("ULTRON offline.")
                return 0
            if user_text.lower() == "mic":
                print("[Listening...]")
                heard = voice.listen_once()
                if not heard.ok:
                    print(f"[Voice] {heard.error}")
                    continue
                turn_mode = "voice"
                user_text = heard.text
                print(f"You (voice): {user_text}")

            try:
                resp = brain.process(user_text, interaction_mode=turn_mode)
            except Exception as exc:
                print(f"\nULTRON [Error]: {exc}")
                continue
            print(f"\nULTRON:\n{resp.reply}")
            if resp.should_speak and cfg.voice.tts_enabled:
                spoken = brain.build_spoken_response(
                    resp.reply,
                    user_text=user_text,
                    speak_hint=resp.speak_text,
                    llm_summarize=True,
                )
                if spoken:
                    voice.speak(spoken)

            if resp.pending_action is not None:
                try:
                    ans = input("\nConfirm action? [y/N]: ").strip().lower()
                except (EOFError, KeyboardInterrupt):
                    print("\nULTRON: Action cancelled.")
                    return 0
                if ans in {"y", "yes"}:
                    try:
                        result = resp.pending_action.executor()
                        out = (
                            result.get("message") or result.get("raw_output") or json.dumps(result, indent=2)
                            if isinstance(result, dict)
                            else str(result)
                        )
                        print(f"\nULTRON:\n{out}")
                    except Exception as exc:
                        print(f"\nULTRON [Action Error]: {exc}")
                else:
                    print("\nULTRON: Action cancelled.")
    finally:
        voice.shutdown()
        brain.butler.close()
