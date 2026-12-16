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
| `tests/eval_datasets.py` | Local Reproducible Harness (`GSM8K` + `HumanEval` patterns) | Project MIT | Multi-step word arithmetic (`76/76`) + Python AST/security & live `exec` functions (`72/72`) + JSONL loader | **Integrated & Verified (`148 / 148` Pass)** — Expanded with V44 Geometric Series Sum & Z-Score math plus `geom_sum` & `z_score` live Python execution |

### V45 (Iterations 801–820) — DataProcessor None Guards, LSM Compaction/MESI/Tarjan, Pearson/Covariance/MinMaxNorm
- **Status**: COMPLETE (920 / 920 = 100.0%, Dev 447/447, Val 473/473, 152/152 datasets, 71/71 OK in 74.458s, 491,910.1 ms, RSS 620.1 MB).
- **Fixes & Improvements**:
  - ultron/skills/data_processor.py: Added None/blank-string guards to profile_dataset and convert_dataset (BUG-116).
  - ultron/core/universal_assistant.py: Added offline engineering guides for **LSM-Tree Compaction (Size-Tiered vs Leveled) & Write Amplification**, **Cache Coherence (MESI Protocol) & False Sharing**, and **Topological Sort & Strongly Connected Components (Tarjan/Kosaraju)**.
  - ultron/core/brain.py: Added deterministic **Pearson Correlation (
)**, **Sample Covariance (cov)**, and **Min-Max Normalization** ([0, 1]) with input validation.
  - 	ests/eval_datasets.py: Expanded to 152 / 152 (78 GSM8K, 74 HumanEval).
  - 	ests/eval_intelligence.py: Expanded to 920 / 920 (	ask-4201).
  - 	ests/test_ultron.py: Expanded to 71 / 71 OK (74.458s).
