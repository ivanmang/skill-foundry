# E1. Standardized Workflow & Pi Agent Skill

## 1. Purpose & Scope

### 1.1 What This Skill Does

This skill is the **runtime carrier and routing brain** for all DV121 PTO-ISA AI agent skills. It provides three layers:

1. **Workflow Standardization** — unified task intake, decomposition, and dispatch rules across C code and PTO-ISA development contexts
2. **Skill Trigger Mechanism** — a deterministic routing layer that maps user intent to the correct skill (A1-A6, B1-B4, C1-C3, D1-D4, E2-E3) with minimal ambiguity
3. **Pi Agent Framework** — an agent execution shell with guardrails, token budget enforcement, and dead-loop protection hooks

### 1.2 Why It Exists

**Problem:** Without standardization, the agent requires manual intervention for each task type:

- Kernel authoring paths (AscendC, PTO tile, handwritten CCE VF, `.pto` asm) share one compiler/simulator stack but diverge in sync model, golden method, and B3 applicability (§2.2)
- Performance analysis needs manual reminders to calculate IPC, UB bandwidth, EX utilization
- No single entry point — engineers must know which skill to invoke
- Skills are triggered ad-hoc, causing token waste and inconsistent results

**Solution:** A single routing skill that intercepts all DV121 requests, classifies the task type, selects the right workflow, enforces guardrails, and dispatches to the specialized skill.

### 1.3 Relationship to Existing Infrastructure

This skill extends the existing `npu_skills` `SKILL.md` routing system and `workflows/orchestrator.md` pattern, and is realized on the **pi** agent runtime (configured to use CANNBot's model gateway):

```
Existing:  SKILL.md → Quick Routing Guide → Specialized Agent
                              ↓
DV121:     E1 Pi Agent → DV121 Task Classifier → DV121 Skill Router → Specialized Skill
                    ↑                                                           ↓
                    └──────────────── E2 Dead-Loop Monitor / E3 Audit ──────────┘

Runtime:   pi --print --provider cannbot --model <model> --tools bash,read "task..."
 (per-task process,                                                                 │
  no server needed)   parallel dispatch = multiple pi processes concurrently ───────┘
```

**Why pi, not CANNBot's own `cannbot run` (verified against cannbot 1.1.2 + pi 0.81.1, same CANNBot gateway):** Both runtimes reach the same CANNBot models, so the choice is about the *harness*, not the backend. CANNBot-pure is *viable* — it supports custom primary agents (`cannbot agent create --mode primary`), `SKILL.md` discovery (agent-driven via the `skill` tool, Claude-Code-style), `AGENTS.md` auto-load from cwd, a native `task` tool for subagent delegation, native `doom_loop` detection, and richer token stats (cache read/write breakdown). The decision rests on three evidence-based factors, not a blanket "CANNBot is broken":

| Factor | pi | CANNBot-pure | Evidence |
|---|---|---|---|
| **Headless latency** | **2.6–3.7s** (`--no-session`) | 5.7–10.9s (even `--pure`, explicit fast model) | timed: `pi --print` vs `cannbot run` "say OK", 3 runs each |
| **System-prompt weight** | ~1,011 input tokens | ~6,321 input tokens (permission rules + 10 tool defs + agent descriptions) | parsed from `--mode json` / `--format json` usage |
| **Per-call overhead** | none (`--no-session` = ephemeral) | DB session write per call (600MB `opencode.db`) | `~/.local/share/opencode/opencode.db` |

DV121's core priority ordering is **Accuracy > Speed > Token Use** (§8.3): correctness of output is paramount; speed (latency) is the secondary optimization target; token consumption is advisory/last. Pi is **2–3× faster per call** with a **6× lighter system prompt** — serving the speed priority for a headless dispatcher running many parallel tasks. Pi is configured to use CANNBot's OpenAI-compatible gateway (`https://cannbot.hicann.cn/gateway/compatible-mode/v1`) via `~/.pi/agent/models.json`, so the same CANNBot models and budget apply.

**CANNBot-pure limitations that reinforce (but are not the primary reason for) the choice:** (a) `cannbot serve` + `cannbot run --attach` is broken in 1.1.2 — the `--attach` client returns `{"type":"error"}` and exits 1 after the server logs `event connected`; (b) `cannbot run --agent <subagent>` falls back to the default agent (`! agent "explore" is a subagent, not a primary agent. Falling back to default agent`) — subagents are reachable only via the `task` tool from a primary agent, not via `--agent`. Neither blocks CANNBot-pure (custom *primary* agents dispatch fine; standalone `cannbot run` works), but both narrow its headless surface. The migration path (if ever needed): convert the 16 `SKILL.md` files to `~/.config/opencode/skills/`, convert the E1 router to a primary agent, and accept agent-driven `skill`-tool loading + the latency tax. No reason to pay that tax today.

**Note on `doom_loop`:** CANNBot's native `doom_loop` permission (`cannbot agent list` confirms `{"permission":"doom_loop","action":"ask"}` on every built-in agent) is a real advantage of CANNBot-pure — but since DV121 runs on pi, that detector is unavailable and E2 must operate at the wrapper level (§4.4/§4.6.4).

**pi natively supports sessions + subagent hand-offs (no cannbot needed).** Verified against pi 0.81.1 + pi-subagents (registered in `~/.pi/agent/settings.json` `packages: [npm:pi-subagents]`), both working in headless `--print` mode:

| Capability | Mechanism | Verification |
|---|---|---|
| **Long collaborative sessions** | `pi --print --continue --session <id>` — sessions persist to `~/.pi/agent/sessions/`, full context retained across separate process invocations | a secret stored in one process was recalled in the next |
| **Subagent hand-offs** | the `subagent` tool (8 builtin agents: scout/planner/worker/reviewer/context-builder/researcher/delegate/oracle) with `chain`/`parallel`/`fork`/`intercom` modes — all functional headless | a `delegate`→`delegate` chain relayed `STEP1-DONE`→`STEP2-RECEIVED` via `{previous}` |

This means DV121's two advanced needs — iterative multi-turn refinement (GENERATE: generate→fix→optimize) and agent-to-agent hand-off pipelines (B1→D1→B3→A6) — are served by pi *natively*, with no migration to cannbot. The dispatch wrapper (§4.6.4) exposes three modes accordingly: **single** (stateless one-shot, `--no-session`), **session** (`--save-session` / `--continue --session <id>` for multi-turn memory), and **chain** (native `subagent` tool for hand-offs, with a deterministic `sequence` fallback that threads `{previous}` via repeated `--skill` calls). See §4.6.4 and the `chains/generate-operator.json` workflow (§5.4).

### 1.4 Token Budget Assumption (Revised)

The original requirement assumed a hard 100M tokens/day ceiling. In practice the operator has access to a **CANNBot account** (OAuth credential in `~/.local/share/opencode/auth.json`) plus an **API key** (`vk-...`, usable as `x-api-vkey` against CANNBot's gateway). The CANNBot gateway proxies to DashScope (Alibaba Cloud) for model inference, so the effective budget is the CANNBot account's quota plus any DashScope-side limits.

Consequences for this skill's design:

- **Token budget enforcement is advisory, not blocking.** Per-skill limits are tracked for cost visibility and anomaly detection, but a skill is never halted solely for exceeding a daily cap.
- **Script-first preprocessing (Sections 8.4–8.6 of the summary) is deprioritized for token savings**, though it is still valuable for the secondary bottleneck: model round-trip *latency*. Pre-packaged single-call prompts remain a key speed optimization.
- **Model selection serves accuracy first, speed second.** The dispatcher picks the model per task type: fast models for routing/simple analysis/pattern-matching where correctness is not at risk; reasoning/heavy models for correctness-critical tasks (operator generation, golden generation, .so analysis) even if slower. Pi is configured with 5 CANNBot models (`~/.pi/agent/models.json`): `qwen3.6-plus` and `qwen3.7-max` are fast, low-overhead models (~3-6s round-trip; both are flagged `reasoning:false` in `models.json`, though the CANNBot gateway still emits a `reasoning_content` stream for `qwen3.6-plus` in practice); `glm-5.2` and `deepseek-v4-pro` are slower reasoning models.
- **No multi-key pooling is needed.** A single CANNBot credential suffices; the gateway handles load balancing across upstream providers.

---

## 2. Architecture

### 2.1 Three-Layer Design

```
┌─────────────────────────────────────────────────────────────────────┐
│                        Layer 1: Task Intake                          │
│                                                                     │
│  User Request → Intent Classification → Task Type Tagging           │
│                                                                     │
│  Task Types:                                                        │
│    [WRITE_C]  [WRITE_PTO_ISA]  [WRITE_VMI]  [DEBUG]  [PROFILE]      │
│    [BENCH]    [COMPARE]        [GENERATE]   [AUDIT]                 │
├─────────────────────────────────────────────────────────────────────┤
│                     Layer 2: Workflow Router                         │
│                                                                     │
│  Task Type + Context → Skill Selection → Pre-condition Check        │
│                                                                     │
│  Routing Rules:                                                     │
│    WRITE_PTO_ISA + correctness → B1 (Golden) → B3 (CV Sync)         │
│    WRITE_PTO_ISA + performance → A1 (MoE Loop) / A6 (Unified Perf)  │
│    DEBUG + timing → B2 (Timing Correlation) → B4 (.so Hook)         │
│    PROFILE → A6 (Unified Perf Entry) → A3 (Roofline)                │
│    BENCH → A4 (Microbench) / C1 (Coverage)                          │
│    COMPARE → A5 (SIMT-GPU) / D1-D4 (Business Ops)                   │
│    GENERATE → D1-D4 (Business Ops) + B1 (Golden) + A6 (Perf)        │
│    AUDIT → E3 (Agent Audit)                                         │
├─────────────────────────────────────────────────────────────────────┤
│                    Layer 3: Execution Shell (Pi Agent)               │
│                                                                     │
│  Pre-packaged Prompt Assembly → Single LLM Call →                   │
│  Output Validation → Token Accounting → Cache Update                │
│                                                                     │
│  Guardrails:                                                        │
│    - Iteration cap: 8/task (dispatcher-enforced)                    │
│    - Token guidance: advisory per-call, not hard-capped             │
│    - Dead-loop detection: E2 at wrapper level (pi has none)         │
│    - Output schema validation before returning to user              │
│    - Automatic issue filing for model/compiler defects              │
└─────────────────────────────────────────────────────────────────────┘
```

### 2.2 Kernel Authoring Path Divergence

The divergence is **not** a binary "C code vs PTO-ISA" split. AscendC, PTO tile intrinsics, handwritten CCE VF, and `.pto` assembly are points on a single **abstraction spectrum** that all lower through the CANN/bisheng compiler to the same PTO-ISA IR and the same simulator/hardware (`ascendc/INDEX.md`: AscendC "is compiled through the CANN compiler → PTO-ISA assembly pipeline"; `case-writing/INDEX.md` "Two Authoring Levels"). VMI is a **separate IR**, not a peer of PTO-ISA on this spectrum. The router classifies by *abstraction level* (which determines sync model, golden method, B3 applicability) and *run target* (sim vs board) — not by language family.

| Aspect | AscendC (adv/basic/micro_api) | PTO tile intrinsics (Level 1) | Handwritten CCE VF (Level 2) | `.pto` assembly (regression path) |
|---|---|---|---|---|
| **Lowers to** | PTO-ISA assembly | PTO-ISA (compiler emits VF + sync) | CCE intrinsics → PTO-ISA | (is PTO-ISA asm) |
| **Build** | cmake + bisheng_compiler → `.so` (board) / sim binary | cmake `pto_vec_st` + bisheng → sim binary (run under camodel simulator) | same as PTO tile | `ptoas` → `*-pto.cpp` → bisheng → binary |
| **Test** | gtest + board / `msprof op` | gtest (`TEST_F`) + `run_st.py` (sim) | same as PTO tile | pto-as regression harness |
| **Debug** | `msprof op`, `trace.json`, runtime logs | sim dumps (275+ types), `core0_summary_log` | same + `rvec_pv.dump` | ptoas pass dumps |
| **Perf** | `msprof op`, `trace.json` | `core0_summary_log` PMU: `rvec_veccore0_simd_busy_cycle` (incl. icache prefetch), `vf_real_execute_time` (excl.) | same as PTO tile | — |
| **Sync** | compiler-managed | author-declared (`Event<>`/PIPE flags), compiler-implemented (ptoas emits set_flag/wait_flag) | **manual** `set_flag`/`wait_flag` | ptoas auto-inserts (`PTOInsertSync` pass) |
| **Golden** | numpy + AscendC ref API / CPU sim | numpy (ISA spec); matmul → L0A/L0B/L0C | same as PTO tile | — |
| **B3 CV-sync check** | not applicable (compiler-managed) | **applies** (author can omit a dependency; B3 checks for missing Event<>/PIPE before runtime) | **applies** (manual sync) | not applicable (ptoas auto-inserts sync) |

Notes:
- `ptoas` emits `*-pto.cpp` (`pto-as/pass-analysis/README.md`, `ptoas-e2e-incore-regression.md`), **not a binary** — a subsequent bisheng step produces the binary. The earlier "PTO-ISA → `ptoas` → binary" cell was wrong. ptoas operates on `.pto` text (a compiler intermediate emitted by PyPTO, `pypto/ptoas_e2e_pipeline.md`); the C++ PTO-intrinsic path (`author.md`) enters at `.cpp`, upstream of the ptoas `.pto`→`.cpp` stage, so PTO-tile/CCE-VF authoring does not invoke ptoas.
- `msprof op` / `trace.json` profile **simulator-built** PTO/CCE binaries (`performance/msprof-simulator-profiling.md`), not a C-exclusive path.
- `gdb` is dropped — no workflow file references it.
- "single-commit timing correlation" is a **B2 timing/debug** technique (req B2: "add barrier after each pto-isa op… debug PV"), **not a correctness check**; moved out of the Correctness row. Correctness = B1 output diff for all levels.
- L0A/L0B/L0C golden is **matmul/cube-specific** (req B1: "for matmul under specific tiling… expected output in L0C"), not general PTO-ISA.
- **VMI** (separate IR): build via VMI toolchain; perf via PMU counters; golden numpy (ISA spec); sync compiler-managed. Routed as WRITE_VMI (§5.6), not a column above. *(Test framework for VMI is not yet documented in the repo — `c3-vmi-vector.md` is a Phase-2 stub; assume the VMI toolchain harness, do not presume `pto_vec_st`/`run_st.py` without verification.)*

**Routing decision tree** (task-type leaf names kept stable for §2.1/§3.1/§6.2; the B3 applicability fix is the material change):

```
User says "write a kernel" → classify by abstraction level (all lower to PTO-ISA via bisheng):
  ├─ AscendC (compiler-managed sync) → WRITE_C (AscendC) path
  │    ├─ Need golden? → B1 (AscendC ref API / CPU sim)
  │    ├─ Sync check? → B3 NOT applicable (compiler-managed)
  │    └─ Need perf? → A6 (msprof op / trace.json, board or sim)
  │
  ├─ PTO tile intrinsics, Level 1 (author-declared sync; compiler-implemented) → WRITE_PTO_ISA path
  │    ├─ Need golden? → B1 (ISA spec; matmul → L0A/L0B/L0C)
  │    ├─ Sync check? → B3 APPLIES (author may omit an Event<>/PIPE dependency; B3 checks pre-runtime)
  │    └─ Need perf? → A6 (core0_summary_log PMU) → A3 (Roofline)
  │
  ├─ Handwritten CCE VF, Level 2 (manual sync) → WRITE_C (CCE-VF) path
  │    ├─ Need golden? → B1 (ISA spec)
  │    ├─ Sync check? → B3 APPLIES (manual set_flag/wait_flag verification)
  │    └─ Need perf? → A6 (core0_summary_log PMU + rvec_pv.dump) → A3 (Roofline)
  │
  └─ VMI (separate IR, not on the PTO-ISA spectrum) → WRITE_VMI path
       ├─ Need rooftop? → C3 (VMI Vector) → A3 (Roofline)
       └─ Need regression? → C2 (Yellow Zone)

  `.pto` text assembly (ptoas) is a compiler/regression path, not a WRITE task type.
```

---

## 3. Skill Trigger Mechanism

### 3.1 Intent Classification Rules

The Pi Agent classifies user intent using keyword + context matching:


| Intent Keywords                               | Task Type                | Primary Skill                | Secondary Skills |
| --------------------------------------------- | ------------------------ | ---------------------------- | ---------------- |
| "write", "generate", "create" + "kernel"      | WRITE_PTO_ISA or WRITE_C | workflows/author.md (D1-D4 only for SFA/Low-bit FA/Inference FA/MLA) | B1, B3           |
| "debug", "wrong output", "mismatch"           | DEBUG                    | workflows/debugger.md        | B1, B2, B3       |
| "slow", "performance", "IPC", "bottleneck"    | PROFILE                  | A6                           | A1, A3, A4       |
| "benchmark", "sweep", "throughput"            | BENCH                    | A4 / workflows/runner.md     | C1               |
| "compare", "vs", "baseline"                   | COMPARE                  | A5 / workflows/comparator.md | D1-D4            |
| "regression", "yellow zone", "v121", "v200"   | REGRESSION               | C2                           | C1               |
| "coverage", "redundant", "minimize"           | COVERAGE                 | C1                           | -                |
| "audit", "hallucination", "workaround"        | AUDIT                    | E3                           | E2               |
| "MoE", "loop", "unroll", "double issue"       | MOE_PERF                 | A1                           | A3, A6           |
| "CA model", "reverse engineer", ".so hook"    | CA_REVERSE               | A2                           | B4               |
| "golden", "expected output", "L0C"            | GOLDEN                   | B1                           | -                |
| "timing", "correlate", "barrier", "PV"        | TIMING                   | B2                           | B4               |
| "CV sync", "set flag", "wait flag", "overlap" | CV_SYNC                  | B3                           | -                |
| "SFA", "flash attention"                      | SFA                      | D1                           | A6, B1           |
| "MLA"                                         | MLA                      | D4                           | A6, B1           |
| "roofline", "theoretical", "latency table"    | ROOFLINE                 | A3                           | C3               |

> **Task-type taxonomy:** The 9 types in §2.1 Layer-1 (WRITE_C, WRITE_PTO_ISA, WRITE_VMI, DEBUG, PROFILE, BENCH, COMPARE, GENERATE, AUDIT) are the **canonical `task_type`** values emitted by `classify_intent()` and used in the §6.2 output contract. The finer-grained labels above (MOE_PERF, CA_REVERSE, GOLDEN, TIMING, CV_SYNC, SFA, MLA, ROOFLINE, REGRESSION, COVERAGE) are **intent keywords** that map *to* the 9 canonical types — they disambiguate routing but are not themselves `task_type` values. `ROUTING_TABLE` keys on the 9 canonical types.

### 3.2 Pre-condition Check

Before dispatching to a skill, the Pi Agent verifies:

```
1. Environment: Is ASCEND_HOME_PATH set? Is .venv activated?
2. SoC target: a2a3 or a5? (default a5)
3. Zone: blue zone or yellow zone?
4. Inputs: Does the target skill have its required inputs?
5. Dependencies: Are dependency skills already completed?
6. Provider: Is pi configured with CANNBot gateway? (`pi --list-models cannbot`)
7. Cache: Has this exact analysis been cached?
```

### 3.3 Dispatch Protocol

```python
# Pseudocode for Pi Agent dispatch logic (a shell/python wrapper around `pi --print`)
def pi_agent_dispatch(user_request):
    # Step 1: Classify intent
    task_type = classify_intent(user_request)
  
    # Step 2: Select primary skill
    primary_skill = ROUTING_TABLE[task_type]["primary"]
    secondary_skills = ROUTING_TABLE[task_type]["secondary"]
  
    # Step 3: Pre-condition check
    preconditions = check_preconditions(primary_skill)
    if not preconditions.ok:
        return ask_user(preconditions.missing_items)
  
    # Step 4: Assemble pre-packaged prompt (single large call)
    prompt = assemble_prompt(
        skill=primary_skill,
        context=collect_context(user_request),
        cache=check_cache(primary_skill, user_request)
    )
  
    # Step 5: Select model based on task complexity (Section 4.6.3)
    model = select_model(primary_skill)  # fast model for routing, reasoning for generation
  
    # Step 6: Dispatch via pi --print (single process, no server needed).
    # pi has no --max-tokens / --max-iterations flags and NO native dead-loop
    # (doom_loop) detection — that is a CANNBot-agent feature, not a pi one.
    # Per-call iteration caps and dead-loop handling are enforced by the
    # dispatch wrapper (Section 4.6.4) and E2 at the wrapper level (Section 4.4).
    result = pi_run(
        provider="cannbot",
        model=model,                   # e.g. "qwen3.6-plus" or "glm-5.2"
        prompt=prompt,
        tools=primary_skill.tools,     # e.g. ["bash", "read"]
        mode="json",                   # structured output
        no_session=True,               # ephemeral, no session file
        skill=primary_skill.skill_file # e.g. "skills/npu_skills/dv121/b1-golden.md"
    )
  
    # Step 7: Validate output
    if not validate_output(result, primary_skill.output_schema):
        return retry_with_feedback(result.validation_errors)
  
    # Step 8: Account tokens (advisory) and update cache
    account_tokens(primary_skill, result.token_count)
    update_cache(primary_skill, user_request, result)
  
    # Step 9: Trigger secondary skills if needed (each its own pi --print process)
    for skill in secondary_skills:
        if skill.needs_execution(result):
            dispatch_secondary(skill, result)
  
    return result
```

---

## 4. Pi Agent Framework

### 4.1 Agent Execution Shell

The Pi Agent wraps every skill execution with:

```
┌──────────────────────────────────────────────────────┐
│                  Pi Agent Shell                       │
│                                                      │
│  ┌─────────┐  ┌──────────┐  ┌─────────────────────┐ │
│  │ Context │→ │ Prompt   │→ │  LLM Execution      │ │
│  │ Assembly│  │ Template │  │  (single call)      │ │
│  └─────────┘  └──────────┘  └──────────┬──────────┘ │
│                                         │            │
│  ┌──────────────────┐  ┌───────────────▼──────────┐ │
│  │ Token Accounting │← │  Output Validation       │ │
│  │ & Budget Alert   │  │  (schema check)          │ │
│  └──────────────────┘  └───────────────┬──────────┘ │
│                                         │            │
│  ┌──────────────────┐  ┌───────────────▼──────────┐ │
│  │ E2 Dead-Loop     │← │  Cache Update            │ │
│  │ Monitor Hook     │  │  & Issue Filing          │ │
│  └──────────────────┘  └──────────────────────────┘ │
└──────────────────────────────────────────────────────┘
```

### 4.2 Pre-packaged Prompt Assembly

To minimize LLM round-trips (critical for GLM5.2 speed), the Pi Agent pre-assembles context:

```python
def assemble_prompt(skill, context, cache):
    prompt_parts = []
  
    # 1. Skill definition (from SKILL.md)
    prompt_parts.append(load_skill_definition(skill))
  
    # 2. Relevant reference docs (RAG-retrieved, not full injection)
    refs = rag_retrieve(skill.reference_topics, context.query)
    prompt_parts.append(refs)
  
    # 3. User code / data (preprocessed by scripts)
    if context.has_code:
        code_summary = script_preprocess(context.code)
        prompt_parts.append(code_summary)
  
    # 4. Cached previous analysis (if incremental)
    if cache.hit:
        prompt_parts.append(cache.previous_result)
        prompt_parts.append(context.diff_from_cache)
  
    # 5. Output schema (enforce structured output)
    prompt_parts.append(skill.output_schema_template)
  
    return "\n---\n".join(prompt_parts)
```

### 4.3 Token Budget Tracking (Advisory)

Token limits are **tracked for visibility, not enforced as hard blocks**. The CANNBot gateway proxies to DashScope; quota is managed upstream. The dispatcher logs per-skill, per-model token usage from pi's JSON output for dashboard reporting and anomaly detection.

```python
# Per-skill token *guidance* (from Section 8.1 of summary) — advisory, not blocking
TOKEN_GUIDANCE = {
    "A1": {"per_call": 150_000, "daily_guidance": 1_500_000},
    "A2": {"per_call": 200_000, "daily_guidance": 1_000_000},
    "A3": {"per_call":  80_000, "daily_guidance":   400_000},
    "A6": {"per_call":  80_000, "daily_guidance":   800_000},
    "B1": {"per_call":  60_000, "daily_guidance":   300_000},
    "B2": {"per_call": 150_000, "daily_guidance":   750_000},
    "D1_D4": {"per_call": 200_000, "daily_guidance": 800_000},
    # ... (full table from Section 8.1)
}

# Model selection by task complexity — serves Accuracy > Speed > Token Use (§8.3).
# Correctness-critical tasks use reasoning/heavy even if slower; fast only where
# correctness is not at risk (routing, static analysis, log scanning, dedup).
# Configured in ~/.pi/agent/models.json via CANNBot gateway.
MODELS = {
    "fast":      "qwen3.6-plus",    # ~3-6s; reasoning:false in config, but gateway emits reasoning_content
    "balanced":  "qwen3.7-max",     # ~3-6s; reasoning:false in config, stronger than plus
    "reasoning": "glm-5.2",         # reasoning, 1M context
    "heavy":     "deepseek-v4-pro", # reasoning, longest context
}

# Skill -> complexity tier. AUTHORITATIVE mapping is the table in §4.6.3;
# this function is derived from it (reconciled: A1/A3 use balanced, A2 uses heavy).
SKILL_COMPLEXITY = {
    "A6": "balanced", "B1": "fast", "B3": "fast", "C1": "fast", "E2": "fast", "E3": "fast",
    "A1": "balanced", "A3": "balanced", "A4": "balanced", "A5": "balanced",
    "B2": "balanced", "C2": "balanced", "C3": "balanced",
    "D1_D4": "reasoning",
    "A2": "heavy", "B4": "heavy",
}

def select_model(skill_id):
    """Pick model based on task type. See §4.6.3 for the authoritative table."""
    return MODELS[SKILL_COMPLEXITY.get(skill_id, "balanced")]

def check_budget(skill_id):
    """Advisory only. Returns status for the dashboard; never blocks execution."""
    guidance = TOKEN_GUIDANCE[skill_id]
    used_today = token_store.get_daily_usage(skill_id)
    pct = used_today / guidance["daily_guidance"]
    if pct >= 1.0:
        return BudgetStatus.OVER_GUIDANCE  # logged, not blocking
    if pct >= 0.8:
        return BudgetStatus.APPROACHING
    return BudgetStatus.OK
```

### 4.4 Dead-Loop Protection (E2 Integration)

The Pi Agent integrates E2 dead-loop monitoring as a mandatory hook. **Important:** the `doom_loop` permission is a *CANNBot-agent* feature and does **not** exist in pi (the chosen runtime) — verified against pi 0.81.1: no `doom_loop`/dead-loop support in its docs or settings, and no `--max-iterations`/`--max-tokens` flags. Because the dispatcher runs standalone `pi --print` processes, E2 must implement detection **at the wrapper level** by scanning the JSONL event stream / dispatch log, not by relying on a native runtime detector. E2 reuses the CANNBot signature vocabulary below but operates on the wrapper's execution log:

```python
class DeadLoopMonitor:
    """E2 sub-agent: monitors Pi Agent for repetitive patterns"""
  
    SIGNATURES = {
        "same_prompt_3x": "Agent sent the same prompt 3+ times",
        "same_error_5x": "Agent hit the same error 5+ times without strategy change",
        "token_spike": "Token usage spiked >3x (ADVISORY ONLY under Accuracy > Speed > Token Use §8.3 — log/alert, do NOT halt; token is lowest priority; a legitimate deep analysis e.g. A2 .so reverse may spike correctly)",
        "no_progress_3_iterations": "Output hasn't changed in 3 iterations",
    }
  
    def check(self, execution_log):
        for sig_name, sig_desc in self.SIGNATURES.items():
            if self.detect(execution_log, sig_name):
                return InterruptReason(
                    signature=sig_name,
                    description=sig_desc,
                    action="halt_and_report_to_user"
                )
        return None
```

### 4.5 Automatic Issue Filing

When the agent detects a model/compiler defect, it must file an issue instead of silently working around it:

```python
def check_for_defects(result, skill):
    """E3 audit rule: detect model/compiler/runtime defects"""
    defect_signatures = [
        "measured latency contradicts theory model beyond tolerance",
        "simulator passes but board fails with timing error",
        "instruction throughput is lower than documented minimum",
        "CV sync flag is present but data hazard still occurs",
        "compiler generates wrong instruction (e.g., signed vshrs → unsigned shrui)",
    ]
  
    for sig in defect_signatures:
        if sig in result.findings:
            return IssueTicket(
                title=f"[{skill.id}] {sig}",
                severity="high",
                evidence=result.evidence,
                recommendation="File issue in model/compiler tracker; do not workaround"
            )
    return None
```

### 4.6 Per-Task Dispatch, Model Selection & Parallel Execution

This section defines how the Pi Agent dispatches tasks using **pi `--print`** (headless mode). There is no long-lived server — each task is a standalone `pi` process. This design was chosen after the CANNBot `cannbot serve` + `cannbot run --attach` path was found broken (see audit note in §1.3).

#### 4.6.1 Provider Configuration

Pi is configured to use CANNBot's OpenAI-compatible gateway via `~/.pi/agent/models.json`. The gateway requires two auth headers: `x-api-vkey` (the `vk-` API key) and `Authorization: Bearer` (the JWT access token from CANNBot's `auth.json`). The JWT is extracted dynamically at request time via a shell command in `models.json` so it stays fresh if CANNBot refreshes it.

```
~/.pi/agent/models.json
  └─ provider "cannbot"
       baseUrl: https://cannbot.hicann.cn/gateway/compatible-mode/v1
       api: openai-completions
       headers:
         x-api-vkey: vk-...              (static API key; also set as apiKey)
         Authorization: Bearer <jwt>     (dynamic, from CANNBot auth.json;
                                          overrides apiKey when present)
       models (reasoning flag per models.json; the gateway emits a
       reasoning_content stream even for qwen3.6-plus in practice,
       despite its reasoning:false flag):
         qwen3.6-plus    (fast, ~3-6s; reasoning:false in config)
         qwen3.7-max     (balanced, ~3-6s; reasoning:false in config)
         glm-5.1         (shorter context; configured but currently unused
                          by the §4.6.3 model-selection table — reserve)
         glm-5.2         (reasoning, 1M context)
         deepseek-v4-pro (reasoning, longest context)
```

Verify configuration: `pi --list-models cannbot`

#### 4.6.2 Per-Task Dispatch (No Server)

Each task is a standalone `pi --print` process. No server needs to be started or kept alive:

```
┌─────────────────────────────────────────────────────────────┐
│  pi --print --provider cannbot --model <model>               │
│      --tools bash,read --mode json --no-session              │
│      --skill <skill-file> "task..."                           │
│                                                               │
│  process starts → executes → returns JSON → exits            │
│  (no idle token consumption, no server to manage)             │
└─────────────────────────────────────────────────────────────┘
```

- Dispatch a single task (blocking, returns when done):
  `pi --print --provider cannbot --model qwen3.6-plus --tools bash,read --no-session "analyze MoE kernel IPC..."`
- Dispatch in parallel: run multiple `pi` processes concurrently, each in the background. Since there is no server, parallelism is just shell-level concurrency:
  ```bash
  pi --print --provider cannbot --model qwen3.6-plus --no-session "task A..." &
  pi --print --provider cannbot --model glm-5.2 --no-session "task B..." &
  wait
  ```
- Monitor usage: parse pi's `--mode json` output, which includes token counts per call. Aggregate in the dispatcher log.

#### 4.6.3 Model Selection by Task Type

Instead of key pooling, the dispatcher selects the model per task type. Model selection serves **Accuracy > Speed > Token Use** (§8.3): correctness-critical tasks use reasoning/heavy models even if slower; fast models are used only where correctness is not at risk. **This table is the authoritative model mapping; `select_model()` in §4.3 and `dispatch()` in §4.6.4 are derived from it.**

```
Task Type              Model              Rationale
─────────────────────  ─────────────────  ─────────────────────────────
Routing/classification qwen3.6-plus       LLM fallback only (primary path is rules-based keyword matching per §3.1; no LLM call by default)
CV Sync check (B3)     qwen3.6-plus       Static analysis, simple
Golden gen (B1)        qwen3.6-plus       Code generation, well-specified
Perf analysis (A6)     qwen3.7-max        Bottleneck classification — accuracy-critical (wrong type cascades to A1/A3/B3); NOT mere log summarization
Coverage min (C1)      qwen3.6-plus       Pattern clustering + dedup
Dead-loop monitor (E2) qwen3.6-plus       Log pattern scanning
Audit (E3)             qwen3.6-plus       Log scanning, pattern match
Roofline (A3)          qwen3.7-max        Calculation + reasoning
MoE perf loop (A1)     qwen3.7-max        Iterative analysis
Microbench regr (A4)   qwen3.7-max        Statistical fitting + reasoning
SIMT-GPU compare (A5)  qwen3.7-max        Comparison + attribution
Timing correlation (B2)qwen3.7-max        Complex pipeline analysis
Blue→Yellow regr (C2)  qwen3.7-max        Test execution + analysis
VMI vector (C3)        qwen3.7-max        Kernel authoring (lighter than D1-D4)
Operator gen (D1-D4)   glm-5.2            Deep reasoning, code generation
CA model reverse (A2)  deepseek-v4-pro    Longest context, .so analysis
Model .so hook (B4)    deepseek-v4-pro    .so analysis, longest context
```

All 16 specialized skills now have an explicit model mapping (previously 9; A4/A5/B2/B4/C2/C3/E2 defaulted silently to `balanced`). Stub `--complexity` flags (`a4-microbench.md` etc.) are now consistent with this authoritative table.

#### 4.6.4 Dispatch Wrapper

The dispatcher (`scripts/dispatch.py`) wraps `pi --print` with model selection, JSONL stream parsing, guardrails, and **four dispatch modes**:

| Mode | When to use | How |
|---|---|---|
| **single** (default) | Stateless one-shot tasks, parallel sweeps | `dispatch(task=...)` → `--no-session` |
| **session** | Long collaborative sessions (multi-turn refinement: generate→fix→optimize) | `dispatch(..., save_session=True)` returns `session_id`; then `dispatch(..., session_id=<id>, continue_session=True)` resumes with full memory |
| **chain** | Subagent hand-off pipelines (B1→D1→B3→A6, each step sees prior output via `{previous}`) | `dispatch_chain(steps)` → native `subagent` tool; `dispatch_sequence(steps)` = deterministic fallback that threads `{previous}` via repeated `--skill` calls |
| **parallel** | Declared-independent steps within one task (e.g. B1-golden ‖ kernel-author; A6-perf ‖ A3-roofline) | `dispatch_parallel(steps)` → fan-out N `dispatch()` calls (ThreadPoolExecutor), fan-in results. **Preconditions**: all steps marked independent; no §5-graph hard-dep edge between any pair; per-stream E2 signatures; sim runs get per-case `CAMODEL_LOG_PATH` + isolated build dirs |

> **Parallel is opt-in, not inferred.** Workflows are data-dependent chains by default; parallelism is a deliberate optimization declared in the workflow definition (§5.1/5.2/5.4 annotate the ~4 opportunities). The dispatcher refuses to fan-out if any step pair has a §5-graph hard-dependency edge (e.g. B4→A2, C1→C2, A6+B1→D1-D4).

Session and chain modes use pi's native capabilities (§1.3): `--continue --session` for memory, the `subagent` tool (8 builtin agents) for hand-offs — both verified working in headless `--print`. The wrapper's JSONL parser extracts text + usage from the final assistant `message_end` in all modes. Canonical implementation: `scripts/dispatch.py`; GENERATE-workflow driver: `scripts/generate.py` + `chains/generate-operator.json` (§5.4).

```python
import subprocess, json, time
from dataclasses import dataclass, field

# Authoritative model mapping — see §4.6.3. Canonical impl: scripts/dispatch.py
MODELS = {
    "fast":      "qwen3.6-plus",     # routing, static analysis, log scanning
    "balanced":  "qwen3.7-max",      # calculation, iterative analysis
    "reasoning": "glm-5.2",          # deep reasoning, code generation
    "heavy":     "deepseek-v4-pro",  # longest context, .so analysis
}
SKILL_COMPLEXITY = {                       # derived from §4.6.3
    "A6": "balanced", "B1": "fast", "B3": "fast", "C1": "fast", "E2": "fast", "E3": "fast",
    "A1": "balanced", "A3": "balanced", "A4": "balanced", "A5": "balanced",
    "B2": "balanced", "C2": "balanced", "C3": "balanced",
    "D1_D4": "reasoning", "A2": "heavy", "B4": "heavy",
}
MAX_ITERATIONS = 8          # dispatcher-enforced (pi has NO native iteration cap)
DEADLOOP_THRESHOLD = 3      # same tool+args repeated N times -> dead-loop (E2)

@dataclass
class DispatchResult:
    ok: bool
    text: str = ""
    usage: dict = field(default_factory=dict)   # from final assistant message_end
    stop_reason: str = None
    tool_calls: list = field(default_factory=list)
    model: str = ""
    elapsed_s: float = 0.0
    dead_loop: bool = False
    iteration_cap_hit: bool = False
    error: str = None

def dispatch(task, skill_file=None, complexity="fast", provider="cannbot",
             tools="bash,read", max_iterations=MAX_ITERATIONS,
             deadloop_threshold=DEADLOOP_THRESHOLD, timeout=3600):
    """Run one task via `pi --print`, streaming + parsing the JSONL event stream.

    pi --mode json emits a JSONL *event stream* (one JSON object per line),
    NOT a single JSON object — so we parse line-by-line and extract:
      - text      : concatenated text_delta events (assistant output)
      - usage     : the FINAL assistant `message_end` event's `usage` object
                    (intermediate events report all-zero usage; only the final
                    assistant message_end is authoritative). cost is always 0
                    because every model has cost:0 in models.json.
      - tool_calls: tool_execution_end events
      - dead-loop : E2 wrapper-level signature (same tool+args N times)
      - iter cap  : kill process once tool_calls reach max_iterations
    """
    model = MODELS[complexity]
    cmd = ["pi", "--print", "--provider", provider, "--model", model,
           "--tools", tools, "--mode", "json", "--no-session"]
    if skill_file:
        cmd += ["--skill", skill_file]
    cmd.append(task)

    res = DispatchResult(ok=False, model=model)
    t0 = time.monotonic()
    text_parts, last_usage, last_stop = [], {}, None
    tool_calls, last_sig, sig_run = [], None, 0

    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, bufsize=1)
    for line in proc.stdout:                       # stream JSONL line-by-line
        line = line.rstrip("\n")
        if not line:
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        et = ev.get("type")

        if et == "tool_execution_start":           # E2 dead-loop + iter cap
            sig = (ev.get("toolName"),
                   json.dumps(ev.get("args"), sort_keys=True, default=str))
            sig_run = sig_run + 1 if sig == last_sig else 1
            last_sig = sig
            if sig_run >= deadloop_threshold:
                res.dead_loop = True
                res.error = f"dead-loop: {sig[0]} repeated {sig_run}x"
                proc.kill(); break
            if len(tool_calls) >= max_iterations:
                res.iteration_cap_hit = True
                res.error = f"iteration cap ({max_iterations}) reached"
                proc.kill(); break
                # Accuracy-first note (§8.3): iteration cap is a TOOL-CALL guardrail, not a
                # validation limit. Correctness-critical skills (A2/B4/D1_D4) whose output
                # fails validate_output() must retry via retry_with_feedback() (§3.3 Step 7)
                # on a SEPARATE counter with a higher limit — iteration_cap_hit does NOT
                # silently return ok=False on validation failure. An iteration-cap truncation
                # is an E3-auditable accuracy miss, not a speed success.

        elif et == "tool_execution_end":
            tool_calls.append({"tool": ev.get("toolName"),
                               "error": bool(ev.get("isError", False))})

        elif et == "message_update":
            ame = ev.get("assistantMessageEvent") or {}
            if ame.get("type") == "text_delta":
                text_parts.append(ame.get("delta", ""))

        elif et == "message_end":
            msg = ev.get("message") or {}
            if msg.get("role") == "assistant":     # final assistant msg = authoritative
                if msg.get("usage"):
                    last_usage = msg["usage"]
                if msg.get("stopReason"):
                    last_stop = msg["stopReason"]

    proc.wait(timeout=30)
    res.elapsed_s = time.monotonic() - t0
    res.text = "".join(text_parts).strip()
    res.usage = last_usage
    res.stop_reason = last_stop
    res.tool_calls = tool_calls
    res.ok = (not res.dead_loop and not res.iteration_cap_hit
              and res.error is None and bool(res.text))
    return res

# Example: overnight business-operator sweep, parallel via background processes.
# Each dispatch() is a standalone pi --print process — full isolation, no server.
import concurrent.futures
ops = ["SFA", "LowBitFA", "InferenceFA", "MLA"]
with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
    futures = [pool.submit(dispatch,
                task=f"generate {op} kernel, compare vs Ascend C ops baseline",
                skill_file="skills/npu_skills/dv121/d1-d4-business-ops.md",
                complexity="reasoning") for op in ops]
    results = [f.result() for f in futures]      # list[DispatchResult]

# dispatch_parallel: fan-out for declared-independent steps WITHIN one task.
# Unlike the inter-task sweep above, this runs sibling skills concurrently and
# fans-in their results. Preconditions (enforced): no §5-graph hard-dep edge
# between any step pair; per-stream E2 signature tracking; sim builds isolated.
# Canonical use: B1-golden ‖ kernel-author (§5.1/5.4), A6-perf ‖ A3-roofline (§5.1).

def _has_hard_dep(a, b, dep_graph):
    """True if a→b or b→a is a hard dependency in the §5 graph."""
    return (a, b) in dep_graph or (b, a) in dep_graph

def dispatch_parallel(steps, max_workers=None, dep_graph=DEP_GRAPH):
    """Fan-out N independent dispatch() calls; fan-in results.

    steps: list of dicts, each a dispatch() kwargs dict + a 'skill_id' key.
    Refuses to fan-out if any pair has a §5-graph hard-dep edge (e.g. B4→A2).
    Each step gets an independent E2 signature stream (per-call, not global).
    Returns list[DispatchResult] in input order.
    """
    ids = [s["skill_id"] for s in steps]
    for i, a in enumerate(ids):
        for b in ids[i+1:]:
            if _has_hard_dep(a, b, dep_graph):
                raise ValueError(
                    f"dispatch_parallel refused: hard-dep edge {a}↔{b} "
                    f"(§5 graph). Use dispatch_chain/dispatch_sequence instead.")
    workers = max_workers or len(steps)
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(dispatch, **{k: v for k, v in s.items() if k != "skill_id"})
                   for s in steps]
        return [f.result() for f in futures]   # list[DispatchResult], input order

# §5 hard-dependency edges (authoritative; see §5 graph). Used by dispatch_parallel
# to refuse unsafe fan-out. Optional feeders (e.g. C3→A3) are NOT hard deps.
DEP_GRAPH = {
    ("B4", "A2"), ("B4", "B2"),    # B4 .so hook gates A2 + B2's Deepseek method
    ("C1", "C2"),                  # C1 coverage gates C2 regression
    ("A6", "D1"), ("B1", "D1"),    # A6+B1 gate all business operators
    ("A6", "D2"), ("B1", "D2"),
    ("A6", "D3"), ("B1", "D3"),
    ("A6", "D4"), ("B1", "D4"),
    ("E1", "E2"), ("E1", "E3"),    # E1 framework gates E2/E3
}
```

**Why per-task processes (not a long-lived server):**

1. **Simplicity** — no server to start, monitor, or restart on crash. Each `pi` process is self-contained.
2. **Parallelism** — multiple `pi` processes run concurrently with full isolation. A crash or dead-loop in one does not affect others.
3. **No idle cost** — no server consuming resources or tokens when idle.
4. **Working today** — unlike `cannbot serve` + `--attach` (broken), `pi --print` is tested and functional (3-6s round-trip with CANNBot gateway).

---

## 5. Standardized Workflow Definitions

### 5.1 WRITE_PTO_ISA Workflow

```
Step 1: [Pi Agent] Classify → WRITE_PTO_ISA
Step 2: [Pi Agent] Pre-condition check (SoC, zone, shapes, dtypes)
Step 3-4:  ‖ [B1] Generate Python golden from ISA spec   # PARALLEL (§4.6.4): golden=expected,
           ‖ [workflows/author.md] Write kernel           # kernel=actual; independent until Step 7 compare
Step 5: [B3] Static CV Sync check (set/wait flag verification)
Step 6: [workflows/runner.md] Build and run on simulator
Step 7: [B1] Compare output with golden
Step 8-9:  ‖ [A6] If perf needed → unified performance analysis   # PARALLEL: A3 needs the run (Step 6),
           ‖ [A3] If perf needed → instruction roofline        # not A6's analysis; independent
Step 10: [Pi Agent] Validate, cache, account tokens
```

### 5.2 DEBUG Workflow

```
Step 1: [Pi Agent] Classify → DEBUG
Step 2: [Pi Agent] Gather: error message, log path, kernel code, golden
Step 3: [workflows/debugger.md] Identify failure type (gold mismatch / sim crash / board-only)
Step 4: Branch by failure type:
  ├─ Gold mismatch → ‖ [B1] Verify golden   # PARALLEL (§4.6.4): all three read the same
  │                 ‖ [B3] Check CV sync    # kernel+logs but produce independent
  │                 ‖ [B2] Check timing     # diagnoses; fan-in before Step 5
  ├─ Sim crash → [workflows/debugger.md] Parse dump → minimal reproduction
  └─ Board-only → [B2] Single-commit mode → barrier isolation → PV debug  # SEQUENTIAL (B2 single-commit is inherently sequential)
Step 5: [Pi Agent] If model/compiler defect detected → file issue (E3 rule)
Step 6: [Pi Agent] Validate, cache, account tokens
```

### 5.3 PROFILE Workflow

```
Step 1: [Pi Agent] Classify → PROFILE
Step 2: [Pi Agent] Pre-process: script extracts IPC/UB/EX summary from logs
Step 3: [A6] Unified performance entry → identify bottleneck type
Step 4: Branch by bottleneck:
  ├─ Compute-bound → [A3] Instruction roofline → [A1] MoE loop if applicable
  ├─ Memory-bound → [A6] UB bandwidth analysis → bank conflict check
  ├─ Sync-bound → [B3] CV sync overhead → [B2] Timing correlation
  └─ Pipeline-bound → [A6] Pipeline bubble analysis
Step 5: [A5] If needed → NPU SIMT vs GPU comparison
Step 6: [Pi Agent] Generate report with bottleneck attribution + next experiment
Step 7: [Pi Agent] Validate, cache, account tokens
```

### 5.4 GENERATE Workflow (Business-Goal Operators)

```
Step 1: [Pi Agent] Classify → GENERATE (D1-D4)
Step 2: [Pi Agent] Confirm: operator type (SFA/Low-bit FA/Inference FA/MLA), shape, tiling
Step 3-4:  ‖ [B1] Generate Python golden from operator spec   # PARALLEL (§4.6.4): golden=expected,
           ‖ [D1-D4] Generate kernel                          # kernel=actual; independent until Step 7
Step 5: [B3] Static CV sync check
Step 6: [workflows/runner.md] Build and run
Step 7: [B1] Correctness verification
Step 8: [A6] Performance analysis → [A3] Roofline comparison
Step 9: [workflows/comparator.md] Compare with Ascend C ops baseline
Step 10: [Pi Agent] Report: similar/better/gap + bottleneck + next optimization
Step 11: [Pi Agent] Validate, cache, account tokens
```

**Automated as a subagent chain:** Steps 3–5 + 8–9 are encoded as a native pi-subagent chain in `chains/generate-operator.json` (B1 golden → D1-D4 kernel → B3 CV-sync → A6 perf → compare-baseline), each step's output flowing to the next via `{previous}`. Run it with:
```bash
python3 scripts/generate.py --operator SFA \
    --context "shape [1,32,seq=2048], dtype fp16, SoC a5, tiling 128x128" --json
# or the deterministic fallback: --mode sequence
```
Step 6 (build & run) and Step 7 (correctness verification) remain tool operations invoked between/after the chain by the caller, since they require the simulator toolchain rather than LLM reasoning.

> **Parallel optimization note (Step 3-4):** The `‖ PARALLEL` annotation above marks B1-golden and D1-D4-kernel as *conceptually* independent (both derive from the operator spec; the golden is only *consumed* at Step 7 compare, not needed to *author* the kernel). The current `chains/generate-operator.json` runs them **sequentially** — it threads B1's golden into D1-D4 via `{previous}` as helpful context. A future `dispatch_parallel` implementation (§4.6.4) could decouple them: author the kernel from the spec alone, generate the golden in parallel, and join at Step 7. This is a latency optimization, not a correctness change.

### 5.5 WRITE_C Workflow (AscendC + handwritten CCE VF)

WRITE_C covers two abstraction levels with different sync models (§2.2). Sub-classify at Step 1; branch at the sync + perf steps.

```
Step 1: [Pi Agent] Classify → WRITE_C, then sub-classify: AscendC (compiler-managed sync) OR CCE VF Level 2 (manual sync)
Step 2: [Pi Agent] Pre-condition check (SoC, zone, run target: board vs sim, toolchain: bisheng/cmake)
Step 3: [B1] Generate Python golden — AscendC: ref API / CPU sim; CCE VF: ISA spec (matmul → L0A/L0B/L0C)
Step 4: [workflows/author.md] Write kernel — AscendC API (adv/basic/micro_api) OR handwritten CCE VF in __VEC_SCOPE__
Step 5: [workflows/runner.md] Build + run — AscendC board: bisheng/cmake → .so, gtest; CCE VF sim: cmake pto_vec_st + bisheng → sim binary, run_st.py
Step 6: [B1] Compare output with golden
Step 7: [B3] CV-sync check — CCE VF ONLY (manual set_flag/wait_flag); skip for AscendC (compiler-managed)
Step 8: [A6] If perf needed — AscendC: msprof op / trace.json; CCE VF: core0_summary_log PMU (+ rvec_pv.dump) → [A3] Roofline
Step 9: [Pi Agent] Validate, cache, account tokens
```

### 5.6 WRITE_VMI Workflow

```
Step 1: [Pi Agent] Classify → WRITE_VMI
Step 2: [Pi Agent] Pre-condition check (VMI env, .venv, SoC target)
Step 3: [B1] Generate Python golden from ISA spec
Step 4: [C3] Write VMI vector kernel (raw MLIR bridging if mix CV unsupported)
Step 5: [workflows/runner.md] Build and run on simulator
Step 6: [B1] Compare output with golden
Step 7: [A3] If perf needed → instruction roofline comparison
Step 8: [C2] If regression needed → yellow zone validation
Step 9: [Pi Agent] Validate, cache, account tokens
```

### 5.7 BENCH Workflow

```
Step 1: [Pi Agent] Classify → BENCH
Step 2: [Pi Agent] Confirm: benchmark target, sweep dimensions (shape/dtype/throughput), SoC
Step 3: [workflows/runner.md] Build and run microbenchmark sweep
Step 4: [A4] Collect results, fit linear regression coefficients for end-to-end projection
Step 5: [C1] If redundancy detected → flag for coverage minimization
Step 6: [Pi Agent] Generate benchmark report (coefficients, projections, confidence intervals)
Step 7: [Pi Agent] Validate, cache, account tokens
```

### 5.8 COMPARE Workflow

```
Step 1: [Pi Agent] Classify → COMPARE
Step 2: [Pi Agent] Confirm: comparison axis (NPU SIMT vs GPU, or kernel vs Ascend C ops baseline)
Step 3: Branch by comparison type:
  ├─ SIMT vs GPU → [A5] Single-SM comparison; record toolchain source (CUDA/Triton/PyTorch/Qwen NVFP4)
  └─ Kernel vs baseline → [workflows/comparator.md] Compare with Ascend C ops
Step 4: [A6] If perf gap found → unified analysis for bottleneck attribution
Step 5: [Pi Agent] Generate comparison report (similar/better/gap + attribution)
Step 6: [Pi Agent] Validate, cache, account tokens
```

### 5.9 REGRESSION Workflow

```
Step 1: [Pi Agent] Classify → REGRESSION
Step 2: [Pi Agent] Confirm: zone (blue→yellow), feature set (v121/v200 new features)
Step 3: [C1] Verify ISA coverage testcases exist for targeted features
Step 4: [C2] Validate correctness model in blue zone first
Step 5: [C2] Run yellow zone regression with new features enabled
Step 6: [Pi Agent] Generate regression report (new feature validation results, failures)
Step 7: [Pi Agent] If model/compiler defect detected → file issue (E3 rule)
Step 8: [Pi Agent] Validate, cache, account tokens
```

### 5.10 COVERAGE Workflow

```
Step 1: [Pi Agent] Classify → COVERAGE
Step 2: [Pi Agent] Confirm: coverage scope (ISA op, dtype, mode)
Step 3: [C1] Script-cluster existing benchmarks by latency + function signature
Step 4: [C1] LLM judges boundary cases; identify redundant testcases
Step 5: [C1] Produce minimal coverage testcase set + coverage matrix
Step 6: [Pi Agent] Generate coverage report (minimal set, redundant list, matrix)
Step 7: [Pi Agent] Validate, cache, account tokens
```

### 5.11 AUDIT Workflow

```
Step 1: [Pi Agent] Classify → AUDIT
Step 2: [Pi Agent] Gather: agent execution logs, decision logs, issue tracker state
Step 3: [E3] Script-collect statistics (token usage, repetition patterns, workaround count)
Step 4: [E3] LLM qualitative analysis: detect hallucinations, unsupported claims, workaround masking
Step 5: [E2] Cross-check dead-loop incidents from monitor logs
Step 6: [E3] Generate audit report (hallucination cases, guardrail recommendations, missed issue reports)
Step 7: [Pi Agent] If model/compiler defect was masked → file issue (E3 rule)
Step 8: [Pi Agent] Validate, cache, account tokens
```

---

## 6. Input/Output Contracts

### 6.1 Input Contract

The Pi Agent accepts:

```yaml
request:
  text: "string"                    # User's natural language request
  files: ["path/to/file"]          # Optional: code, logs, configs
  soc: "a5" | "a2a3"               # Optional: default a5
  zone: "blue" | "yellow"          # Optional: default blue
  skill_hint: "A1" | "B3" | ...   # Optional: user-specified skill
  token_guidance_override: int     # Optional: override per-skill advisory guidance
```

### 6.2 Output Contract

Every Pi Agent response includes:

```yaml
response:
  task_type: "WRITE_C" | "WRITE_PTO_ISA" | "WRITE_VMI" | "DEBUG" | "PROFILE" | "BENCH" | "COMPARE" | "GENERATE" | "AUDIT"  # 9 canonical types (§2.1); §3.1 keywords map to these
  skills_used: ["B1", "B3", "A6"]
  result:
    summary: "string"
    details: "string"
    artifacts: ["path/to/output"]
  evidence:
    commands_run: ["python3 tests/script/run_st.py ..."]
    logs_read: ["core0_summary_log"]
    cache_hit: false
  token_usage:                     # parsed from pi --mode json (final assistant message_end)
    this_call: 1555                # totalTokens = input + output + reasoning
    input: 1538
    output: 17
    reasoning: 11
    cost: 0.0                      # always 0 (all models cost:0 in models.json)
    daily_total: 2300000           # advisory, aggregated by dispatcher
    daily_guidance: 1500000        # per-skill advisory guidance (A1), NOT a hard cap
    guidance_pct: 153.3
  next_action: "string"             # Exactly one recommended next step
  issues_filed: []                  # Model/compiler defects detected
  guardrail_status: "ok"            # or "dead_loop_detected", "budget_alert"
```

---

## 7. Implementation Plan

### 7.1 Phase 1: Skeleton + Pi Runtime (July W3-W4, 2-3 PD)

- [X]  Create `skills/npu_skills/dv121/SKILL.md` with DV121 routing table
- [X]  Create `skills/npu_skills/dv121/INDEX.md` with skill directory
- [X]  Define intent classification keyword table (Section 3.1) — mirrored in `SKILL.md`
- [X]  Create placeholder for all 16 specialized skills in `dv121/` directory (A1-A6, B1-B4, C1-C3, D1-D4 combined, E2-E3)
- [X]  Integrate with existing `npu_skills/SKILL.md` applyTo rules (added `**/dv121/**`)
- [X]  **Configure pi provider** (`~/.pi/agent/models.json`) with CANNBot gateway; verify with `pi --list-models cannbot`
- [X]  **Verify pi --print round-trip**: `pi --print --provider cannbot --model qwen3.6-plus --no-session "reply OK"` (tested: 3s)
- [X]  **Verify pi --print with tools**: `pi --print --provider cannbot --model qwen3.6-plus --tools bash,read "read file..."` (tested: 6s)
- [X]  **Build dispatch wrapper** (Section 4.6.4): `scripts/dispatch.py` — JSONL-aware, extracts usage from final assistant `message_end`, dispatcher-enforced iteration cap + E2 dead-loop detection. **Three modes**: single (stateless), session (`--save-session`/`--continue --session` for multi-turn memory), chain (native `subagent` tool hand-offs + deterministic `sequence` fallback). Verified: session recalls across processes, native chain relays `{previous}` step-to-step.
- [X]  **GENERATE workflow as subagent chain** (§5.4): `chains/generate-operator.json` (B1→D1-D4→B3→A6→compare) + `scripts/generate.py` driver

### 7.2 Phase 2: Core Router (August W1-W2, 2-3 PD)

- [ ]  Implement kernel authoring path divergence logic (abstraction spectrum: AscendC / PTO tile / CCE VF / `.pto` asm; sub-classify sync model + B3 applicability per §2.2)
- [ ]  Build pre-condition check pipeline (env, SoC, zone, inputs)
- [ ]  Create pre-packaged prompt assembly templates for top 4 skills (A1, A6, B1, B3)
- [ ]  **Advisory token tracking** (visibility only, not blocking) wired into the dispatch wrapper; parse token counts from pi `--mode json` output
- [ ]  Add dead-loop detection hooks (E2 integration point) per dispatch call
- [ ]  **Validate parallel dispatch**: run 2+ `pi --print` processes concurrently; confirm throughput gain and isolation

### 7.3 Phase 3: Guardrails & Audit (November W2-W3, 2-3 PD)

- [ ]  Implement output schema validation for each skill
- [ ]  Add automatic issue filing for model/compiler defects
- [ ]  Integrate E3 audit rules (hallucination detection, workaround masking)
- [ ]  Create Pi Agent execution log format for E3 auditing

### 7.4 Total Effort: 5-7 PD (down from original 7-10 PD)

Switching from `cannbot serve` (broken `--attach`, subagent limitations) to `pi --print` (working, no server needed) eliminates the headless runtime setup and sub-agent topology work. The remaining effort is the skill skeleton (markdown) + dispatch wrapper (Python script). This aligns with the 5-8 PD estimate in `dv121-skills-requirement-summary-en.md` Section E1.

---

## 8. Success Metrics


| Metric                       | Target                                              | Measurement                                                       |
| ---------------------------- | --------------------------------------------------- | ----------------------------------------------------------------- |
| Routing accuracy             | >90% correct skill selection on first try           | E3 audit sampling                                                 |
| Output correctness           | 100% validated against skill output schema before return; validation failures trigger retry (no accuracy-for-speed tradeoff) | `dispatch.py` validation log; E3 audit |
| Average round-trips per dispatch call | ≤2 LLM calls per dispatch call (guideline, yields to accuracy — retries for validation failure are expected and allowed) | Token accounting log |
| Round-trip latency           | <10s for fast-model tasks, <60s for reasoning       | Dispatch wrapper timing                                           |
| Token budget adherence       | Advisory tracking; no silent overruns               | `dispatch.py`: final assistant `message_end` usage (JSONL-parsed) |
| Parallel throughput          | ≥2`pi --print` processes running concurrently      | Dispatch wrapper log                                              |
| Dead-loop incidents          | 0 unresolved dead-loops                             | E2 monitor log                                                    |
| Defect filing rate           | 100% of detected model/compiler defects filed       | Issue tracker correlation                                         |
| Workflow coverage            | All 16 specialized skills routable through Pi Agent | Routing table completeness                                        |

---

## 9. Relationship to Other Skills


| Skill                     | Relationship                                                                                                                                                             |
| ------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| **A1-A6** (Performance)   | Pi Agent routes to these; pre-packages context; enforces token budget                                                                                                    |
| **B1-B4** (Correctness)   | Pi Agent sequences B1→B3 before execution; B2/B4 after if debugging                                                                                                     |
| **C1-C3** (Coverage)      | Pi Agent routes coverage queries; C2 requires C1 pre-condition                                                                                                           |
| **D1-D4** (Business Ops)  | Pi Agent orchestrates full GENERATE workflow (B1→D→B3→run→A6→compare)                                                                                               |
| **E2** (Dead-Loop)        | E2 is a mandatory hook inside Pi Agent execution shell                                                                                                                   |
| **E3** (Audit)            | E3 audits Pi Agent execution logs periodically                                                                                                                           |
| **Existing `npu_skills`** | Pi Agent extends`SKILL.md` routing; delegates to `workflows/author.md`, `workflows/runner.md`, `workflows/debugger.md`, `workflows/comparator.md` for existing workflows |

---

## 10. Open Questions


| Question                                                                        | Owner        | Resolution needed by                                                                                                                                                                                                                                                                                                                                                                               |
| ------------------------------------------------------------------------------- | ------------ | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| ~~Should Pi Agent support multi-skill parallel execution or strictly sequential?~~ | ~~Resolved~~ | ~~Sequential by default; opt-in `parallel` mode for explicitly-marked independent steps (§4.6.4). Rationale: workflows are data-dependent chains, but B1-golden ‖ kernel-author and A6-perf ‖ A3-roofline are genuinely independent (golden=expected, kernel=actual; A3 needs the run, not A6). ~4 parallel opportunities across 3 workflows (§5.1/5.2/5.4). Guardrails: hard-dep check against §5 graph; per-stream E2 signatures; per-case build-dir isolation for sim runs. DEBUG/PROFILE branches stay sequential (exclusive by design; B2 single-commit is inherently sequential).~~ |
| How to handle conflicting skill triggers (e.g., both DEBUG and PROFILE)?        | You          | August W2                                                                                                                                                                                                                                                                                                                                                                                          |
| ~~Should token budget be shared across skills or per-skill?~~                   | ~~Resolved~~ | ~~Section 1.4: single CANNBot credential; per-skill tracking is advisory only~~                                                                                                                                                                                                                                                                                                                    |
| What is the canonical issue filing format and tracker?                          | Jinlin       | September W1                                                                                                                                                                                                                                                                                                                                                                                       |
| Should Pi Agent cache be persisted across sessions or per-session only?         | You          | September W2                                                                                                                                                                                                                                                                                                                                                                                       |
| ~~Cache key must be content-hashed, not request-text-hashed~~ | ~~Resolved (design)~~ | ~~Under Accuracy > Speed > Token Use (§8.3), a cache hit returns prior results without re-running — a stale cache is an accuracy risk. The cache key MUST hash input CONTENT (kernel source, log file, ISA spec version), not just the request text, so a changed kernel invalidates the cache. Implementation detail still TBD with the cache persistence question above.~~ |
| ~~How many borrowed keys are reliably available?~~                              | ~~Resolved~~ | ~~Not needed — single CANNBot credential via pi models.json~~                                                                                                                                                                                                                                                                                                                                     |
| ~~Should the headless dispatcher auto-restart on crash (systemd unit)?~~        | ~~Resolved~~ | ~~Not applicable — no server; each `pi --print` is a standalone process~~                                                                                                                                                                                                                                                                                                                         |
| ~~Does pi `--mode json` output token usage in a stable schema for accounting?~~ | ~~Resolved~~ | ~~YES: the final assistant `message_end` event carries `usage.{input,output,reasoning,totalTokens,cost}`. Intermediate events report all-zero usage; only the final assistant `message_end` is authoritative. `cost` is always 0 (all models have `cost:0` in `models.json`). `--mode json` emits a JSONL event stream (not a single JSON object), so the wrapper parses line-by-line (§4.6.4).~~ |
| How is `{previous}` threaded in `sequence`-mode chains — string substitution into the next step's task template, or appended context? What size cap for long prior outputs (e.g. a generated kernel fed into B3)? | You | August W2 |
| What is the E2/E3 execution-log format? (§7.3 [ ]) — `dispatch.py` must emit a structured record per dispatch for E2 dead-loop scanning and E3 auditing; format is unbuilt | You | September W1 |
| Who refreshes the CANNBot JWT in `auth.json` when it expires? (§4.6.1 reads it dynamically but no refresh trigger is defined; long `session`/`chain` runs will hit stale tokens) | You | August W2 |
| What is the per-skill output schema for `validate_output()`? (§7.3 [ ]) — all 16 skill stubs lack schemas; output validation cannot run until defined | You | Phase 2 |
