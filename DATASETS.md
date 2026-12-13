# ULTRON Datasets & Knowledge Evaluation Log

Tracks datasets evaluated from Kaggle / public open sources for RAG, intent classification, mathematical reasoning, debugging, and coding benchmarks.

## Candidate Evaluation Policy
Every dataset must be reviewed for: license, duplicates, corruption, bias, compatibility, and measurable offline/RAG benefit before integration.

| Dataset / Source | Domain | Status | Notes |
| --- | --- | --- | --- |
| `tests/eval_intelligence.py` (Internal Dev + Held-Out Val) | 20 Intelligence Categories (40 cases) | Active | Separated Dev vs Val evaluation harness |
| Live Kaggle/HuggingFace external datasets | Programming, Reasoning, Dialogue | Pending Search | To be researched only after core architecture/recovery baselines are hardened |
