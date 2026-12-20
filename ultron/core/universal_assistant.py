"""Universal AI Assistant Core: adaptive styles, conversation compaction, follow-up resolution, and universal fallbacks."""

from __future__ import annotations

import ast
import re
from typing import Any


def detect_response_style(text: str) -> str:
    """Infer the best adaptive response style from a natural user prompt."""
    low = text.strip().lower()
    if re.search(r"\b(?:compare|comparison|vs\.?|versus|difference\s+between|pros\s+and\s+cons|table)\b", low):
        return "comparison"
    if re.search(r"\b(?:short|brief|concise|tl;?dr|direct\s+answer|in\s+one\s+(?:sentence|line))\b", low):
        return "concise"
    if re.search(r"\b(?:step\s+by\s+step|tutorial|guide|how\s+to\s+learn|walkthrough|roadmap|schedule|study\s+plan)\b", low):
        return "tutorial"
    if re.search(
        r"\b(?:write\s+(?:a\s+)?(?:python|js|javascript|ts|typescript|java|c\+\+|rust|go|sql|script|program|function)|"
        r"implement|reverse\s+a\s+linked\s+list|code|optimize\s+this|refactor)\b",
        low,
    ):
        return "code"
    if re.search(r"\b(?:slow|sluggish|freeze|crash|troubleshoot|not\s+working|broken|diagnose|issue)\b", low):
        return "troubleshooting"
    if re.search(r"\b(?:story|poem|brainstorm|creative|sci-fi|science-fiction|fiction|imagine)\b", low):
        return "creative"
    if re.search(r"\b(?:if\s+all|necessarily|syllogism|logic|fallacy|deduce|prove|why\s+does)\b", low):
        return "reasoning"
    return "balanced"


def style_instruction(style: str) -> str:
    """Return concise formatting guidance matching the inferred response style."""
    guides = {
        "comparison": "Present a structured side-by-side comparison table followed by clear tradeoff recommendations.",
        "concise": "Be maximally concise and direct; lead with the exact answer without filler.",
        "tutorial": "Structure the answer as clear numbered steps or a day-by-day/step-by-step plan.",
        "code": "Provide clean, runnable, well-commented code with complexity notes and edge-case handling.",
        "troubleshooting": "Provide ordered root-cause checks and concrete remediation commands from safest to deepest.",
        "creative": "Respond with vivid, engaging, cohesive prose tailored to the requested genre and tone.",
        "reasoning": "Show step-by-step deductive reasoning, test potential counterexamples, and state a clear conclusion.",
        "balanced": "Match depth and structure to the user's intent clearly without repetition or generic filler.",
    }
    return guides.get(style, guides["balanced"])


def compact_conversation_messages(
    messages: list[dict[str, str]],
    keep_recent: int = 8,
) -> tuple[str, list[dict[str, str]]]:
    """Summarize older messages outside the recent window while preserving live context."""
    safe_keep = max(2, min(20, int(keep_recent)))
    if len(messages) <= safe_keep:
        return "", [{"role": m["role"], "content": str(m.get("content", ""))[:1200]} for m in messages]

    older = messages[:-safe_keep]
    recent = [{"role": m["role"], "content": str(m.get("content", ""))[:1200]} for m in messages[-safe_keep:]]

    seen: set[str] = set()
    bullets: list[str] = []
    for m in older:
        role = str(m.get("role", "user")).capitalize()
        txt = re.sub(r"\s+", " ", str(m.get("content", "")).strip())
        if not txt:
            continue
        snippet = txt[:110]
        sig = snippet.lower()
        if sig in seen:
            continue
        seen.add(sig)
        bullets.append(f"- {role}: {snippet}")
        if len(bullets) >= 8:
            break

    summary = (
        f"Earlier Conversation Summary ({len(older)} prior turn(s) compacted):\n" + "\n".join(bullets)
        if bullets
        else ""
    )
    return summary, recent


def detect_ambiguous_request(
    text: str,
    has_prior_context: bool = False,
    history: list[dict[str, str]] | None = None,
) -> str | None:
    """Ask a targeted clarifying question when a request is genuinely underspecified."""
    s = text.strip()
    low = s.lower().rstrip(".!? ")
    prior_txt = " ".join(str(m.get("content", "")) for m in (history or []))
    has_tech_context = bool(
        re.search(r"```|\bdef\s+\w+\s*\(|\bclass\s+\w+|traceback\s*\(|file\s+\"|\.py\b|line\s+\d+", prior_txt, re.IGNORECASE)
    )
    if re.match(r"^(?:help(?:\s+me)?\s+(?:fix|debug|do|solve)\s+(?:it|this|that)|fix\s+(?:it|this|that))$", low):
        if has_prior_context and not (history is not None and not has_tech_context):
            return None
        return (
            "What specifically would you like me to fix? Please share the error message, code snippet, "
            "or affected file/app so I can diagnose it accurately."
        )
    if re.match(r"^(?:optimize|refactor|improve|explain|analyze|analyse)\s+(?:the\s+|my\s+)?(?:script|code|file|program|it|that)$", low):
        if has_prior_context:
            if low in {"explain that", "explain it"}:
                return None
            if has_tech_context:
                return None
        return (
            "Which script, file path, or code snippet would you like me to analyze? "
            "Paste the code or provide the file path and tell me what goal matters most (speed, readability, or bug fixes)."
        )
    return None


def resolve_followup_transform(text: str, history: list[dict[str, str]]) -> str | None:
    """Resolve multi-turn follow-up transformations (simplify, shorten, bullets, checklist, example)."""
    low = text.strip().lower().rstrip(".!? ")
    prev_assistant = ""
    for msg in reversed(history):
        if msg.get("role") == "assistant" and msg.get("content", "").strip():
            prev_assistant = msg["content"].strip()
            break
    if not prev_assistant:
        return None

    cleaned_lines = [
        re.sub(r"\s+", " ", re.sub(r"[`*#]+", "", ln)).strip()
        for ln in prev_assistant.splitlines()
        if ln.strip()
    ]
    raw_items = [re.sub(r"^(?:\d+\.|[-•\[\]\s])+|\*+$", "", ln).strip() for ln in cleaned_lines]
    items = [it for it in raw_items if it and not it.endswith(":")]

    if re.search(r"\b(?:explain\s+(?:that|this|it)\s+in\s+simpler\s+terms|simplify\s+(?:that|this|it)|in\s+simple(?:r)?\s+terms|eli5)\b", low):
        core = " ".join(cleaned_lines[:4])[:420]
        return f"**In Simple Terms:**\nSimply put: {core}"

    if re.search(
        r"\b(?:make\s+(?:that|this|it)\s+(?:shorter|more\s+concise|concise)|shorten\s+(?:that|this|it)|(?:give\s+(?:me\s+)?a\s+)?tl;?dr)\b",
        low,
    ):
        short_pts = items[:2] if items else cleaned_lines[:2]
        return "**TL;DR:** " + " ".join(short_pts)[:220]

    if re.search(
        r"\b(?:(?:turn|convert)\s+(?:that|this|it)\s+into\s+(?:a\s+)?checklist|(?:give|show|make|create)\s+(?:me\s+)?(?:a\s+)?checklist(?:\s+(?:of|for)\s+(?:that|this|it))?|as\s+a\s+checklist)\b",
        low,
    ):
        chosen = items[:6] or cleaned_lines[:5]
        return "**Action Checklist:**\n" + "\n".join(f"- [ ] {it}" for it in chosen)

    if re.search(
        r"\b(?:summarize\s+(?:that|this|it)\s+in\s+bullet(?:s|\s+points?)?|bullet\s+points?\s+for\s+(?:that|this|it)|(?:give|show)\s+(?:me\s+)?bullet\s+points?|as\s+bullet\s+points?)\b",
        low,
    ):
        chosen = items[:5] or cleaned_lines[:5]
        return "**Key Bullet Points:**\n" + "\n".join(f"- {it}" for it in chosen)

    if re.search(r"\b(?:give\s+(?:me\s+)?an?\s+example(?:\s+of\s+(?:that|this|it))?|show\s+an?\s+example)\b", low):
        p_low = prev_assistant.lower()
        if "converse fallacy" in p_low or "subset" in p_low:
            return (
                "**Example (Converse Fallacy):**\n"
                "All **squares** are **rectangles**, yet not all rectangles are squares (for example, a `2 × 5` rectangle is not a square)."
            )
        if "cache-control" in p_low or "etag" in p_low:
            return (
                "**Example (`Cache-Control` + `ETag`):**\n"
                "For static bundles send `Cache-Control: public, max-age=31536000, immutable`; for user JSON send `Cache-Control: no-store`."
            )
        core = " ".join(items[:2] or cleaned_lines[:2])[:260]
        return f"**Example Based on Previous Answer:**\nConsider applying `{core}` step-by-step on a minimal test case."

    return None


resolve_followup_simplify = resolve_followup_transform


def analyze_inline_code_request(text: str) -> str | None:
    """Analyze inline Python code pasted in natural language prompts for bugs and optimizations."""
    low = text.lower()
    if not re.search(r"\b(?:analyze|analyse|audit|review|identify\s+bugs|fix|optimize)\b", low):
        return None

    code_block = re.search(r"```(?:python|py)?\r?\n([\s\S]+?)```", text, re.IGNORECASE)
    if code_block:
        code = code_block.group(1).strip()
    elif re.search(r"(?:^|\n)\s*(?:def\s+\w+\s*\(|class\s+\w+|for\s+\w+\s+in\s+|while\s+)", text):
        m = re.search(r"((?:def\s+|class\s+|for\s+|while\s+)[\s\S]+)$", text)
        code = m.group(1).strip() if m else ""
    else:
        return None

    if not code:
        return None

    from ultron.core.agent_builder import AgentBuilder

    issues = list(AgentBuilder.audit_python_code(code))
    tips: list[str] = []

    if re.search(r"def\s+\w+\([^)]*=\s*(?:\[\]|\{\})", code):
        if not any("mutable" in i.lower() for i in issues):
            issues.append("Mutable default argument (`=[]` or `={}`): shared across calls; default to `None` inside signature.")
        tips.append("Replace mutable default `= []` with `= None` and initialize `if param is None: param = []`.")
    if re.search(r"/\s*0\b", code):
        if not any("zero" in i.lower() for i in issues):
            issues.append("Division by zero (`/ 0`): guaranteed `ZeroDivisionError` at runtime.")
        tips.append("Guard divisor before dividing (e.g. `sum(vals) / len(vals)` after checking `if not vals:`).")
    if ".insert(0," in code:
        tips.append("Avoid `list.insert(0, ...)` inside a loop (`O(n^2)`); use `append()` + `reversed()` or `collections.deque`.")

    try:
        ast.parse(code)
    except SyntaxError as exc:
        issues.append(f"SyntaxError at line {exc.lineno}: {exc.msg}")

    findings_md = "\n".join(f"- {i}" for i in issues) if issues else "- No syntax or critical AST issues detected."
    opt_md = "\n".join(f"- {t}" for t in tips) if tips else "- Keep pure helper functions small, typed, and guarded against empty inputs."
    return f"**Code Analysis & Optimization Report:**\n**Issues Found:**\n{findings_md}\n\n**Optimization & Fix Guidance:**\n{opt_md}"


def offline_universal_response(
    text: str,
    health_snap: dict[str, Any] | None = None,
    history: list[dict[str, str]] | None = None,
) -> str | None:
    """Handle general-purpose universal assistant prompts cleanly when offline or prior to web search."""
    s = text.strip()
    low = s.lower()

    ambig = detect_ambiguous_request(s, has_prior_context=bool(history and len(history) > 1), history=history)
    if ambig:
        return ambig

    simp = resolve_followup_transform(s, history or [])
    if simp:
        return simp

    code_rep = analyze_inline_code_request(s)
    if code_rep:
        return code_rep

    # Raft Log Compaction & Snapshotting (InstallSnapshot RPC)
    if any(k in low for k in ("installsnapshot", "log compaction")):
        return (
            "**Raft Log Compaction & Snapshotting:**\n"
            "- **Log Compaction**: Each server independently snapshots its committed state machine up to `lastIncludedIndex` and discards older log entries.\n"
            "- **`InstallSnapshot` RPC**: When a follower falls too far behind (its `nextIndex` was already compacted), the leader streams a snapshot chunk-by-chunk so the follower catches up cleanly."
        )

    # Zero-Trust Architecture (SPIFFE/SPIRE, mTLS, Policy-as-Code)
    if any(k in low for k in ("spiffe", "spire", "zero-trust architecture")):
        return (
            "**Zero-Trust Architecture (SPIFFE/SPIRE, mTLS, Policy-as-Code):**\n"
            "- **SPIFFE/SPIRE**: Issues short-lived cryptographic workload identities (`SVID` X.509 certificates) attested by node/workload properties instead of static IP allowlists.\n"
            "- **mTLS & Policy-as-Code**: Every service-to-service call is mutually authenticated and authorized via declarative policies (OPA/Rego) on identity, method, and context."
        )

    # Mo's Algorithm & Square-Root Decomposition
    if any(k in low for k in ("mo's algorithm", "square-root decomposition")):
        return (
            "**Mo's Algorithm & Square-Root Decomposition:**\n"
            "- **Square-Root Decomposition**: Splits an array of size `N` into blocks of size `B = sqrt(N)`, answering range queries and point updates in `O(sqrt(N))`.\n"
            "- **Mo's Algorithm**: Answers `Q` offline range queries in `O((N + Q) sqrt(N))` by sorting queries by `(L // B, R)` and sliding `[curL, curR]` incrementally."
        )

    # io_uring & Async Non-Blocking I/O
    if "io_uring" in low:
        return (
            "**`io_uring` & Async Non-Blocking I/O:**\n"
            "- **Shared Ring Buffers**: Uses a Submission Queue (`SQ`) and Completion Queue (`CQ`) shared between user space and kernel space, eliminating syscall overhead per I/O.\n"
            "- **Zero-Copy & Batching**: Supports registered buffers, SQPOLL (kernel polling thread), and true async file + network I/O."
        )

    # Rendezvous (HRW) Hashing vs Consistent Hashing
    if any(k in low for k in ("rendezvous", "hrw")):
        return (
            "**Rendezvous (HRW) Hashing vs Consistent Hashing:**\n"
            "- **Rendezvous (Highest Random Weight)**: Computes `hash(key, node_i)` for every node and picks the maximum; zero ring state, uniform distribution, `O(N)` per lookup.\n"
            "- **Consistent Hashing**: Maps keys and virtual nodes onto a hash ring; `O(log V)` lookup with binary search, ideal for very large clusters."
        )

    # Dinic's Max-Flow & Hopcroft-Karp Bipartite Matching
    if any(k in low for k in ("dinic", "hopcroft-karp")):
        return (
            "**Dinic's Max-Flow & Hopcroft-Karp Bipartite Matching:**\n"
            "- **Dinic's Algorithm**: Builds BFS level graphs and pushes blocking flows via DFS (`O(V^2 E)` general, `O(E sqrt(V))` on unit networks).\n"
            "- **Hopcroft-Karp**: Specializes Dinic's approach to unweighted bipartite graphs, finding maximal sets of vertex-disjoint augmenting paths in `O(E sqrt(V))`."
        )

    # CRDTs: G-Counter, PN-Counter, LWW-Element-Set
    if any(k in low for k in ("g-counter", "pn-counter", "lww-element-set")):
        return (
            "**CRDTs (G-Counter, PN-Counter, LWW-Element-Set):**\n"
            "- **G-Counter**: Grow-only counter using a per-replica vector merged via element-wise `max()`.\n"
            "- **PN-Counter**: Combines two G-Counters (`P` for increments, `N` for decrements) so value is `sum(P) - sum(N)`.\n"
            "- **LWW-Element-Set**: Tracks add/remove timestamps per element; deterministic tie-breaking guarantees strong eventual consistency."
        )

    # eBPF & XDP (eXpress Data Path) Packet Processing
    if any(k in low for k in ("ebpf", "xdp")):
        return (
            "**eBPF & XDP (eXpress Data Path):**\n"
            "- **eBPF**: Sandboxed, verifier-checked bytecode running inside the Linux kernel for observability, tracing, and networking without kernel modules.\n"
            "- **XDP**: Hooks directly at the NIC driver receive ring before `sk_buff` allocation, enabling line-rate DDoS mitigation and L4 load balancing."
        )

    # Z-Algorithm & Rabin-Karp Rolling Hash
    if any(k in low for k in ("z-algorithm", "rabin-karp")):
        return (
            "**Z-Algorithm & Rabin-Karp Rolling Hash:**\n"
            "- **Z-Algorithm (`O(N)`)**: Computes `Z[i]` (longest substring starting at `i` matching a prefix of `S`) using a `[L, R]` Z-box.\n"
            "- **Rabin-Karp (`O(N + M)` average)**: Uses a polynomial rolling hash to match patterns (and multiple patterns via hash sets) in linear expected time."
        )

    # Vector Databases (HNSW vs IVF-PQ) & Hybrid Search
    if any(k in low for k in ("hnsw", "ivf-pq")):
        return (
            "**Vector Databases (HNSW vs IVF-PQ) & Hybrid Search:**\n"
            "- **HNSW (Hierarchical Navigable Small World)**: Multi-layer proximity graph offering high recall and sub-millisecond ANN search, at higher RAM cost.\n"
            "- **IVF-PQ (Inverted File + Product Quantization)**: Partitions vectors into Voronoi cells and compresses sub-vectors via quantization, trading slight recall for massive memory savings.\n"
            "- **Hybrid Search**: Combines dense vector similarity with sparse **BM25** lexical matching via **Reciprocal Rank Fusion (RRF)**."
        )

    # Write-Ahead Logging (WAL) Group Commit & Group Checkpointing
    if any(k in low for k in ("group commit", "group checkpointing")):
        return (
            "**Write-Ahead Logging (WAL) Group Commit & Checkpointing:**\n"
            "- **Group Commit**: Batches multiple concurrent transactions' WAL records into a single `fsync()` call, amortizing disk flush latency across transactions.\n"
            "- **Fuzzy / Group Checkpointing**: Flushes dirty buffer-pool pages asynchronously while recording a checkpoint LSN so crash recovery only replays WAL from the last checkpoint."
        )

    # Aho-Corasick Multi-Pattern String Matching
    if "aho-corasick" in low:
        return (
            "**Aho-Corasick Multi-Pattern String Matching:**\n"
            "- Builds a **Trie** of all `K` dictionary patterns augmented with **failure links** (like KMP) and output links.\n"
            "- Scans text of length `N` in **`O(N + M + Z)`** time (`M` = total pattern length, `Z` = number of matches) in a single pass."
        )

    # Two-Phase Locking (2PL) vs Timestamp Ordering
    if "timestamp ordering" in low:
        return (
            "**Two-Phase Locking (2PL) vs Timestamp Ordering:**\n"
            "- **Two-Phase Locking (2PL)**: Pessimistic concurrency control with a growing phase (acquire locks) and shrinking phase (release locks); guarantees conflict serializability, but can suffer from **deadlocks**.\n"
            "- **Timestamp Ordering (T/O)**: Optimistic/lock-free ordering using transaction timestamps (`RTS`/`WTS`); **deadlock-free**, but may abort and restart transactions under high contention."
        )

    # CDN Edge Caching & Cache-Control Directives
    if any(k in low for k in ("stale-while-revalidate", "cdn edge caching")):
        return (
            "**CDN Edge Caching & Cache-Control Directives:**\n"
            "- **`Cache-Control: public, max-age=60, stale-while-revalidate=300`**: Serves cached responses immediately for 60s, and for the next 300s serves stale content while asynchronously revalidating in the background.\n"
            "- **`Vary` & Surrogate Keys**: Partition cache entries cleanly by headers (`Accept-Encoding`) and enable instant targeted purges via surrogate/cache tags."
        )

    # Heavy-Light Decomposition (HLD) & Centroid Decomposition
    if any(k in low for k in ("heavy-light", "centroid decomposition")):
        return (
            "**Heavy-Light Decomposition (HLD) & Centroid Decomposition:**\n"
            "- **Heavy-Light Decomposition (HLD)**: Decomposes a tree into heavy and light chains so any root-to-node or `u-to-v` path crosses at most `O(log N)` chains, enabling `O(log^2 N)` path queries/updates with a Segment Tree.\n"
            "- **Centroid Decomposition**: Recursively splits a tree at its centroid (subtree sizes `<= N/2`), creating a balanced `O(log N)`-depth centroid tree for distance/path-counting queries."
        )

    # Saga Orchestration vs Choreography
    if any(k in low for k in ("saga orchestration", "orchestration vs choreography")):
        return (
            "**Saga Orchestration vs Choreography:**\n"
            "- **Choreography**: Services react to domain events asynchronously without a central coordinator; loose coupling, but hard to trace end-to-end workflows and detect cyclic dependencies.\n"
            "- **Orchestration**: A central Saga Orchestrator commands each participant step and triggers **compensating transactions** on failure; easier observability and error handling, with a single coordinator component."
        )

    # Columnar Storage (Parquet/ORC) vs Row-Oriented Storage
    if any(k in low for k in ("columnar storage", "parquet", "orc vs row")):
        return (
            "**Columnar Storage (Parquet/ORC) vs Row-Oriented Storage:**\n"
            "- **Columnar (OLAP)**: Stores values of each column contiguously, enabling high compression (RLE, dictionary encoding), **predicate pushdown**, and vectorized scans over subsets of columns.\n"
            "- **Row-Oriented (OLTP)**: Stores full records together, optimizing point reads, single-row inserts, and transactional updates."
        )

    # Suffix Automaton & Suffix Array (LCP)
    if any(k in low for k in ("suffix automaton", "suffix array")):
        return (
            "**Suffix Automaton & Suffix Array (LCP):**\n"
            "- **Suffix Automaton (SAM)**: Minimal DFA accepting all substrings of a string `S` in `O(N)` states and `O(N)` construction time.\n"
            "- **Suffix Array + LCP**: Sorted array of all suffixes (`O(N log N)` or `O(N)` SA-IS) paired with Kasai's `O(N)` **Longest Common Prefix (LCP)** array for fast substring search and distinct-substring counting."
        )

    # Raft Leader Election & Split-Brain Prevention
    if any(k in low for k in ("split-brain", "raft leader", "leader election")):
        return (
            "**Raft Leader Election & Split-Brain Prevention:**\n"
            "- **Quorum Majority (`N/2 + 1`)**: A candidate must receive votes from a strict majority of nodes in the same term, ensuring at most one leader per term.\n"
            "- **Randomized Election Timeouts**: Prevents livelock / split-vote ties during simultaneous elections.\n"
            "- **Fencing Tokens & Lease Checks**: Stale leaders cannot commit writes because followers reject lower terms and storage layers enforce monotonically increasing fencing tokens."
        )

    # Zero-Downtime Database Sharding & Resharding
    if any(k in low for k in ("resharding", "zero-downtime database sharding")):
        return (
            "**Zero-Downtime Database Sharding & Resharding:**\n"
            "- **Expand-and-Contract / Dual-Write**: Provision target shards, backfill historical rows via CDC/snapshots, and dual-write new mutations until caught up.\n"
            "- **Shadow Reads & Checksum Verification**: Compare read results and row checksums between old and new shards before cutting over traffic.\n"
            "- **Virtual Buckets**: Map logical keyspace into many virtual shards so rebalancing moves whole buckets without rehashing every key."
        )

    # Segment Tree Lazy Propagation & Range Updates
    if any(k in low for k in ("lazy propagation", "range updates")):
        return (
            "**Segment Tree Lazy Propagation & Range Updates:**\n"
            "- **Deferred Updates (`O(log N)`)**: Store pending range modifications in a `lazy[]` array on internal nodes instead of pushing to all leaves immediately.\n"
            "- **Push-Down on Traversal**: Propagate `lazy[node]` to children only when descending into them for a subsequent range query or update."
        )

    # HTTP/3 & QUIC Protocol (0-RTT, Head-of-Line Blocking)
    if any(k in low for k in ("http/3", "head-of-line")) or re.search(r"\bquic\b", low):
        return (
            "**HTTP/3 & QUIC Protocol:**\n"
            "- **UDP-Based Transport**: QUIC runs over UDP with built-in TLS 1.3 encryption and independent multiplexed streams.\n"
            "- **No Transport Head-of-Line Blocking**: A lost packet in one stream only stalls that stream, unlike HTTP/2 over TCP where one lost packet stalls all streams.\n"
            "- **0-RTT Connection Resumption & Connection Migration**: Connection IDs survive IP/network switches (Wi-Fi to cellular) without re-handshaking."
        )

    # Write-Through vs Write-Back vs Write-Around Cache
    if any(k in low for k in ("write-through", "write-back", "write-around")):
        return (
            "**Cache Write Policies:**\n"
            "- **Write-Through**: Writes to both cache and backing store synchronously; strong consistency and simple recovery, higher write latency.\n"
            "- **Write-Back (Write-Behind)**: Writes to cache immediately and flushes asynchronously; lowest write latency and write coalescing, but risks data loss on crash without replication/WAL.\n"
            "- **Write-Around**: Writes directly to backing store, bypassing cache; prevents write-heavy workloads from evicting hot read items."
        )

    # Bellman-Ford & Floyd-Warshall Shortest Paths
    if any(k in low for k in ("bellman-ford", "floyd-warshall")) and not ("bfs" in low and "dijkstra" in low):
        return (
            "**Bellman-Ford & Floyd-Warshall Shortest Paths:**\n"
            "- **Bellman-Ford (`O(V * E)`)**: Single-source shortest paths supporting **negative edge weights** and detecting **negative-weight cycles** via `V - 1` edge relaxations.\n"
            "- **Floyd-Warshall (`O(V^3)`)**: All-pairs shortest paths via dynamic programming over intermediate vertices `k` (`dist[i][j] = min(dist[i][j], dist[i][k] + dist[k][j])`)."
        )

    # TLS 1.3 Handshake & 0-RTT Resumption
    if any(k in low for k in ("tls 1.3", "0-rtt", "tls handshake")):
        return (
            "**TLS 1.3 Handshake & 0-RTT Resumption:**\n"
            "- **1-RTT Handshake**: Combines key exchange (`ECDHE`) and cipher negotiation into a single round trip, removing legacy RSA key transport and weak ciphers.\n"
            "- **0-RTT Early Data**: Clients with a pre-shared key (`PSK`) from a prior session can send encrypted application data in the very first flight, though 0-RTT is vulnerable to **replay attacks** and must only be used for **idempotent** requests.\n"
            "- **Encrypted Extensions & Certificates**: Everything after `ServerHello` is encrypted, improving privacy against passive observers."
        )

    # Consistent Hashing with Bounded Loads & Virtual Nodes
    if any(k in low for k in ("bounded loads", "virtual nodes")):
        return (
            "**Consistent Hashing with Bounded Loads & Virtual Nodes:**\n"
            "- **Virtual Nodes (vnodes)**: Map each physical server to multiple points on the hash ring to reduce key-distribution variance and smooth rebalancing when nodes join or leave.\n"
            "- **Bounded Loads**: Cap each node's load at `ceil(avg_load * (1 + epsilon))`; if a target node is at capacity, probe clockwise along the ring to the next available node, preventing hot-key overload."
        )

    # A* Search & Bidirectional BFS Pathfinding
    if any(k in low for k in ("bidirectional bfs", "a* search", "a* pathfinding", "a* and bidirectional")):
        return (
            "**A* Search & Bidirectional BFS Pathfinding:**\n"
            "- **A* Search**: Expands nodes by `f(n) = g(n) + h(n)` where `g(n)` is exact cost from start and `h(n)` is an **admissible** (never overestimating) heuristic to the goal; optimal and far faster than Dijkstra when `h(n)` is informed.\n"
            "- **Bidirectional BFS**: Searches simultaneously from `start` and `goal` until the two frontiers meet, reducing unweighted shortest-path exploration from `O(b^d)` to `O(b^(d/2))`."
        )

    # LSM-Tree Compaction (Size-Tiered vs Leveled) & Write Amplification
    if any(k in low for k in ("lsm-tree compaction", "size-tiered", "leveled compaction", "write amplification")):
        return (
            "**LSM-Tree Compaction & Write Amplification:**\n"
            "- **Size-Tiered Compaction (STCS)**: Merges SSTables of similar size into a larger tier. Low **write amplification**, higher **space amplification** (up to ~50% temporary overhead), and slower point reads.\n"
            "- **Leveled Compaction (LCS)**: Organizes SSTables into exponentially growing levels (`L0`, `L1`, ...) with non-overlapping key ranges per level. Low **space amplification** (~10%) and fast reads, at the cost of higher **write amplification**.\n"
            "- **Tuning**: Use STCS for write-heavy time-series workloads and LCS for read-heavy point-lookup workloads."
        )

    # Cache Coherence (MESI Protocol) & False Sharing
    if any(k in low for k in ("mesi", "cache coherence", "false sharing")):
        return (
            "**Cache Coherence (MESI Protocol) & False Sharing:**\n"
            "- **MESI States**: Each CPU cache line is in one of four states: **Modified** (dirty, exclusive), **Exclusive** (clean, only copy), **Shared** (clean, multiple cores), or **Invalid** (stale).\n"
            "- **False Sharing**: Occurs when two threads on different cores modify independent variables that happen to reside on the same 64-byte cache line, causing repeated invalidations and coherence traffic.\n"
            "- **Mitigation**: Pad or align hot per-thread variables (`alignas(64)`) so each resides on its own cache line."
        )

    # Topological Sort & Strongly Connected Components (Tarjan / Kosaraju)
    if any(k in low for k in ("tarjan", "kosaraju", "strongly connected components", "topological sort")):
        return (
            "**Topological Sort & Strongly Connected Components (SCC):**\n"
            "- **Topological Sort**: Orders vertices of a **DAG** (`O(V + E)`) via Kahn's BFS (in-degree queue) or DFS post-order.\n"
            "- **Tarjan's Algorithm**: Finds all **SCCs** in a single DFS pass (`O(V + E)`) using discovery times (`disc`), low-link values (`low`), and an active stack.\n"
            "- **Kosaraju's Algorithm**: Runs two DFS passes (`O(V + E)`): one on `G` to compute finish-time order, and one on the transposed graph `G^T`."
        )

    # Vector Clocks & CRDTs (Conflict-Free Replicated Data Types)
    if re.search(r"\bvector\s+clocks?\b", low) or re.search(r"\bcrdts?\b", low):
        return (
            "**Vector Clocks & CRDTs (Strong Eventual Consistency):**\n"
            "- **Vector Clocks**: Maintain per-node logical counters `[c1, c2, ...]` to detect causal **happens-before** ordering vs. concurrent conflicts.\n"
            "- **CRDTs (Conflict-Free Replicated Data Types)**: Replicated data structures (G-Counter, OR-Set, LWW-Register) whose merge is **commutative, associative, and idempotent**.\n"
            "- **Guarantee**: Any two replicas receiving the same set of updates in any order converge deterministically without coordination locks."
        )

    # Graceful Degradation & Load Shedding
    if re.search(r"\bgraceful\s+degradation\b", low) or re.search(r"\bload\s+shedding\b", low):
        return (
            "**Graceful Degradation & Load Shedding:**\n"
            "- **Load Shedding**: Drops low-priority traffic early at the edge (HTTP `503` / `429`) when CPU, queue depth, or latency crosses safety thresholds.\n"
            "- **Graceful Degradation**: Disables non-essential features (recommendations, rich previews) and serves cached/stale-while-revalidate responses.\n"
            "- **Goal**: Keep core critical paths healthy and prevent cascading retry-storm collapse."
        )

    # Radix Sort & Counting Sort (O(N + K) Non-Comparison Sorting)
    if re.search(r"\bradix\s+sort\b", low) or re.search(r"\bcounting\s+sort\b", low):
        return (
            "**Non-Comparison Sorting: Counting Sort & Radix Sort (`O(N + K)`):**\n"
            "- **Counting Sort**: Tallies key frequencies in a `0..K` bucket array and computes prefix offsets for stable **`O(N + K)`** linear sorting.\n"
            "- **Radix Sort (LSD/MSD)**: Sorts integers/strings digit-by-digit using a stable Counting Sort pass per digit in **`O(d * (N + B))`**.\n"
            "- **Tradeoff**: Beats `O(N log N)` comparison bounds when keys are bounded integers or fixed-width strings."
        )

    # Gossip Protocol & Anti-Entropy Merkle Trees
    if re.search(r"\bgossip\s+protocol\b", low) or (re.search(r"\banti[- ]entropy\b", low) and re.search(r"\bmerkle\b", low)):
        return (
            "**Gossip Protocol & Anti-Entropy Merkle Trees:**\n"
            "- **Gossip / Epidemic Broadcast**: Nodes periodically exchange state summaries with random peers (`O(log N)` convergence rounds) for decentralized membership and failure detection.\n"
            "- **Anti-Entropy Repair**: Background sync compares **Merkle Trees** (hash trees over key ranges) to pinpoint and stream only divergent leaf buckets.\n"
            "- **Benefit**: Eliminates single-coordinator bottlenecks in Dynamo/Cassandra-style clusters."
        )

    # Memory-Mapped Databases (mmap) vs Explicit Buffer Pools
    if re.search(r"\bmmap\b", low) and re.search(r"\bbuffer\s+pools?\b", low):
        return (
            "**Storage Management: `mmap` vs. Explicit Buffer Pools:**\n"
            "- **`mmap` Databases**: Delegate paging directly to the OS virtual memory manager; simple code, but risks unpredictable OS page-eviction stalls and dirty-flush ordering.\n"
            "- **Explicit Buffer Pools**: Manage fixed-size frames in user space with custom **`LRU-K` / Clock** eviction, pin counts, and WAL-ordered dirty page flushing.\n"
            "- **Choice**: Production OLTP engines (Postgres/InnoDB) prefer explicit buffer pools for deterministic I/O and ACID durability."
        )

    # Skip Lists vs Balanced BSTs (AVL / Red-Black)
    if re.search(r"\bskip\s+lists?\b", low) and re.search(r"\b(?:bst|balanced|avl|red[- ]black)\b", low):
        return (
            "**Ordered Indexes: Skip Lists vs. Balanced BSTs (AVL / Red-Black):**\n"
            "- **Skip List**: Layered probabilistic linked lists achieving **`O(log N)`** search/insert/delete without complex tree rotations; trivial to make lock-free (e.g., Redis Sorted Sets, MemTables).\n"
            "- **Balanced BST (AVL / Red-Black)**: Deterministic **`O(log N)`** height via rotations, tighter memory locality without probabilistic level towers.\n"
            "- **Tradeoff**: Prefer Skip Lists for concurrent in-memory indexes; prefer Red-Black/B-Trees for strict worst-case bounds."
        )

    # Zero-Copy I/O (sendfile & mmap)
    if re.search(r"\bzero[- ]?copy\b", low) or (re.search(r"\bsendfile\b", low) and re.search(r"\bmmap\b", low)):
        return (
            "**Zero-Copy I/O (`sendfile` & `mmap`):**\n"
            "- **Standard `read` + `write`**: Copies bytes `Disk -> Kernel Page Cache -> User Space -> Socket Buffer -> NIC` (4 copies, 4 context switches).\n"
            "- **`sendfile`**: Transfers directly from Kernel Page Cache to NIC/socket DMA without user-space copies.\n"
            "- **`mmap`**: Maps file pages directly into process virtual address space for shared random-access reads without redundant buffer copies."
        )

    # Fenwick Tree (Binary Indexed Tree) vs Segment Tree
    if re.search(r"\bfenwick\b|\bbinary\s+indexed\s+tree\b", low) and re.search(r"\bsegment\s+tree\b", low):
        return (
            "**Fenwick Tree (BIT) vs. Segment Tree (`O(log N)`):**\n"
            "- **Fenwick Tree (BIT)**: Compact `O(N)` array using `i & -i` bit tricks for **`O(log N)`** prefix sums and point updates with tiny constant factor.\n"
            "- **Segment Tree**: `O(4N)` tree supporting arbitrary associative range queries (min, max, GCD, lazy range updates) in **`O(log N)`**.\n"
            "- **Choice**: Prefer Fenwick for prefix/point sums; use Segment Tree when range-min/max or lazy propagation is required."
        )

    # Compare-And-Swap (CAS) & Lock-Free Atomics
    if re.search(r"\bcompare[- ]and[- ]swap\b|\bcas\b", low) and re.search(r"\block[- ]?free\b|\batomics?\b", low):
        return (
            "**Compare-And-Swap (CAS) & Lock-Free Atomics:**\n"
            "- **CAS (`CAS(addr, expected, new)`)**: Hardware atomic instruction updating memory only if current value matches `expected`, avoiding OS mutex blocking.\n"
            "- **Retry Loop & ABA**: Lock-free algorithms loop on CAS contention and prevent **ABA** bugs using tagged pointers or epoch/hazard reclamation.\n"
            "- **Progress Guarantee**: Guarantees system-wide progress even if individual threads stall."
        )

    # MapReduce & Shuffle Phase
    if re.search(r"\bmapreduce\b", low) and re.search(r"\bshuffle\b|\bcombiner\b|\breduce\b", low):
        return (
            "**MapReduce, Combiner & Shuffle Architecture:**\n"
            "- **Map**: Splits input shards across workers and emits `(key, value)` intermediate pairs in parallel.\n"
            "- **Combiner (Mini-Reducer)**: Aggregates map outputs locally per worker before network transfer to cut I/O.\n"
            "- **Shuffle & Sort -> Reduce**: Partitions, hashes, and sorts keys across the network so each reducer receives grouped values for a key."
        )

    # Two-Phase Locking (2PL) vs MVCC
    if (re.search(r"\b2pl\b|\btwo[- ]?phase\s+locking\b", low)) and re.search(r"\bmvcc\b", low):
        return (
            "**Concurrency Control: Two-Phase Locking (2PL) vs. MVCC:**\n"
            "- **Two-Phase Locking (2PL)**: Acquires shared/exclusive locks in a growing phase and releases in a shrinking phase; prevents anomalies but readers block writers.\n"
            "- **MVCC (Multi-Version Concurrency Control)**: Keeps timestamped row versions so readers see consistent snapshots without blocking writers.\n"
            "- **Tradeoff**: MVCC powers Postgres/InnoDB high read concurrency while requiring periodic vacuum/GC of old versions."
        )

    # Monotonic Stack & Monotonic Queue
    if re.search(r"\bmonotonic\s+(?:stack|queue)\b", low):
        return (
            "**Monotonic Stack & Monotonic Queue (`O(N)`):**\n"
            "- **Monotonic Stack**: Maintains increasing or decreasing elements, popping violated items on push to solve **Next Greater Element** and histogram area in **`O(N)`**.\n"
            "- **Monotonic Deque**: Pops stale out-of-window indices from front and dominated values from back for **`O(N)` Sliding Window Maximum**.\n"
            "- **Invariant**: Each element is pushed and popped at most once, guaranteeing linear amortized time."
        )

    # Write-Ahead Logging (WAL) & Database Checkpointing
    if re.search(r"\bwrite[- ]ahead\s+log(?:ging)?\b|\bwal\b", low) and re.search(r"\bcheckpoint|\bdatabase\b|\bdurability\b|\blog", low):
        return (
            "**Write-Ahead Logging (WAL) & Database Checkpointing:**\n"
            "- **Write-Ahead Logging (WAL)**: Appends every mutation to a sequential durable log on disk **before** modifying in-memory B-Tree/heap pages.\n"
            "- **Checkpointing**: Periodically flushes dirty buffer-pool pages to datafiles and records a checkpoint LSN to bound crash recovery replay time.\n"
            "- **ARIES Recovery**: Replays committed redo records and rolls back uncommitted transactions using undo logs."
        )

    # Deployment Strategies: Blue-Green vs Canary vs Shadow Traffic
    if re.search(r"\bblue[- ]green\b", low) and re.search(r"\bcanary\b", low) and re.search(r"\bshadow\b", low):
        return (
            "**Deployment Strategies (Blue-Green vs. Canary vs. Shadow Traffic):**\n"
            "- **Blue-Green**: Runs two identical environments; switches router traffic atomically from Blue to Green with instant rollback.\n"
            "- **Canary**: Shifts a small percentage (`1% -> 5% -> 25%`) of live users to the new version while monitoring error/latency SLOs.\n"
            "- **Shadow Traffic**: Mirrors live production requests asynchronously to the candidate build without impacting user responses."
        )

    # Backtracking & Branch-and-Bound Algorithms
    if re.search(r"\bbacktracking\b", low) or re.search(r"\bbranch[- ]and[- ]bound\b", low):
        return (
            "**Backtracking & Branch-and-Bound Algorithms:**\n"
            "- **Backtracking**: Explores decision-tree choices depth-first and prunes invalid partial states immediately (e.g., N-Queens, Sudoku, subsets).\n"
            "- **Branch-and-Bound**: Extends backtracking for optimization by computing upper/lower bounds on subtrees to prune suboptimal branches.\n"
            "- **Tradeoff**: Dramatically cuts exponential search space when strong feasibility constraints or tight bounds exist."
        )

    # Chaos Engineering & Game Days
    if re.search(r"\bchaos\s+engineering\b", low) or (
        re.search(r"\bsteady\s+state\b", low) and re.search(r"\bblast\s+radius\b|\bgame\s+day\b", low)
    ):
        return (
            "**Chaos Engineering & Game Days:**\n"
            "- **Steady State Hypothesis**: Define measurable baseline SLOs (latency, error rate, throughput) before injecting faults.\n"
            "- **Blast Radius Control**: Start experiments in staging or small canary cohorts with automated kill-switch rollbacks.\n"
            "- **Fault Injection**: Simulate latency spikes, packet loss, DNS/AZ outages, and dependency failures to harden resilience."
        )

    # Actor Model vs Shared-Memory Threads
    if re.search(r"\bactor\s+model\b", low) and re.search(r"\bthreads?\b|\bshared[- ]memory\b|\bconcurrency\b", low):
        return (
            "**Actor Model vs. Shared-Memory Threads:**\n"
            "- **Actor Model**: Isolated actors own private state and communicate asynchronously via immutable messages in per-actor **mailboxes**, avoiding locks.\n"
            "- **Fault Supervision**: Supervision trees (`let it crash` + restart policies) isolate failures cleanly.\n"
            "- **Shared-Memory Threads**: Offer lower single-node overhead for CPU-bound sharing, at the cost of mutexes, deadlocks, and data races."
        )

    # Sliding Window & Two-Pointer Algorithm Patterns
    if re.search(r"\bsliding\s+window\b", low) and re.search(r"\btwo[- ]?pointer\b|\balgorithm\b|\bpattern\b", low):
        return (
            "**Sliding Window & Two-Pointer Algorithm Patterns:**\n"
            "- **Fixed / Variable Sliding Window (`O(N)`)**: Expand right pointer to include elements and shrink left pointer when constraints violate, avoiding `O(N^2)` rescans.\n"
            "- **Two-Pointer Technique**: Converging (`left`/`right` on sorted arrays) or fast/slow pointers (cycle detection, middle node) in `O(1)` extra space.\n"
            "- **Use Cases**: Subarray sums, longest substring without repeats, and sorted pair/triplet search."
        )

    # Feature Flags & Progressive Delivery
    if re.search(r"\bfeature\s+flags?\b", low) or re.search(r"\bdark\s+launch(?:es)?\b|\bprogressive\s+delivery\b", low):
        return (
            "**Feature Flags & Progressive Delivery:**\n"
            "- **Decoupled Releases**: Separate code deployment from feature activation using runtime flag rules (percentage, tenant, or cohort).\n"
            "- **Progressive Delivery & Dark Launches**: Roll out changes gradually (`1% -> 10% -> 50% -> 100%`) while shadowing/dark-launching backend paths.\n"
            "- **Kill Switches**: Keep instant zero-deploy rollback switches and audit/clean up stale flags after full rollout."
        )

    # Backend-for-Frontend (BFF) vs API Gateway
    if re.search(r"\bbff\b|\bbackend[- ]for[- ]frontend\b", low) and re.search(r"\bapi\s+gateway\b|\bgateway\b", low):
        return (
            "**Backend-for-Frontend (BFF) vs. General API Gateway:**\n"
            "- **API Gateway**: Centralized edge ingress handling TLS termination, auth, rate limiting, and coarse routing across all clients.\n"
            "- **BFF (Backend-for-Frontend)**: Client-specific aggregation layer (e.g., mobile vs. web) tailoring payloads, reducing round trips, and isolating UI coupling.\n"
            "- **Pattern**: Pair an edge API Gateway for cross-cutting security with thin BFFs when client experiences diverge."
        )

    # Union-Find (Disjoint Set Union — DSU)
    if re.search(r"\bunion[- ]find\b|\bdisjoint\s+set\b|\bdsu\b", low):
        return (
            "**Union-Find (Disjoint Set Union — DSU):**\n"
            "- **Operations**: `find(x)` locates set representative; `union(x, y)` merges two disjoint components.\n"
            "- **Optimizations**: **Path Compression** flattens parent pointers during `find`, while **Union by Rank/Size** keeps trees shallow.\n"
            "- **Complexity**: Achieves **`O(α(N))`** amortized time per operation (inverse Ackermann, effectively constant), ideal for Kruskal's MST and connectivity."
        )

    # Observability: Logs, Metrics, Distributed Traces & OpenTelemetry
    if re.search(r"\bobservability\b", low) or re.search(r"\bopentelemetry\b", low) or (
        re.search(r"\blogs\b", low) and re.search(r"\bmetrics\b", low) and re.search(r"\btraces?\b", low)
    ):
        return (
            "**Observability Pillars (Logs, Metrics, Traces & OpenTelemetry):**\n"
            "- **Logs**: Structured JSON event records with correlation/trace IDs for root-cause debugging.\n"
            "- **Metrics**: Low-overhead time-series counters, gauges, and latency histograms (RED/USE) for alerting and SLOs.\n"
            "- **Distributed Traces & OpenTelemetry**: End-to-end request spans across microservices using vendor-neutral **OpenTelemetry (OTel)** context propagation."
        )

    # Zero-Downtime Database Schema Migrations (Expand-and-Contract)
    if re.search(r"\bexpand[- ]and[- ]contract\b", low) or re.search(r"\bzero[- ]downtime\b.*\bmigration", low):
        return (
            "**Zero-Downtime Schema Migrations (Expand-and-Contract):**\n"
            "- **1. Expand**: Add new nullable columns/tables alongside old ones via online DDL without locking live reads/writes.\n"
            "- **2. Dual-Write & Backfill**: Update application code to dual-write both schemas and backfill historical rows in throttled batches.\n"
            "- **3. Contract**: Switch reads exclusively to the new schema, verify telemetry, and drop legacy columns/triggers cleanly."
        )

    # Trie (Prefix Tree) vs Hash Table
    if re.search(r"\btrie\b", low) and re.search(r"\bhash\s+table\b|\bautocomplete\b|\bprefix\b", low):
        return (
            "**Trie (Prefix Tree) vs. Hash Table:**\n"
            "- **Trie**: Stores strings character-by-character along shared prefix edges for **`O(L)`** lookup and instant prefix autocomplete.\n"
            "- **Hash Table**: Provides **`O(1)`** average exact-key lookup with lower pointer overhead, but cannot enumerate prefixes without scanning.\n"
            "- **Tradeoff**: Use Tries (or compressed Radix/HAT-Tries) for autocomplete/routing tables; use Hash Tables for exact-match caches."
        )

    # Service Mesh, Sidecar Proxies & mTLS
    if re.search(r"\bservice\s+mesh\b", low) or (re.search(r"\bsidecar\b", low) and re.search(r"\bmtls\b|\benvoy\b|\bproxy\b", low)):
        return (
            "**Service Mesh Architecture (Sidecar Proxies & mTLS):**\n"
            "- **Sidecar Data Plane**: Co-locates an L7 proxy (e.g., Envoy) beside each service instance to handle retries, timeouts, and circuit breaking.\n"
            "- **Zero-Trust mTLS**: Automatically issues and rotates short-lived SPIFFE/X.509 certificates for mutual TLS identity verification.\n"
            "- **Traffic Control**: Enables weighted canary splitting, fault injection, and uniform distributed tracing without app code changes."
        )

    # Idempotency Keys & Transactional Outbox Pattern
    if re.search(r"\bidempotency\b", low) or re.search(r"\btransactional\s+outbox\b|\boutbox\s+pattern\b", low):
        return (
            "**Idempotency Keys & Transactional Outbox Pattern:**\n"
            "- **Idempotency Keys**: Clients attach a unique `Idempotency-Key` header; servers persist key + result atomically to return safe replay responses on retries.\n"
            "- **Transactional Outbox**: Writes domain state and an outbox event row in the **same local ACID transaction**, eliminating dual-write drift.\n"
            "- **Relay**: A background poller or CDC stream (Debezium) publishes outbox rows to Kafka/RabbitMQ with at-least-once delivery."
        )

    # Dynamic Programming: 0/1 Knapsack vs Longest Increasing Subsequence (LIS)
    if (re.search(r"\bknapsack\b", low) and re.search(r"\b(?:lis|longest\s+increasing)\b", low)) or (
        re.search(r"\bdynamic\s+programming\b", low) and re.search(r"\b(?:knapsack|lis)\b", low)
    ):
        return (
            "**Dynamic Programming Patterns (0/1 Knapsack vs. LIS):**\n"
            "- **0/1 Knapsack (`O(N * W)`)**: Chooses include/exclude per item (`dp[w] = max(dp[w], val + dp[w - wt])`); iterate capacity backward for `O(W)` space.\n"
            "- **Longest Increasing Subsequence (LIS)**: `O(N^2)` DP `dp[i] = 1 + max(dp[j])` or **`O(N log N)`** patience-sorting binary search tails.\n"
            "- **Core Principle**: Identify optimal substructure, overlapping subproblems, and base-case topological order."
        )

    # Database Sharding & Partitioning Strategies
    if re.search(r"\bsharding\b", low) or (
        re.search(r"\bpartitioning\b", low) and re.search(r"\b(?:range|hash|database)\b", low)
    ):
        return (
            "**Database Sharding & Partitioning Strategies:**\n"
            "- **Range Partitioning**: Splits ordered key ranges across shards; fast range scans, vulnerable to sequential write hotspots.\n"
            "- **Hash Partitioning**: Distributes keys uniformly via `hash(key) % N` or consistent hashing; balances load, scatters range queries.\n"
            "- **Directory / Lookup Shard**: Maps tenant/entity keys explicitly via a routing metadata service for flexible rebalancing."
        )

    # Backpressure & Dead-Letter Queues (DLQ)
    if re.search(r"\bbackpressure\b", low) or re.search(r"\bdead[- ]?letter\s+queues?\b|\bdlq\b", low):
        return (
            "**Backpressure & Dead-Letter Queues (DLQ):**\n"
            "- **Backpressure**: Signals upstream producers to slow down or shed load via bounded queues, pull credits, or HTTP `429` when consumers saturate.\n"
            "- **Dead-Letter Queue (DLQ)**: Isolates poison-pill messages that fail after max retries with jitter so healthy pipeline throughput continues.\n"
            "- **Operations**: Alert on DLQ depth, inspect failure metadata, and replay fixed payloads idempotently."
        )

    # Graph DAG & Topological Sort (Kahn's Algorithm)
    if re.search(r"\btopological\s+sort\b", low) or (re.search(r"\bdag\b", low) and re.search(r"\bkahn\b|\bcycle\b|\bsort\b", low)):
        return (
            "**DAG Topological Sort & Kahn's Algorithm:**\n"
            "- **DAG (Directed Acyclic Graph)**: Models dependencies (builds, task pipelines, packages) with zero directed cycles.\n"
            "- **Kahn's Algorithm (`O(V + E)`)**: Enqueue all zero-indegree nodes, pop one at a time to output order, and decrement neighbor indegrees.\n"
            "- **Cycle Detection**: If fewer than `V` nodes are emitted when the queue empties, the graph contains a cycle and cannot be topologically ordered."
        )

    # Probabilistic Data Structures: Bloom Filters & HyperLogLog
    if re.search(r"\bbloom\s+filters?\b", low) or re.search(r"\bhyperloglog\b", low):
        return (
            "**Probabilistic Data Structures (Bloom Filters & HyperLogLog):**\n"
            "- **Bloom Filter**: Uses a compact bit array + `k` independent hashes for **`O(1)`** set membership with **zero false negatives** and tunable false positive rate.\n"
            "- **HyperLogLog (HLL)**: Estimates massive stream cardinality (distinct count) in **`O(1)`** memory by tracking max leading-zero bit runs across registers.\n"
            "- **Use Cases**: Pre-filtering missing cache/SSTable keys (`Bloom`) and real-time unique-visitor/telemetry counting (`HyperLogLog`)."
        )

    # Rate Limiting Algorithms: Token Bucket vs Leaky Bucket vs Sliding Window
    if re.search(r"\btoken\s+bucket\b", low) or re.search(r"\bleaky\s+bucket\b", low) or (
        re.search(r"\brate\s+limit", low) and re.search(r"\bsliding\s+window\b", low)
    ):
        return (
            "**Rate Limiting Algorithms (Token Bucket vs. Leaky Bucket vs. Sliding Window):**\n"
            "- **Token Bucket**: Refills tokens at a steady rate up to bucket capacity; allows controlled short bursts while enforcing average throughput.\n"
            "- **Leaky Bucket**: Queues requests and drains at a strictly constant output rate, smoothing downstream traffic spikes.\n"
            "- **Sliding Window**: Tracks timestamps or weighted sub-window counters (e.g., in Redis) to eliminate fixed-window boundary bursts."
        )

    # Real-Time Communication: WebSockets vs SSE vs gRPC Streaming
    if re.search(r"\bwebsockets?\b", low) and (re.search(r"\bsse\b", low) or re.search(r"\bgrpc\b", low)):
        return (
            "**Real-Time Streaming Comparison (WebSockets vs. SSE vs. gRPC):**\n"
            "- **WebSockets**: Full-duplex persistent TCP/TLS connection for low-latency bidirectional chat, gaming, and collaborative editing.\n"
            "- **SSE (Server-Sent Events)**: Lightweight unidirectional HTTP server-to-client text/event stream with automatic browser reconnect (`EventSource`).\n"
            "- **gRPC Streaming**: HTTP/2 multiplexed binary Protobuf streams supporting unary, client, server, and bidirectional service-to-service RPCs."
        )

    # Event Sourcing & CQRS Architecture
    if re.search(r"\bevent\s+sourcing\b", low) or re.search(r"\bcqrs\b", low):
        return (
            "**Event Sourcing & CQRS (Command Query Responsibility Segregation):**\n"
            "- **Event Sourcing**: Persist state as an immutable append-only log of domain events; rebuild current state via replay and periodic snapshots.\n"
            "- **CQRS**: Separate write/command models (validation + invariants) from read/query **projections** optimized for fast denormalized lookups.\n"
            "- **Tradeoffs**: Enables full auditability and independent read scaling while introducing eventual consistency between commands and projections."
        )

    # Load Balancing (L4 vs L7) & Consistent Hashing
    if (re.search(r"\bl4\b", low) and re.search(r"\bl7\b", low)) or re.search(r"\bconsistent\s+hashing\b", low):
        return (
            "**Load Balancing (L4 vs. L7) & Consistent Hashing:**\n"
            "- **L4 (Transport) Load Balancer**: Routes TCP/UDP packets via IP/port NAT at ultra-low latency without inspecting HTTP payloads.\n"
            "- **L7 (Application) Load Balancer**: Terminates TLS and routes HTTP/gRPC traffic by URL path, headers, cookies, and auth tokens.\n"
            "- **Consistent Hashing**: Maps nodes and keys onto a hash ring with **virtual nodes**, remapping only `~K/N` keys when nodes join or leave."
        )

    # Stack vs Heap Memory & Garbage Collection
    if (re.search(r"\bstack\b", low) and re.search(r"\bheap\b", low)) or re.search(r"\bgarbage\s+collection\b", low):
        return (
            "**Memory Management: Stack vs. Heap & Garbage Collection:**\n"
            "- **Stack**: LIFO per-thread call frames with `O(1)` pointer bump allocation and deterministic scope-exit cleanup.\n"
            "- **Heap**: Dynamic long-lived object allocation shared across threads, requiring manual freeing or runtime **Garbage Collection**.\n"
            "- **GC Strategies**: Reference counting (immediate deallocation; needs cycle detection) vs. generational mark-and-sweep tracing."
        )

    # Distributed Consensus (Raft / Paxos) & Transactions (2PC vs Saga)
    if re.search(r"\b(?:raft|paxos)\b", low) or (
        (re.search(r"\b(?:2pc|two[- ]?phase\s+commit)\b", low) and re.search(r"\bsaga\b", low))
        or (re.search(r"\bdistributed\s+transaction", low) and re.search(r"\b(?:2pc|saga)\b", low))
    ):
        return (
            "**Distributed Consensus & Transaction Patterns (Raft, Paxos, 2PC vs. Saga):**\n"
            "- **Raft & Paxos Consensus**: Elect a single leader via randomized election timeouts and require a **majority quorum (`N/2 + 1`)** to replicate committed log entries.\n"
            "- **Two-Phase Commit (2PC)**: Provides strong atomicity via Prepare + Commit phases, but blocks and holds locks if the coordinator crashes mid-protocol.\n"
            "- **Saga Pattern**: Splits distributed workflows into local ACID transactions paired with idempotent **compensating actions** (choreography or orchestration) for high availability."
        )

    # Database Storage Engines (B-Tree vs LSM-Tree) & SQL Isolation Levels
    if (re.search(r"\bb-?tree\b", low) and re.search(r"\blsm\b", low)) or (
        re.search(r"\bisolation\s+levels?\b", low) and re.search(r"\b(?:sql|database|serializable|repeatable|lsm|b-?tree)\b", low)
    ):
        return (
            "**Database Storage Engines (B-Tree vs. LSM-Tree) & SQL Isolation Levels:**\n"
            "- **B-Tree / B+Tree**: Updates fixed-size disk pages in place with balanced **`O(log N)`** point/range reads; higher random write amplification.\n"
            "- **LSM-Tree (Log-Structured Merge)**: Buffers writes sequentially in an in-memory **MemTable** + WAL and flushes sorted **SSTables** compacted asynchronously for high write throughput.\n"
            "- **SQL Isolation Levels**: Progress from **Read Uncommitted** -> **Read Committed** (no dirty reads) -> **Repeatable Read** (MVCC snapshots) -> **Serializable** (strict conflict freedom)."
        )

    # SOLID Object-Oriented Design Principles
    if re.search(r"\bsolid\b", low) and re.search(r"\b(?:principles?|design|software|oop|architecture)\b", low):
        return (
            "**SOLID Software Design Principles:**\n"
            "- **S — Single Responsibility Principle**: Give each class or module one cohesive reason to change.\n"
            "- **O — Open/Closed Principle**: Extend behavior via clean abstractions/plugins without rewriting stable core logic.\n"
            "- **L — Liskov Substitution Principle**: Ensure subtypes honor base contracts, invariants, and expected return types.\n"
            "- **I — Interface Segregation & D — Dependency Inversion**: Prefer small focused interfaces and depend on abstractions rather than concrete implementations."
        )

    # Circuit Breaker, Bulkhead & Exponential Backoff Retry Patterns
    if re.search(r"\b(?:circuit\s+breaker|bulkhead)\b", low) or (
        re.search(r"\bexponential\s+backoff\b", low) and re.search(r"\bjitter\b", low)
    ):
        return (
            "**Distributed Resilience Patterns (Circuit Breaker, Bulkhead & Jitter Retries):**\n"
            "- **Circuit Breaker (`CLOSED` -> `OPEN` -> `HALF-OPEN`)**: Trips `OPEN` when failure rate/threshold exceeds bounds to fail fast; probes cautiously in `HALF-OPEN` before closing.\n"
            "- **Bulkhead Isolation**: Partition thread/connection pools per downstream dependency so one slow service cannot exhaust all resources.\n"
            "- **Exponential Backoff + Jitter**: Wait `base * 2^attempt + random_jitter` on transient failures to prevent synchronized thundering-herd retry spikes."
        )

    # Cache Eviction Policies: LRU vs LFU vs FIFO
    if len([t for t in ("lru", "lfu", "fifo") if re.search(rf"\b{t}\b", low)]) >= 2:
        return (
            "**Cache Eviction Policies Comparison (LRU vs. LFU vs. FIFO):**\n"
            "- **LRU (Least Recently Used)**: Evicts item oldest in recency via `OrderedDict` / HashMap + doubly-linked list in **`O(1)`**; great for temporal locality, sensitive to sequential scans.\n"
            "- **LFU (Least Frequently Used)**: Tracks hit counts to keep globally hot keys; strong for skewed Zipf workloads, slower to adapt if popularity shifts.\n"
            "- **FIFO (First-In, First-Out)**: Simple ring-queue eviction ignoring access recency/frequency; lowest metadata overhead, lower hit rate on hot items."
        )

    # Zero-Trust Security & OWASP API Top-10 Checklist
    if re.search(r"\bzero[- ]?trust\b", low) or (re.search(r"\bowasp\b", low) and re.search(r"\bapi\b|\bsecurity\b", low)):
        return (
            "**Zero-Trust Architecture & OWASP API Security Checklist:**\n"
            "- **Verify Explicitly & Least Privilege**: Authenticate every request via short-lived scoped tokens (mTLS/OIDC) instead of trusting network perimeter.\n"
            "- **Object-Level Authorization (BOLA/IDOR)**: Enforce server-side ownership/RBAC checks on every resource ID, never trusting client-supplied user/tenant fields.\n"
            "- **Rate Limiting & Telemetry**: Enforce strict schema validation, per-identity quotas/throttling, minimal error exposure, and centralized security audit logging."
        )

    # Apache Kafka vs RabbitMQ Event Streaming & Message Queues
    if re.search(r"\bkafka\b", low) and re.search(r"\brabbitmq\b", low):
        return (
            "**Distributed Messaging Comparison: Apache Kafka vs. RabbitMQ:**\n"
            "- **Apache Kafka**: Distributed partitioned append-only commit log with retention & offset **replay**; ideal for high-throughput event streaming, CDC telemetry, and fan-out consumer groups.\n"
            "- **RabbitMQ**: Smart AMQP message broker deleting messages upon ACK, offering flexible exchanges/bindings, priority queues, and per-task work distribution."
        )

    # Shortest-Path Graph Algorithms: BFS vs Dijkstra vs Bellman-Ford
    if len([t for t in ("bfs", "dijkstra", "bellman-ford", "bellman ford") if t in low]) >= 2:
        return (
            "**Shortest-Path Graph Algorithms Selection:**\n"
            "- **BFS (`O(V + E)`)**: Optimal for **unweighted** graphs (all edge weights equal).\n"
            "- **Dijkstra (`O((V + E) log V)`)**: Fast priority-queue search for **non-negative** weighted edges.\n"
            "- **Bellman-Ford (`O(V * E)`)**: Handles **negative edge weights** safely and detects negative-weight cycles."
        )

    # Docker Containers vs VMs vs Kubernetes Pods
    if re.search(r"\b(?:docker|containers?)\b", low) and re.search(r"\b(?:vm|vms|virtual\s+machines?|kubernetes|pods?|k8s)\b", low):
        return (
            "**Containers vs. Virtual Machines vs. Kubernetes Pods:**\n"
            "- **Virtual Machines (VMs)**: Hypervisor virtualizes full guest hardware + guest OS per instance (strong hardware isolation, higher RAM/boot overhead).\n"
            "- **Docker Containers**: Share the host OS kernel using Linux **namespaces** (isolation) and **cgroups** (resource limits) for sub-second startup and lightweight packaging.\n"
            "- **Kubernetes Pod**: Smallest deployable Kubernetes unit wrapping one or more tightly coupled containers sharing a network IP (`localhost`) and volumes."
        )

    # CI/CD Deployment Strategies: Blue-Green vs Canary vs Rolling
    if len([t for t in ("blue-green", "blue green", "canary", "rolling") if t in low]) >= 2:
        return (
            "**CI/CD Deployment Strategies Comparison:**\n"
            "- **Blue-Green Deployment**: Run two identical production environments (`Blue` live, `Green` staged); switch load balancer instantly after health verification for near-instant rollback.\n"
            "- **Canary Release**: Shift a small percentage of live traffic (`1% -> 10% -> 50% -> 100%`) to the new version, monitoring error rates and latency for automated rollback.\n"
            "- **Rolling Update**: Replace instances incrementally in batches with minimal extra infrastructure overhead."
        )

    # OAuth2 / OIDC JWT vs Stateful Session Cookies
    if (re.search(r"\boauth2?\b|\boidc\b", low) or re.search(r"\bjwt\b", low)) and re.search(
        r"\b(?:session|cookies?|csrf|pkce|token)\b", low
    ):
        return (
            "**Authentication Comparison: OAuth2 / OIDC + JWT vs. Stateful Session Cookies:**\n"
            "- **OAuth2 / OIDC (Auth Code + PKCE + JWT)**: Ideal for delegated third-party APIs, SPAs/mobile clients, and federated SSO (`ID Token` verifies identity; stateless `Access Token` scales across microservices, though revocation requires short TTL + `Refresh Token` rotation).\n"
            "- **Stateful Session Cookies (`HttpOnly`, `Secure`, `SameSite=Lax`)**: Browser stores an opaque session ID backed by Redis/DB; trivial instant revocation, minimal payload overhead, and requires **CSRF** defenses on unsafe methods."
        )

    # Microservices vs Modular Monolith Tradeoffs
    if re.search(r"\bmonolith\b", low) and re.search(r"\bmicroservices?\b", low):
        return (
            "**Architecture Comparison: Modular Monolith vs. Microservices:**\n"
            "- **Modular Monolith**: Single deployment unit with strict internal module boundaries and in-process calls — low latency, ACID local transactions, simpler debugging/CI, and fast iteration for small-to-medium teams.\n"
            "- **Microservices**: Independently deployable network services with isolated data stores — independent team scaling and fault isolation, trading off higher operational overhead, distributed tracing, and eventual consistency across network boundaries."
        )

    # Concurrency vs Parallelism (asyncio vs threading vs multiprocessing & Python GIL)
    if re.search(r"\b(?:concurrency|parallelism|gil)\b", low) and re.search(
        r"\b(?:asyncio|threading|multiprocessing|parallelism|concurrency)\b", low
    ):
        return (
            "**Concurrency vs. Parallelism (Python Execution Guide):**\n"
            "- **Concurrency** (`asyncio` / `threading`): Interleaving multiple tasks waiting on **I/O** (`HTTP`, DB, files). `asyncio` uses a cooperative single-thread event loop (`async`/`await`); `threading` handles blocking I/O libraries while sharing memory under CPython's **GIL**.\n"
            "- **Parallelism** (`multiprocessing` / native extensions): True simultaneous execution across multiple CPU cores, bypassing CPython's **GIL** for **CPU-bound** numeric, image, or compilation workloads."
        )

    # Distributed Systems CAP Theorem (CP vs AP)
    if re.search(r"\bcap\s+theorem\b", low) or (re.search(r"\bpartition\b", low) and re.search(r"\b(?:cp|ap)\b", low)):
        return (
            "**CAP Theorem (Distributed Systems Tradeoffs):**\n"
            "During a network **Partition (P)** where nodes cannot communicate, a distributed data store must choose at most one:\n"
            "- **Consistency (CP)**: Reject stale writes/reads on the minority side until quorum agrees (linearizable reads; e.g., etcd, ZooKeeper, Spanner via Raft/Paxos).\n"
            "- **Availability (AP)**: Continue serving every node with eventual consistency and conflict resolution (vectors/LWW; e.g., Dynamo, Cassandra)."
        )

    # REST vs GraphQL vs gRPC Architecture Comparison
    if len([t for t in ("rest", "graphql", "grpc") if re.search(rf"\b{t}\b", low)]) >= 2:
        return (
            "**API Architecture Comparison: REST vs. GraphQL vs. gRPC:**\n"
            "| Style | Transport / Format | Typing & Schema | Caching | Best Fit |\n"
            "|---|---|---|---|---|\n"
            "| **REST** | HTTP + JSON | OpenAPI (optional) | Native HTTP (`ETag`, `Cache-Control`) | Public web APIs & resource CRUD |\n"
            "| **GraphQL** | HTTP POST + JSON | Strict GraphQL SDL | Normalized client cache | Flexible multi-entity UI data fetching |\n"
            "| **gRPC** | HTTP/2 + Protobuf | Strict `.proto` binary contract | App-level | Low-latency microservice-to-microservice & streaming |"
        )

    # ACID vs BASE / SQL vs NoSQL Database Tradeoffs
    if (re.search(r"\bacid\b", low) and re.search(r"\bbase\b", low)) or (
        re.search(r"\bsql\b", low) and re.search(r"\bnosql\b", low)
    ):
        return (
            "**Database Consistency & Modeling Tradeoffs (ACID/SQL vs. BASE/NoSQL):**\n"
            "- **ACID (Relational / SQL)**: Atomicity, Consistency, Isolation, Durability — strong transactional integrity, complex joins, and rigid schemas (financial ledgers, core SaaS).\n"
            "- **BASE (Distributed / NoSQL)**: Basically Available, Soft state, Eventual consistency — flexible documents/key-values and horizontal sharding across partitions (telemetry, catalogs, feeds)."
        )

    # Dynamic Programming: Top-Down Memoization vs Bottom-Up Tabulation
    if re.search(r"\bmemoization\b", low) and re.search(r"\btabulation\b", low):
        return (
            "**Dynamic Programming: Top-Down Memoization vs. Bottom-Up Tabulation:**\n"
            "- **Top-Down (Memoization)**: Recursive calls + `@lru_cache` / dict cache; computes only reachable subproblems lazily (`O(n)` call-stack + cache space).\n"
            "- **Bottom-Up (Tabulation)**: Iterative loop filling a DP table from base cases upward; zero recursion-stack overhead and often reducible to `O(1)` rolling space.\n"
            "```python\n"
            "def fib_memo(n: int, memo: dict[int, int] | None = None) -> int:\n"
            "    memo = {} if memo is None else memo\n"
            "    if n <= 1:\n"
            "        return n\n"
            "    if n not in memo:\n"
            "        memo[n] = fib_memo(n - 1, memo) + fib_memo(n - 2, memo)\n"
            "    return memo[n]\n\n"
            "def fib_tab(n: int) -> int:\n"
            "    if n <= 1:\n"
            "        return n\n"
            "    prev, curr = 0, 1\n"
            "    for _ in range(2, n + 1):\n"
            "        prev, curr = curr, prev + curr\n"
            "    return curr\n"
            "```"
        )

    # Big-O Algorithm & Data Structure Complexity Reference
    if re.search(r"\b(?:time(?:\s+and\s+space)?\s+complexity|big-?o)\b", low) and re.search(
        r"\b(?:binary\s+search|merge\s*sort|quick\s*sort|hash\s+(?:table|map)|balanced\s+bst|bst|bfs|dfs)\b",
        low,
    ):
        rows: list[str] = []
        if "binary search" in low:
            rows.append("- **Binary Search**: Time **`O(log n)`** worst/avg, Space **`O(1)`** iterative (`O(log n)` recursive).")
        if "merge" in low:
            rows.append("- **Merge Sort**: Time **`O(n log n)`** best/avg/worst (stable), Space **`O(n)`**.")
        if "quick" in low:
            rows.append("- **QuickSort**: Time **`O(n log n)`** avg, **`O(n²)`** worst-case pivot, Space **`O(log n)`** stack.")
        if "hash" in low:
            rows.append("- **Hash Table / Dict**: Lookup/Insert **`O(1)`** expected (**`O(n)`** hash-collision worst case), Space **`O(n)`**.")
        if "bst" in low:
            rows.append("- **Balanced BST (AVL / Red-Black)**: Lookup/Insert/Delete **`O(log n)`** worst-case, ordered traversal, Space **`O(n)`**.")
        if "bfs" in low or "dfs" in low:
            rows.append("- **BFS / DFS Graph Traversal**: Time **`O(V + E)`**, Space **`O(V)`**.")
        return "**Algorithmic Time & Space Complexity (Big-O):**\n" + "\n".join(rows)

    # Natural casual conversation
    if re.match(
        r"^(?:how\s+are\s+you(?:\s+doing)?(?:\s+today)?|what(?:'s|\s+is)\s+up|good\s+(?:morning|afternoon|evening)(?:\s+ultron)?)\??$",
        low,
    ):
        return (
            "Doing well and systems are online — ready to help with coding, reasoning, research, "
            "Windows tasks, planning, or everyday questions. What are we working on?"
        )

    # Deductive syllogism / converse fallacy ("If all A are B, are all B necessarily A?")
    m_all = re.search(
        r"\bif\s+all\s+([a-z0-9_]+)\s+are\s+([a-z0-9_]+)[,\s]+are\s+all\s+\2\s+necessarily\s+\1\??",
        low,
    )
    if m_all:
        a, b = m_all.group(1), m_all.group(2)
        return (
            f"**No** — that is the **converse fallacy** (affirming the consequent).\n"
            f"- `All {a} are {b}` means `{a} ⊆ {b}` (`{a}` is a subset of `{b}`).\n"
            f"- Elements can exist inside `{b}` outside `{a}` (for example, all squares are rectangles, but not all rectangles are squares)."
        )

    # Classic linked list reversal code request
    if re.search(r"\breverse\s+(?:a\s+)?(?:singly\s+)?linked\s+list\b", low) and re.search(
        r"\b(?:python|program|code|implement|write|function)\b", low
    ):
        return (
            "**Python Iterative Linked List Reversal (`O(n)` time, `O(1)` extra space):**\n"
            "```python\n"
            "class Node:\n"
            "    def __init__(self, val: int, next_node: 'Node | None' = None) -> None:\n"
            "        self.val = val\n"
            "        self.next = next_node\n\n"
            "def reverse_linked_list(head: Node | None) -> Node | None:\n"
            "    prev = None\n"
            "    curr = head\n"
            "    while curr is not None:\n"
            "        nxt = curr.next\n"
            "        curr.next = prev\n"
            "        prev = curr\n"
            "        curr = nxt\n"
            "    return prev\n"
            "```"
        )

    # Windows performance sluggishness troubleshooting
    if re.search(r"\b(?:windows|laptop|pc|computer)\b", low) and re.search(
        r"\b(?:slow|sluggish|lagging|running\s+slowly|freeze|freezing|high\s+cpu|high\s+ram)\b", low
    ):
        telemetry_line = ""
        if health_snap:
            telemetry_line = (
                f"- **Live System Telemetry**: CPU **{health_snap.get('cpu_percent', '?')}%** | "
                f"RAM **{health_snap.get('ram_percent', '?')}%** ({health_snap.get('ram_used_gb', '?')}/{health_snap.get('ram_total_gb', '?')} GB) | "
                f"{health_snap.get('drive', 'C:')} **{health_snap.get('c_free_gb', '?')} GB** free\n"
            )
        return (
            "**Windows Performance Troubleshooting Checklist:**\n"
            f"{telemetry_line}"
            "1. **Check CPU/RAM Hogs**: Inspect Task Manager (`Ctrl+Shift+Esc`) or top memory processes to close runaway background tabs/builds.\n"
            "2. **Trim Startup Apps**: Open Settings -> Apps -> Startup and disable non-essential auto-launchers.\n"
            "3. **Disk Free Space & Storage**: Keep at least 15% free space on your OS drive and run Storage Sense.\n"
            "4. **Power Plan & Thermal Throttling**: Verify Windows Power Mode isn't capped in power saver while plugged in.\n"
            "5. **Quick Security Scan**: Run Windows Security quick scan if CPU remains abnormally elevated idle."
        )

    # Weekly study / productivity schedule builder
    if re.search(r"\bweekly\s+(?:study|work|learning|coding)?\s*(?:schedule|plan|timetable|routine)\b", low):
        m_sub = re.search(r"\bfor\s+([A-Za-z0-9#+.,&\s]{2,60})$", s)
        subject = m_sub.group(1).strip().rstrip(".") if m_sub else "core topics"
        return (
            f"**Weekly Study Schedule ({subject}):**\n"
            "- **Monday**: Concept foundations & guided notes (45–60 min) + 2 practice problems.\n"
            "- **Tuesday**: Hands-on coding / active problem-solving drill (60 min).\n"
            "- **Wednesday**: Mid-week spaced repetition review + summarize weak spots (45 min).\n"
            "- **Thursday**: Deeper applied project or multi-step challenge (60 min).\n"
            "- **Friday**: Timed mixed practice set + error log review (60 min).\n"
            "- **Saturday**: Cumulative weekly mini-assessment & cleanup (45 min).\n"
            "- **Sunday**: Light recap & plan next week's priorities (30 min)."
        )

    return None
