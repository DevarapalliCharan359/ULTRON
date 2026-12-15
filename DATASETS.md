# ULTRON Datasets & Knowledge Evaluation Log

Tracks datasets evaluated from Kaggle / HuggingFace / public open sources for RAG, mathematical reasoning, debugging, and coding validation.

## Candidate Evaluation Policy
Every dataset must be verified for license, duplicates/corruption, bias, compatibility, and measurable benefit before integration.

| Dataset / Source | Platform / ID | License | Capability Target | Decision & Rationale |
| --- | --- | --- | --- | --- |
| `tests/eval_intelligence.py` | Internal (`dev` 29 / `val` 31) | Project MIT | 20 Intelligence Categories (60 cases) | **Active** — Core regression-safe Dev + Held-Out Validation harness |
| **GSM8K** (`openai/gsm8k`) | HuggingFace / Kaggle | **MIT License** | Mathematical reasoning & CoT evaluation | **Selected for Held-Out Eval** — Clean license; matches offline & LLM math-word validation without bloat |
| **MBPP** (`Muennighoff/mbpp`) | HuggingFace / Kaggle | **CC-BY-4.0** | Python coding synthesis & unit-verified execution | **Selected for Coding Eval** — Self-contained tasks + test assertions; great for validating coding prompts when LLM active |
| **HumanEval** (`openai/openai_humaneval`) | HuggingFace / Kaggle | **MIT License** | Zero-shot Python function synthesis (`pass@k`) | **Selected for Coding Eval** — Compact (164 tasks), MIT licensed, tests function correctness directly |
| **CoQA** (`stanfordnlp/coqa`) | HuggingFace / Kaggle | Custom / Academic Research | Multi-turn conversational coreference | **Evaluated / Rejected for Redistribution** — Mixed domain copyright/research terms; ULTRON uses synthetic internal coreference tests (`CR-2`, `CR-3`) instead |
| `tests/eval_datasets.py` | Local Reproducible Harness (`GSM8K` + `HumanEval` patterns) | Project MIT | Multi-step word arithmetic (`44/44`) + Python AST/security & live `exec` functions (`40/40`) + JSONL loader | **Integrated & Verified (`84 / 84` Pass)** — Expanded with V28 modular exponentiation (`modpow`) & central-difference numerical derivative math plus `mod_pow` & `rotate_right` live Python execution |
