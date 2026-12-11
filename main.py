"""Main entry point for ULTRON Windows 11 AI Butler & Voice Assistant."""

from __future__ import annotations

import argparse
<<<<<<< HEAD
import socket


def try_activate_existing_instance(port: int = 51789) -> bool:
    """Wake an already-running ULTRON GUI/tray instance via localhost IPC."""
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.4) as sock:
            sock.sendall(b"ACTIVATE\n")
            ack = sock.recv(16)
            return ack.startswith(b"OK")
    except OSError:
        return False
=======
>>>>>>> 1430efdfd797682ff3d2eaf9360275e5bef1acc1


def main() -> int:
    parser = argparse.ArgumentParser(description="ULTRON — Windows 11 AI Butler, Voice & Chat Assistant")
    parser.add_argument("--cli", action="store_true", help="Run in terminal chat mode instead of GUI")
    parser.add_argument("--voice", action="store_true", help="Start CLI in continuous voice listening mode")
    parser.add_argument("--wake", action="store_true", help="Start CLI in wake-word ('ultron ...') mode")
<<<<<<< HEAD
    parser.add_argument("--activate", action="store_true", help="Activate existing ULTRON window or launch if offline")
=======
>>>>>>> 1430efdfd797682ff3d2eaf9360275e5bef1acc1
    args = parser.parse_args()

    if args.cli or args.voice or args.wake:
        from ultron.cli import run_cli

        return run_cli(voice_mode=args.voice, wake_mode=args.wake)

<<<<<<< HEAD
    from ultron.config import load_config

    cfg = load_config()
    if try_activate_existing_instance(cfg.butler.ipc_port):
        return 0

=======
>>>>>>> 1430efdfd797682ff3d2eaf9360275e5bef1acc1
    from ultron.ui.app import launch_gui

    return launch_gui()


if __name__ == "__main__":
    raise SystemExit(main())
