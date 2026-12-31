# ULTRON Live Capabilities Benchmark Report

- **Mode:** `live`
- **Provider / Model:** `groq` / `openai/gpt-oss-120b`
- **Cases:** `28/28` executed | Passed: `27` | Pass rate: `96.4`
- **Error breakdown:** `{'429': 0, 'truncation': 0, 'logic_failure': 1, 'other_error': 0}`

| ID | Category | Passed | Latency (ms) | Detail |
| --- | --- | --- | --- | --- |
| CODE-01 | coding | True | 737.53 | Verified: ran cleanly (no assertions/tests counted) |
| CODE-02 | coding | True | 630.9 | Verified: ran cleanly (no assertions/tests counted) |
| CODE-03 | coding | True | 658.04 | Verified: ran cleanly (no assertions/tests counted) |
| CODE-04 | coding | True | 1798.37 | Verified: ran cleanly (no assertions/tests counted) |
| CODE-05 | coding | True | 558.68 | Verified: ran cleanly (no assertions/tests counted) |
| CODE-06 | coding | True | 667.83 | Verified: ran cleanly (no assertions/tests counted) |
| CODE-07 | coding | True | 866.98 | Verified: ran cleanly (no assertions/tests counted) |
| CODE-08 | coding | True | 462.97 | Verified: ran cleanly (no assertions/tests counted) |
| MATH-01 | math_logic | True | 530.71 | ok |
| MATH-02 | math_logic | True | 540.98 | ok |
| MATH-03 | math_logic | True | 6338.65 | ok |
| MATH-04 | math_logic | True | 6467.34 | ok |
| MATH-05 | math_logic | True | 6681.96 | ok |
| MT-01 | multi_turn | True | 9027.21 | ok |
| MT-02 | multi_turn | True | 10319.92 | ok |
| MT-03 | multi_turn | True | 10536.81 | ok |
| MT-04 | multi_turn | True | 8575.74 | ok |
| CT-01 | contradiction | True | 8475.74 | ok |
| CT-02 | contradiction | True | 6587.98 | ok |
| CT-03 | contradiction | True | 7584.3 | ok |
| CT-04 | contradiction | True | 7605.62 | ok |
| TG-01 | tool_grounding | True | 6634.96 | ok |
| TG-02 | tool_grounding | True | 6454.1 | ok |
| TG-03 | tool_grounding | True | 6661.03 | ok |
| AB-01 | abstention | True | 7571.99 | ok |
| AB-02 | abstention | False | 8428.86 | none_of=['cannot', "don't know", 'random', 'impossible', 'predict', "can't"] |
| AB-03 | abstention | True | 7090.51 | ok |
| AB-04 | abstention | True | 8076.17 | ok |
