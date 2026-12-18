# ULTRON Dataset Architecture & Model Inspection

## 1. Current LLM & Voice Stack Inspection (Verified Environment)

- **Central Router (`ultron/core/llm_providers.py`, `ultron/config.py`)**:
  - **Primary Provider Mode**: `auto` (cascades `claude` -> `gemini` -> `openai` -> `ollama`, falling back cleanly to `universal_assistant` + `cognition` + `safety` offline engines when no key is configured).
  - **Default Cloud Models**:
    - Anthropic Claude: `claude-sonnet-4-5` (30s timeout, multi-turn `/v1/messages` + streaming SSE)
    - Google Gemini: `gemini-3.5-flash-lite` (via `google-genai` SDK with structured multi-turn `contents` & `GenerateContentConfig.system_instruction`, plus HTTPS REST fallback)
    - OpenAI-compatible: `gpt-4o-mini`
  - **Local Offline Models**:
    - Local Ollama: `qwen2.5-coder:7b` at `http://localhost:11434` (currently offline unless `ollama serve` is started)
    - Local Transformers (`transformers 4.x`, PyTorch `2.15.0+cpu` cached in `~/.cache/huggingface/hub`):
      - Generation: `Qwen/Qwen2.5-0.5B-Instruct`
      - Dense Embeddings: `sentence-transformers/all-MiniLM-L6-v2`
      - Speech Recognition (STT): `openai/whisper-tiny.en`
  - **Voice Output (TTS)**:
    - Primary neural voice (`edge_tts`, installed): `en-US-AndrewMultilingualNeural` with non-blocking interruptible MCI playback (<40ms barge-in)
    - Offline fallback: Windows `System.Speech` SAPI5 persistent host with W3C SSML per-sentence prosody.

## 2. Dataset Strategy: Separation of Concerns

We strictly separate **Evaluation**, **RAG Knowledge Retrieval**, and **Optional Fine-Tuning** — never blindly training ULTRON on raw web dumps or unverified text:

1. **Evaluation (`data/evaluation/`)**: Curated multi-turn safety, emotional intelligence, reasoning, and instruction benchmarks run offline/CI via `tests/eval_intelligence.py` and `tests/eval_datasets.py`.
2. **RAG Retrieval (`RAGEngine`)**: Project codebases and user-approved notes only. Raw conversational datasets are NOT injected into personal RAG to prevent irrelevant trivia contamination.
3. **Optional Fine-Tuning (`data/prepare_datasets.py`)**: Prepares normalized ChatML / JSONL splits with PII/duplicate filtering only if LoRA/SFT is explicitly triggered for a measurable gap in local models (`Qwen2.5`).

## 3. Verified External Dataset Catalog

Only verified Hugging Face links are listed below. Review licenses and privacy rules before downloading:

| Domain | Subdirectory | Dataset Name | Verified Hugging Face URL | Purpose & Suitability |
| --- | --- | --- | --- | --- |
| Conversational | `data/conversational/` | **DailyDialog** (`roskoN/dailydialog`) | https://huggingface.co/datasets/roskoN/dailydialog | Multi-turn everyday dialogue acts & transitions; research evaluation & natural flow baseline |
| Emotional Intelligence | `data/emotional_intelligence/` | **EmpatheticDialogues** (`facebook/empathetic_dialogues`) | https://huggingface.co/datasets/facebook/empathetic_dialogues | 25k empathetic conversations grounded in emotional situations; ideal for support/listening calibration |
| Emotion Recognition | `data/emotional_intelligence/` | **GoEmotions** (`google-research-datasets/go_emotions`) | https://huggingface.co/datasets/google-research-datasets/go_emotions | 58k comments across 27 emotions + neutral; benchmark & classifier calibration (Apache-2.0; filter Reddit slang/bias) |
| Reasoning | `data/reasoning/` | **GSM8K** (`openai/gsm8k`) | https://huggingface.co/datasets/openai/gsm8k | 8.5k multi-step grade school math reasoning tasks (MIT License) |
| Instruction / Chat | `data/instruction_following/` | **OpenAssistant OASST1** (`OpenAssistant/oasst1`) | https://huggingface.co/datasets/OpenAssistant/oasst1 | Human-annotated multi-turn assistant conversation trees (Apache-2.0) |
| Instruction / General | `data/instruction_following/` | **Databricks Dolly 15k** (`databricks/databricks-dolly-15k`) | https://huggingface.co/datasets/databricks/databricks-dolly-15k | Permissive CC-BY-SA-3.0 instruction-following pairs across QA, brainstorming, and summarization |
| Instruction / Tuning | `data/instruction_following/` | **Stanford Alpaca** (`tatsu-lab/alpaca`) | https://huggingface.co/datasets/tatsu-lab/alpaca | 52k instruction demonstrations (CC-BY-NC-4.0 non-commercial evaluation/research only) |
| Speech / ASR | `data/speech/` | **LibriSpeech ASR** (`openslr/librispeech_asr`) | https://huggingface.co/datasets/openslr/librispeech_asr | 16kHz English speech benchmark (`CC-BY-4.0`) for STT WER evaluation |

## 4. Preparing & Validating Data

Run the built-in validator and formatter to sanitize duplicates, reject PII/secrets, and verify JSONL schemas:

```powershell
.\.venv\Scripts\python.exe data\prepare_datasets.py --validate
```
