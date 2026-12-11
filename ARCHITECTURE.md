# ULTRON — Windows 11 AI Butler, Voice & Multi-LLM Assistant Architecture

## 1. High-Level Windows 11 Architecture

```mermaid
flowchart TD
    UI["PySide6 Dark HUD / Terminal CLI"] --> Voice["Voice Engine (WinMM Mic/Speaker Routing, System.Speech SSML, Wake-Word, Whisper ASR)"]
    UI --> Brain["UltronBrain (Hybrid Offline NLU + Multi-LLM Router)"]
    Voice <--> Brain

    Brain --> Butler["AI Butler (SQLite Memory, Tasks, Notes, Project Workspaces, Daily Briefing)"]
    Butler --> RAG["Hybrid RAG Engine (SQLite + Dense Embeddings + TF-IDF Cosine)"]
    Butler --> Agent["Agentic Project Builder (Antigravity/Claude-style Plan, Edit, Test)"]
    Brain --> LLMs["Multi-LLM Router (Claude, Gemini, OpenAI-Compat, Ollama, HuggingFace Transformers)"]

    Brain --> Safety["Safety & Confirmation Gate (SAFE / CONFIRM / BLOCKED)"]
    Safety --> Skills["Modular Windows 11 & Web Skills"]

    Skills --> S1["Secure Web Agent (HTTPS-only, SSRF guard, Search, Fetch, SHA-256 Download)"]
    Skills --> S2["Audio Devices (WinMM waveIn/waveOut Enum & Capture/Playback, CoreAudio Volume/Mute)"]
    Skills --> S3["Win11 Settings & Control (Theme, Power Plans, Lock/Sleep, Wi-Fi/DNS, Services, Processes, Env, Clipboard, Screenshot)"]
    Skills --> S4["Launcher & App Verifier (Registry, Start Menu, Authenticode, SHA-256, psutil)"]
    Skills --> S5["System Updater & Email (winget, pip, Windows Update, IMAP/SMTP)"]
    Skills --> S6["Data Processor & Win11 Architect (pandas/matplotlib, Blueprints & Scaffolds)"]
```

## 2. Core Modules
1. **Interfaces (`ultron/ui/app.py`, `ultron/cli.py`)**: PySide6 dark HUD with multi-tab Settings (`AI & RAG`, `Voice & Audio`, `Safety, Web & Email`), wake-word toggle, connected audio device selectors, confirmation panel, and terminal CLI (`--cli`, `--voice`, `--wake`).
2. **Voice & Audio (`ultron/core/voice.py`, `ultron/skills/audio_devices.py`)**: Enumerates connected WinMM/PnP microphones and speakers, records/plays via selected device IDs, reads/sets Windows master volume/mute via CoreAudio COM, and synthesizes natural butler speech using W3C SSML or local Whisper ASR.
3. **AI Butler, Multi-LLM, Transformers & RAG (`ultron/core/butler.py`, `memory.py`, `llm_providers.py`, `transformers_engine.py`, `rag.py`, `agent_builder.py`)**: Persistent SQLite memory for projects, tasks, and notes; hybrid local RAG; Anthropic Claude, Google Gemini, OpenAI-compatible, local Ollama, and local HuggingFace Transformers integration; Antigravity/Claude-style agentic project builder.
4. **Safety & System/Web Skills (`ultron/core/safety.py`, `web_agent.py`, `win11_settings.py`, `launcher.py`, `app_verifier.py`, `system_updater.py`, `email_skill.py`, `data_processor.py`, `win11_architect.py`)**: Blocks destructive operations and enforces explicit user confirmation for Windows settings changes, web requests, installs, emails, and file scaffolds/edits.
