# ULTRON Bug Tracker

| ID | Discovered | Module | Root Cause | Status | Fix Iteration |
| --- | --- | --- | --- | --- | --- |
| BUG-001 | Baseline Audit | `transformers_engine.py` | Embedding model reloaded per `TransformersEngine` instance (`5-8s`, RAM spike) | Fixed & Verified | Iter 1 |
| BUG-002 | Eval `PR-2` | `rag.py` | `INDEXABLE_EXTENSIONS` omits `.c`, `.cpp`, `.h`, `.hpp`, `.java`, `.cs`, `.go`, `.rs` | Fixed & Verified | Iter 1 |
| BUG-003 | Eval `ER-2` | `memory.py` | No `episodic_memory` persistence for error signatures & verified fixes | Fixed & Verified | Iter 2 |
| BUG-004 | Eval `DB-1` | `brain.py` | Offline Python/Node error tracebacks sent to web search without local root-cause diagnosis | Fixed & Verified | Iter 2 |
| BUG-005 | Eval `MR-2`/`PS-1` | `brain.py` | Math engine misses compound `% of`, `% off`, and unit conversions | Fixed & Verified | Iter 3 |
| BUG-006 | Eval `CT-1`/`CT-2`/`CI-2`/`NLU-2` | `brain.py` | Contradictory chains run unflagged; incomplete commands fall to web; `could you please` prefix misses reminder regex | Fixed & Verified | Iter 4 |
| BUG-007 | Eval `CR-2`/`PL-2` | `brain.py`, `task_runner.py` | Volume/brightness follow-ups (`make it louder`) unsupported; `network status` missing in deterministic planner | Fixed & Verified | Iter 5 |
