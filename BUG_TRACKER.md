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
| BUG-008 | Eval `MEM-3`/`MEM-4` | `memory.py` | Contradictory preferences and updated profile names stayed duplicated alongside stale facts | Fixed & Verified | Iter 7 |
| BUG-009 | Eval `RAG-3` | `rag.py` | `_chunk_text()` sliced code files mid-function regardless of `def`/`class`/section boundaries | Fixed & Verified | Iter 8 |
| BUG-010 | Eval `MR-3`/`MR-4`/`DB-3`/`DB-4` | `brain.py` | Missing `%` delta, `sqrt`/`^` math, and JS/Java/C++/PowerShell offline traceback rules | Fixed & Verified | Iter 9 |
| BUG-011 | Eval `CR-3`/`PL-3` | `brain.py`, `task_runner.py` | No task pronoun completion (`complete it`) and `diagnose slow pc` fell to web surf | Fixed & Verified | Iter 10 |
| BUG-012 | Eval `DM-3` | `safety.py` | `remove-item C:\Windows\System32 -recurse` bypassed regex expecting `-recurse` before path | Fixed & Verified | Iter 12 |
| BUG-013 | Eval `RR-4` | `rag.py` | Repeated RAG queries re-read and re-tokenized all chunks on every query | Fixed & Verified | Iter 12 |
| BUG-014 | Eval `ER-4`/`ER-5` | `task_runner.py` | ReAct aborted on 1 non-JSON response and didn't record tool failures to `episodic_memory` | Fixed & Verified | Iter 13 |
| BUG-015 | Eval `MR-5`/`MR-6`/`PS-4`/`PS-5`/`LR-4`/`CI-3`/`NLU-4` | `brain.py` | Missing list stats/factorial/prime/rate-math, time unit conversions, and polite open/time prefixes | Fixed & Verified | Iter 14 |
| BUG-016 | Eval `CR-4`/`MEM-5` | `memory.py`, `brain.py` | No normalized memory consolidation or topic-based subconscious forget command | Fixed & Verified | Iter 15 |
| BUG-017 | Eval `V4` Timing | `transformers_engine.py` | HF Hub HTTP retries added ~46+s latency even when MiniLM was already cached locally | Fixed & Verified | Iter 17 |
| BUG-018 | Eval `PR-5`/`ER-7` | `agent_builder.py` | Broken Python syntax written without `ast.parse`; skipped patches gave no warnings | Fixed & Verified | Iter 17 |
| BUG-019 | Eval `CR-5`/`CI-4` | `memory.py`, `brain.py` | Duplicate pending tasks allowed; conversation summary fell to web search | Fixed & Verified | Iter 18 |
| BUG-020 | Eval `LR-5`/`LR-6`/`MR-7` | `brain.py` | Fraction/unit comparisons and sequential inventory word arithmetic fell to web search | Fixed & Verified | Iter 19 |
| BUG-021 | Eval `PR-6`/`ED-4`/`ER-6`/`RR-5`/`RR-6` | `brain.py`, `rag.py`, `task_runner.py`, `web_agent.py` | Missing inline syntax check, `.py` AST file check, source-diverse RAG, ReAct episode hints, web bullet dedup | Fixed & Verified | Iter 20–24 |
| BUG-022 | Audit `mcp_client.py` / Eval `ER-8` | `mcp_client.py` | Missing MCP binary / timeout / HTTP network errors raised unhandled exceptions instead of structured RPC error dicts | Fixed & Verified | Iter 33 |
| BUG-023 | Audit `subconscious.py` / Eval `DM-5` | `memory.py`, `subconscious.py` | Subconscious `pulse()` ignored recurring unresolved error episodes (`ok=0`) | Fixed & Verified | Iter 34 |
| BUG-024 | Eval `PR-7`/`PR-8`/`ED-5` | `agent_builder.py`, `brain.py` | No Python semantic bug audit (mutable defaults, bare except, unreachable code) or `.json` line/col syntax pinpoint | Fixed & Verified | Iter 30–32 |
| BUG-025 | Eval `MR-8`/`MR-9`/`PS-6`/`PS-7`/`LR-7`/`LR-8` | `brain.py` | Missing equation solver, GCD/LCM/nCr, syllogism & boolean evaluator; `LR-8` eval check also fixed for non-web assert | Fixed & Verified | Iter 27–29 |
| BUG-026 | Audit + Eval `ED-6` | `win11_settings.py` | `terminate_process("   ")` stripped to empty string matching every non-protected process name and lacked self-PID guard | Fixed & Verified | Iter 43 |
| BUG-027 | Audit + Eval `ED-7` | `win11_settings.py` | `list_services` / `control_service` escaped only single quotes without rejecting PowerShell metacharacters (`;`, `$`, backtick, pipes) | Fixed & Verified | Iter 43 |
| BUG-028 | Audit + Eval `CT-6` | `email_skill.py` | `send_email` allowed `\r`/`\n` header injection and weak `@`-only address checks; `read_recent_emails` lacked IMAP `timeout` | Fixed & Verified | Iter 44 |
| BUG-029 | Audit + Eval `CI-6` | `voice.py` | `_clean_for_speech` mangled `[Label](https://...)` markdown links, left 32–64 hex checksums, pipes `\|`, and `->` arrows | Fixed & Verified | Iter 44 |
| BUG-030 | Audit + Eval `MR-10`/`MR-11`/`PS-8`/`PR-9` | `brain.py`, `task_runner.py` | ReAct lacked `audit_code` tool; multi-item purchase, ratio split, and rectangle/circle/triangle/square geometry fell to web search | Fixed & Verified | Iter 45–48 |
| BUG-031 | Audit + Eval `ED-8` | `app_verifier.py` | `verify_app("   ")` and `find_running_processes("")` matched all installed apps and running processes; hardcoded `C:\` disk check | Fixed & Verified | Iter 58 |
| BUG-032 | Audit + Eval `CT-7`/`WA-8` | `launcher.py` | `resolve_target` permitted arbitrary `ms-*:` protocol handlers (e.g. `ms-msdt:`); non-Edge `open_target` skipped `validate_url` SSRF check (and unpacked 2 instead of 3 tuple values in initial patch) | Fixed & Verified | Iter 59, 67 |
| BUG-033 | Audit + Eval `DA-8` | `data_processor.py` | Windows Latin-1 CSVs raised `UnicodeDecodeError`; float64 `NaN` values leaked into `numeric_summary` and `sample_rows` breaking strict JSON serialization | Fixed & Verified | Iter 60, 67 |
| BUG-034 | Audit + Eval `PR-11` | `butler.py` | `chat_with_context` compared `[:1200]`-truncated history against full prompt text, duplicating >1200-char user prompts in LLM `messages` | Fixed & Verified | Iter 61 |
| BUG-035 | Eval `CR-8`/`MR-12..13`/`PS-9`/`LR-10`/`DB-9..10` | `memory.py`, `brain.py` | `remember my <key> is <val>` notes did not update subconscious beliefs; missing % change, compound interest, number base conversion, sequence induction, and `IndexError`/TypeScript diagnostics | Fixed & Verified | Iter 62–65 |
| BUG-036 | Audit + Eval `CI-8` | `ui/app.py` | `_render_markdown_html` mangled Markdown `[Label](https://...)` links instead of rendering clean clickable `<a>` tags; hardcoded `C:\` in HUD telemetry | Fixed & Verified | Iter 73 |
| BUG-037 | Audit + Eval `ED-9`/`ER-11` | `audio_devices.py` | `get_system_volume` raised `ValueError` on `NaN`/non-numeric COM strings; `play_wav_to_device` & `record_wav_from_device` crashed on invalid WAV headers or `0s` duration | Fixed & Verified | Iter 74 |
| BUG-038 | Audit + Eval `WA-9` | `edge_browser.py` | `list_edge_tabs_cdp` didn't validate port `1..65535`; `read_edge_history` missed `Default/History` when pointing to `User Data` root | Fixed & Verified | Iter 75 |
| BUG-039 | Audit + Eval `CT-8` | `llm_providers.py` | `_call_openai` crashed `AttributeError` when `content` was `None`; `_call_gemini` sent API key in URL query params instead of `x-goog-api-key` header; missing HTTP/HTTPS base URL scheme validation | Fixed & Verified | Iter 76 |
| BUG-040 | Eval `LR-11`/`PR-12`/`DM-8`/`PS-10`/`MR-14`/`GK-7`/`NLU-9` | `brain.py`, `agent_builder.py`, `safety.py` | `_extrapolate_sequence` fitted trivial 1-point cubic to 4-term geometric series (`2,6,18,54 -> 130` instead of `162`); missing `eval`/`exec`/`shell=True`/swallowed-`pass` AST checks, quoted-path & `-EncodedCommand` safety guards, stdev/min/max/range, hypot/distance, modulo/speed, leap-year & polite stat prefixes | Fixed & Verified | Iter 76–80 |
