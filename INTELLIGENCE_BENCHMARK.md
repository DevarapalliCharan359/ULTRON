# ULTRON Intelligence Benchmark History

Evaluated with `tests/eval_intelligence.py` across 20 categories (40 total cases: 20 Dev + 20 Independent Validation).

| Snapshot | Date | Dev Passed | Val Passed | Total Score | Latency (ms) | Peak RSS (MB) | Notes |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **Iteration 0 (Baseline)** | 2026-12-13 | 17 / 20 (85.0%) | 12 / 20 (60.0%) | **29 / 40 (72.5%)** | 35,375.3 | 470.1 | Cold MiniLM reload per instance; 11 category gaps |
| **Iteration 1** | 2026-12-13 | 17 / 20 (85.0%) | 13 / 20 (65.0%) | **30 / 40 (75.0%)** | 36,710.0 | 568.0 | Process-wide MiniLM cache (`RR-2` 5.2s → 0.35s) + Polyglot RAG (`PR-2` PASS) |
| **Iterations 2–5** | 2026-12-13 | **20 / 20 (100.0%)** | **20 / 20 (100.0%)** | **40 / 40 (100.0%)** | 37,465.5 | 567.0 | All 20 Dev + 20 Val baseline benchmark cases passing |
| **Iteration 6 (V2 Baseline)** | 2026-12-13 | 24 / 29 (82.8%) | 27 / 31 (87.1%) | **51 / 60 (85.0%)** | 55,365.1 | 565.1 | Expanded +20 harder cases (MEM, RAG, MR, DB, CR, PL); exposed 9 gaps |
| **Iterations 7–10** | 2026-12-13 | **29 / 29 (100.0%)** | **31 / 31 (100.0%)** | **60 / 60 (100.0%)** | 51,196.2 | 565.4 | Resolved all 9 V2 gaps across Dev + Held-Out Validation |
| **Iteration 11 (V3 Baseline)** | 2026-12-13 | 31 / 38 (81.6%) | 36 / 42 (85.7%) | **67 / 80 (83.8%)** | 64,314.6 | 569.9 | Expanded +20 harder cases (ReAct, stats, safety, RAG cache, memory dedup) |
| **Iterations 12–15** | 2026-12-13 | **38 / 38 (100.0%)** | **42 / 42 (100.0%)** | **80 / 80 (100.0%)** | **53,329.9** | 566.5 | All 80 V3 cases pass; 11s faster via RAG corpus cache |
| **Iteration 16 (V4 Baseline)** | 2026-12-13 | 45 / 50 (90.0%) | 45 / 50 (90.0%) | **90 / 100 (90.0%)** | 119,961.6 | 572.3 | Expanded +20 harder V4 cases (100 total); exposed HF Hub stall + 10 gaps |
| **Iterations 17–25** | 2026-12-13 | **50 / 50 (100.0%)** | **50 / 50 (100.0%)** | **100 / 100 (100.0%)** | **58,178.0** | 565.1 | **100 / 100 V4 Pass** + **2.1x faster** via cache-first HF loading |
| **Iteration 26 (V5 Baseline)** | 2026-12-13 | 53 / 58 (91.4%) | 58 / 62 (93.5%) | **111 / 120 (92.5%)** | 83,260.2 | 564.3 | Expanded +20 harder V5 cases (120 total: algebra, syllogisms, static audit, MCP, JSON, pulse) |
| **Iterations 27–40** | 2026-12-13 | **58 / 58 (100.0%)** | **62 / 62 (100.0%)** | **120 / 120 (100.0%)** | 84,004.5 | **559.0** | **120 / 120 V5 Pass** across all 20 Dev + Held-Out Val categories |
| **Iteration 42 (V6 Baseline)** | 2026-12-13 | 64 / 68 (94.1%) | 68 / 72 (94.4%) | **132 / 140 (94.3%)** | 89,131.7 | 566.2 | Expanded +20 V6 cases (140 total: security/injection, speech, multi-item math, ratio, geometry, AST tool) |
| **Iterations 43–55** | 2026-12-13 | **68 / 68 (100.0%)** | **72 / 72 (100.0%)** | **140 / 140 (100.0%)** | 94,132.6 | 561.4 | **140 / 140 V6 Pass** + **33 / 33 OK** unit suite; closed all 8 V6 security/math/speech/tool gaps |
| **Iteration 57 (V7 Baseline)** | 2026-12-13 | 71 / 77 (92.2%) | 76 / 83 (91.6%) | **147 / 160 (91.9%)** | 116,377.3 | 571.7 | Expanded +20 V7 cases (160 total: URI/SSRF, Latin-1/NaN JSON, dedup, base conv, sequences, TS/IndexError) |
| **Iterations 58–70** | 2026-12-13 | **77 / 77 (100.0%)** | **83 / 83 (100.0%)** | **160 / 160 (100.0%)** | 111,105.2 | 565.7 | **160 / 160 V7 Pass** + **34 / 34 OK** unit suite; 5.3s faster than V7 baseline despite +0 extra RSS |
| **Iteration 72 (V8 Baseline)** | 2026-12-13 | 79 / 88 (89.8%) | 86 / 92 (93.5%) | **165 / 180 (91.7%)** | 123,161.2 | 584.6 | Expanded +20 V8 cases (180 total: UI links, audio NaN/WAV, Edge ports, Gemini header auth, AST security, seq, stats, safety) |
| **Iterations 73–85** | 2026-12-13 | **88 / 88 (100.0%)** | **92 / 92 (100.0%)** | **180 / 180 (100.0%)** | **112,592.2** | 576.2 | **180 / 180 V8 Pass** + **35 / 35 OK** unit suite; **10.6s faster** than V8 baseline with lower RSS |
| **Iteration 87 (V9 Baseline)** | 2026-12-13 | 90 / 98 (91.8%) | 96 / 102 (94.1%) | **186 / 200 (93.0%)** | 114,766.0 | 587.9 | Expanded +20 V9 cases (200 Milestone: winget, MCP null, TF empty, SSRF redirect, DOCX XXE, slopes, dates, bool compare) |
| **Iterations 88–100** | 2026-12-13 | **98 / 98 (100.0%)** | **102 / 102 (100.0%)** | **200 / 200 (100.0%)** | **106,815.9** | 575.9 | **200 / 200 V9 Milestone Pass** + **36 / 36 OK** unit suite (7.95s faster & lower RSS than V9 baseline) |
| **Iteration 103 (V10 Baseline)** | 2026-12-13 | 103 / 107 (96.3%) | 110 / 113 (97.3%) | **213 / 220 (96.8%)** | 115,277.5 | 584.3 | Expanded +20 V10 cases + `eval_datasets.py` (`16/16`); surfaced ReAct failure status, missing tools, 3D volume & unit pricing |
| **Iterations 104–120** | 2026-12-13 | **107 / 107 (100.0%)** | **113 / 113 (100.0%)** | **220 / 220 (100.0%)** | **113,760.0** | 589.1 | **220 / 220 V10 Pass** + **37 / 37 OK** unit suite + **`16 / 16` Dataset Suite** |
| **Iteration 122 (V11 Baseline)** | 2026-12-13 | 110 / 116 (94.8%) | 120 / 124 (96.8%) | **230 / 240 (95.8%)** | 130,093.6 | 592.3 | Expanded +20 V11 cases + HumanEval execution (notes dedup, focus_window, dl overwrite, B64/SHA256, sets) |
| **Iterations 123–140** | 2026-12-13 | **116 / 116 (100.0%)** | **124 / 124 (100.0%)** | **240 / 240 (100.0%)** | **124,707.5** | 589.6 | **240 / 240 V11 Pass** + **38 / 38 OK** unit suite + **`16 / 16` Dataset Suite** (5.4s faster vs V11 baseline) |
| **Iteration 142 (V12 Baseline)** | 2026-12-13 | 119 / 125 (95.2%) | 130 / 135 (96.3%) | **249 / 260 (95.8%)** | 138,530.4 | 591.6 | Expanded +20 V12 cases + Datasets (`20/20`); surfaced schedule overflow/upsert, SettingsDialog dead model, wake backoff, Fib/det/bitwise/discriminant/HTTP/UUID/URL/IntegrityError |
| **Iterations 143–160** | 2026-12-13 | **125 / 125 (100.0%)** | **135 / 135 (100.0%)** | **260 / 260 (100.0%)** | 174,123.2 | **494.5** | **260 / 260 V12 Pass** + **39 / 39 OK** unit suite + **`20 / 20` Dataset Suite** (-97 MB RSS vs V12 baseline) |
| **Iteration 162 (V13 Baseline)** | 2026-12-14 | 126 / 135 (93.3%) | 133 / 145 (91.7%) | **259 / 280 (92.5%)** | 134,595.4 | 595.4 | Expanded +20 V13 cases + Datasets (`24/24`); surfaced Gemini vision query-key leak, stream priority bypass & empty fallback, CDP port bounds, Butler close/drive, UI shutdown, linear system, CIDR, Roman, Cron, Regex, Set ops |
| **Iterations 163–180** | 2026-12-14 | **135 / 135 (100.0%)** | **145 / 145 (100.0%)** | **280 / 280 (100.0%)** | **133,202.6** | 594.1 | **280 / 280 V13 Pass** + **40 / 40 OK (`160.665s`)** + **`24 / 24` Dataset Suite** (-40.9s faster vs V12 run) |
| **Iteration 182 (V14 Baseline)** | 2026-12-14 | 138 / 145 (95.2%) | 143 / 155 (92.3%) | **281 / 300 (93.7%)** | 143,494.9 | 595.4 | Expanded +20 V14 Milestone cases + Datasets (`28/28`); surfaced AgentBuilder missing/empty patch overwrite, CLI shutdown leak, `pickle` AST gap, multi-frame traceback locator, prime/sum/dot/transpose/word/port/caesar/JWT/case/JSON tools |
| **Iterations 183–200 (200 Milestone)** | 2026-12-14 | **145 / 145 (100.0%)** | **155 / 155 (100.0%)** | **300 / 300 (100.0%)** | **122,232.9** | 593.9 | **300 / 300 V14 Milestone Pass** + **41 / 41 OK** + **`28 / 28` Dataset Suite** (-21.3s faster vs V14 baseline, -11.0s faster vs V13 despite +20 cases) |
| **Iteration 202 (V15 Baseline)** | 2026-12-14 | 146 / 155 (94.2%) | 151 / 165 (91.5%) | **297 / 320 (92.8%)** | 302,396.1 | 333.8 | Expanded +20 V15 cases + Datasets (`32/32`); surfaced subconscious `sk-`/`task-` & feed forget bugs, email `[-0:]` dump bug, 0-byte WAV whisper load stall, scalar JSON, `F:` pulse drive, matmul/margin/popcount/Kelvin/b64url/SHA512/implies/IPv6/rev/query |
| **Iterations 203–220** | 2026-12-14 | **155 / 155 (100.0%)** | **165 / 165 (100.0%)** | **320 / 320 (100.0%)** | **179,112.1** | 586.9 | **320 / 320 V15 Pass** + **42 / 42 OK (`201.708s`)** + **`32 / 32` Dataset Suite** (**123.3s faster** vs V15 baseline via pre-load WAV size guard) |
| **Iteration 222 (V16 Baseline)** | 2026-12-14 | 156 / 165 (94.5%) | 160 / 175 (91.4%) | **316 / 340 (92.9%)** | 218,434.2 | 384.0 | Expanded +20 V16 cases + Datasets (`36/36`); surfaced blank `resolve_target("")` cwd leak, `search-ms`/`shell`/`javascript` URI gaps, winget mid-flag injection, `mcp_client` non-dict crash, PS1/Python template injection, `CR-17` audit name, triangular/divisors/Hamming/percentile/chmod/EOFError/MD5/HMAC/epoch/headers/text-bin/SemVer |
| **Iterations 223–240** | 2026-12-14 | **165 / 165 (100.0%)** | **175 / 175 (100.0%)** | **340 / 340 (100.0%)** | **195,236.5** | 594.0 | **340 / 340 V16 Pass** + **43 / 43 OK (`236.238s`)** + **`36 / 36` Dataset Suite** (**23.2s faster** vs V16 baseline) |
| **Iteration 242 (V17 Baseline)** | 2026-12-14 | 166 / 175 (94.9%) | 170 / 185 (91.9%) | **336 / 360 (93.3%)** | 337,389.5 | 356.3 | Expanded +20 V17 cases + Datasets (`40/40`); surfaced `win11_settings` blank power plan / SSID injection / screenshot collision, `audio_devices` blank query & unbounded rec, `app_verifier` `limit=0` & missing `drive` key, `task_runner` open_app safety bypass / secret return / out-of-bounds report path, arithmetic/geometric series, cone/pyramid volume, MAD, MIME, ASCII, mod congruence, acronym, regex escape, `AssertionError` |
| **Iterations 243–260** | 2026-12-14 | **175 / 175 (100.0%)** | **185 / 185 (100.0%)** | **360 / 360 (100.0%)** | **179,154.9** | 593.7 | **360 / 360 V17 Pass** + **44 / 44 OK (`211.271s`)** + **`40 / 40` Dataset Suite** (**158.2s faster** vs V17 baseline; fixed `CR-15` personal underscore recall & `web_search` `TimeoutError` resilience) |

## Iteration 0 Category Breakdown
- **Passed (Dev & Val)**: `general_knowledge`, `logical_reasoning`, `decision_making`, `error_detection`, `multi_step_instruction`, `windows_automation`, `research_retrieval`, `data_analysis`, `creative_thinking`, `real_world_task_execution`.
- **Partial / Failing Cases**:
  - `CT-1` (`critical_thinking` dev): Failed to flag contradictory `turn on dark mode and then turn off dark mode`.
  - `CT-2` (`critical_thinking` val): Failed to detect incomplete `"send email"` (fell to web surf).
  - `MR-2` (`mathematical_reasoning` val): Failed `"20% off 150"` and `"convert 10 km to miles"`.
  - `PR-2` (`programming` val): `RAGEngine` scanned `0` `.cpp`/`.java` files.
  - `DB-1` (`debugging` dev): Offline `ModuleNotFoundError` traceback fell to web surf.
  - `NLU-2` (`natural_language_understanding` val): `"could you please remind me in 15 mins to review PR"` returned `None`.
  - `CR-2` (`context_retention` val): `"make it louder"` after `"set volume to 40%"` fell to web surf.
  - `CI-2` (`conversational_intelligence` val): Underspecified `"set volume"` fell to web surf.
  - `PL-2` (`planning` val): `"check network status"` in deterministic planner mapped to `web_surf_qa` instead of `network_status`.
  - `PS-1` (`problem_solving` dev): `"What is (25 * 4) + 15% of 200?"` fell to web surf.
  - `ER-2` (`error_recovery` val): Missing episodic error-to-solution API in `ButlerMemory`.
