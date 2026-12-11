"""Main entry point for ULTRON Windows 11 AI Butler & Voice Assistant."""

from __future__ import annotations

import argparse


def main() -> int:
    parser = argparse.ArgumentParser(description="ULTRON — Windows 11 AI Butler, Voice & Chat Assistant")
    parser.add_argument("--cli", action="store_true", help="Run in terminal chat mode instead of GUI")
    parser.add_argument("--voice", action="store_true", help="Start CLI in continuous voice listening mode")
    parser.add_argument("--wake", action="store_true", help="Start CLI in wake-word ('ultron ...') mode")
    args = parser.parse_args()

    if args.cli or args.voice or args.wake:
        from ultron.cli import run_cli

        return run_cli(voice_mode=args.voice, wake_mode=args.wake)

    from ultron.ui.app import launch_gui

    return launch_gui()


if __name__ == "__main__":
    raise SystemExit(main())
