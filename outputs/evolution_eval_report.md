# ULTRON Evolution Evaluation Report
- **Timestamp**: `2026-12-25T16:23:45.835791+00:00`
- **Score**: **`10/10`** (`100.0%`)
- **Total Latency**: `563.37 ms`
- **Auto-deploy**: `False` (never deploys untested changes automatically)

| Domain | Case | Status | Latency (ms) | Detail |
| --- | --- | --- | ---: | --- |
| `memory_retrieval` | `kg_traversal_and_subgraph` | **PASS** | 230.04 | path_len=2 |
| `logical_reasoning` | `self_contradiction_guard` | **PASS** | 0.39 | flags=['contradiction_detected'] |
| `mathematics` | `inline_math_verifier` | **PASS** | 0.51 | bad_errs=[{'expression': '12 * 12', 'claimed': '150', 'actual': '144'}] |
| `context_understanding` | `multi_capability_routing` | **PASS** | 3.35 | d1=research, d1_spec=['research', 'coding'], d2_perm=True |
| `planning` | `dag_order_risk_and_retry` | **PASS** | 0.72 | steps=5, confirm=['s4'], adapt=retry |
| `tool_usage` | `idempotency_and_approval_gate` | **PASS** | 73.33 | dup=True, blocked=True |
| `research` | `conflict_and_academic_tiers` | **PASS** | 0.22 | conflicts=1, a1=preprint, a2=peer_reviewed |
| `general_knowledge` | `kg_contradiction_preservation` | **PASS** | 120.45 | open_conflicts=1 |
| `programming` | `confidence_calibration` | **PASS** | 0.02 | tiers=(verified, uncertain, unknown) |
| `error_recovery` | `cross_device_auth_and_bind_guard` | **PASS** | 43.13 | scope_ok=True, pub_blocked=True |
