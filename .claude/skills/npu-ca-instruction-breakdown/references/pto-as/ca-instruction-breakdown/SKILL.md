---
name: ca-instruction-breakdown
description: >
  Use for CA-model (cycle-accurate simulator) instruction-level analysis of CCE vs
  VMI/DSL vector kernels on Ascend A5 (Ascend910_9599). Produces a FULL instruction
  list with EX/SU/predicate/LD/ST/SCALAR/MTE2 counts, instruction categorization,
  dual-issue analysis, long-latency dependency stalls, and IPC/EX-IPC diagnostics
  for matched CCE↔VMI kernel pairs (same functionality, different lowering).
  Trigger keywords: instr_log.dump, RVECEX, RVECSU, PUSH_PB, EX count, SU count,
  predicate instruction, dual issue, long latency, stall, IPC, EX-IPC, instruction
  breakdown, CCE vs VMI, executed instructions, ca_instr_analysis, cce_vmi_ca_report.
  COVERS: parsing core0.veccore0.instr_log.dump (tick/ID/unit/name), RV_SEND dedup,
  VF-section extraction (PUSH_PB→VF summary), category taxonomy (vec_compute/
  vec_load/vec_store/store_desc/predicate/dma/scalar/flowctrl), dual-issue detection
  (same-tick multi-issue, EX+EX/LD+EX combos), latency from tick-gaps (EX≥4c stalls),
  overall IPC = instr_num/vf_real, EX-IPC = EX/ex_span, 2-host detached execution
  (direct ssh ecs → 144 x86_64 sim host), CANN 9.1.0 camodel + ptoas 0.59 cp312 venv.
  COMPLEMENTS: vmi-performance-analysis (roofline + vf_real gap decomposition);
  this skill is the deeper instruction-level layer (per-opcode counts + pipeline
  utilization, not just cycle totals).
---

# CA-Model Instruction Breakdown: CCE vs VMI

Full instruction-level analysis of matched CCE↔VMI kernel pairs from the Ascend CA
simulator runtime log (`core0.veccore0.instr_log.dump`). Answers **"same functionality,
different instruction breakdown — where exactly do CCE and VMI differ, and which part
has the problem?"** via EX/SU/predicate counts, dual-issue, stalls, and IPC.

> **Source match + CA analysis** (2026-08-19, CANN 9.1.0 + ptoas 0.59):
> 30 selected kernels (case0 only), **29 CA-analysis matched pairs** (1 excluded for semantic
> divergence — clippedSwigluKernel). All 29 matched pairs verified PASS on both CCE
> (GTest `ResultCmp`) and VMI (`np.allclose`). Correctness-failed cases are
> automatically excluded from all charts/stats.
>
> (`cce_vmi_ca_report*`, `*_ca_instr_analysis*`) are the current authoritative
> results — see [HOW_TO_RUN.md](HOW_TO_RUN.md).

## What this skill produces

A single merged report (`cce_vmi_ca_report.md`, 4 sections §0/§A/§1/§2):

| § | Section | Content |
|---|---|---|
| 0 | Data availability & mapping | unit→category table, metric definitions, VF-section scope note |
| A | Executive summary | A1-A7: aggregate tally, VMI/CCE EX explosion, vf_real gap, predicate diffs, stall-source (CCE PLT vs VMI VDUPS), diagnostic conclusion |
| 1 | Instruction comparison | **1a** matched pairs (CCE/VMI/Δ per instr type) · **1b** CCE-only (no VMI) · **1c** EX subcategory breakdown (arith/cast/broadcast/pred_setup/interleave/select_cmp/reduce) + MTE2 wait · **1d** pipeline detail (dual-issue width + stall chains + IPC verdict) · **1e** wIPC peek IPC (EX/LD-ST/SU per pipe + bottleneck) · **1f** compare versions (scatter charts, A vs B detail modal) · **1g** analyst conclusion (editable, highlighted, saved per-kernel) |
| 2 | Outliers + inventory | 2a top-6 outliers by vf_real · 2b long-latency opcode inventory (which instructions stall most) |

## Workflow (2-host, detached)

The sim runs on **machine 144** (x86_64, ecs-1030-cba0 — CANN 9.1.0 camodel + bisheng
+ ptoas 0.59 cp312 venv). Reached via **direct `ssh ecs`**. `pto-vmi` is the kernel source
checkout (read-only from this skill's perspective — this skill does NOT modify it).

```
local laptop ──ssh ecs──> 144 (sim host, pto-vmi checkout)
                         │                       │
                         │   1. run sims (VMI dsl + CCE small/real) → logs/run_*_logs/
                         │   2. extract analysis (ca_instr_analysis.py) → docs/*.json
                         │   3. build report (cce_vmi_ca_report.py) → docs/cce_vmi_ca_report.md
                         │
                    4. fetch docs/ → local pto-vmi/docs/
                    5. fetch_reports.sh → skill reports/ (version-controlled)
```

### Quick start (full re-run, detached on 144)

```bash
# 1. Sync this skill's scripts to 144 (alongside the pto-vmi checkout)
rsync -az npu_skills/pto-as/ca-instruction-breakdown/scripts/ \
  ecs:~/npu_skills/pto-as/ca-instruction-breakdown/scripts/

# 2. Launch CCE + VMI runs detached (30 kernels, case0 only)
ssh ecs "nohup bash ~/run_30k_cce.sh > /tmp/run_30k_cce.log 2>&1 &"
ssh ecs "nohup bash ~/run_30k_vmi.sh > /tmp/run_30k_vmi.log 2>&1 &"

# 3. Poll for completion
ssh ecs "grep SUMMARY /tmp/run_30k_cce.log /tmp/run_30k_vmi.log"

# 4. Extract + report + rebuild dashboard
ssh ecs "cd ~/pto-vmi && python3 ~/npu_skills/pto-as/ca-instruction-breakdown/scripts/ca_instr_analysis.py \
  --log-root logs/run_cce_30k --json docs/cce_ca_instr_analysis_30k.json && \
  python3 ~/npu_skills/pto-as/ca-instruction-breakdown/scripts/ca_instr_analysis.py \
  --log-root logs/run_vmi_30k --json docs/vmi_ca_instr_analysis_30k.json && \
  CCE_CA_JSON=docs/cce_ca_instr_analysis_30k.json VMI_CA_JSON=docs/vmi_ca_instr_analysis_30k.json \
  CCE_VMI_REPORT_JSON=docs/cce_vmi_ca_report_30k.json \
  python3 ~/npu_skills/pto-as/ca-instruction-breakdown/scripts/cce_vmi_ca_report.py && \
  cd ~/vmi-dashboard && python3 scripts/build_data.py"

# 5. Curate into the skill
PTO_VMI_REPO=~/pto-vmi bash npu_skills/pto-as/ca-instruction-breakdown/scripts/fetch_reports.sh
```

### Modes

`run_ca.sh` has three modes (the former `part3` mode is obsolete — the
part1/part2/part3 CCE split no longer exists after pto-vmi commit `69be765` +
`run_cce_part1.sh` auto-discovery):

| mode | what it runs | outputs |
|---|---|---|
| `full` | small-shape: VMI (`dsl/*_case*.py`) + CCE (`TEST_F case1_*/case2_*`, auto-discovered) | `docs/cce_vmi_ca_report.{md,json}` + `*_ca_instr_analysis.{md,json}` |
| `real` | real-shape (Rows=128): CCE `case_real_*` + VMI `dsl/*_real_*.py` | `docs/cce_vmi_ca_report_real.{md,json}` + `*_real.{md,json}` |
| `fails` | generic retry: re-run every case whose `status=FAIL` in `logs/run_vmi_logs` + `logs/run_cce_part1_logs` | same as `full` |

Each mode re-extracts analysis + rebuilds the report. `run_cce_extra.sh` is a
deprecated stub (part2/part3 merged into `run_cce_part1.sh`).

### Known slow/failing cases (re-run via `run_ca.sh fails`)

- `SparseSliceVfKernel` — sim takes ~50+ min (rare predicate ops); may need a manual kill.
- `clippedSwigluKernel` CCE — interleaved path has a 1-row bug; report may use a prior value.
- `GatherKernel`/`GatherRepeatKernel`/`ByteGatherVfKernel` — dsl-only (no CCE counterpart
  after the restructure); excluded from matched pairs.
- `MsdQuantVecKernel`/`VfTopk16GatherVfKernel` — cce-only (no VMI counterpart).

`run_ca.sh fails` re-runs any case whose `status` file says `FAIL` in the existing
log dirs (generic retry — no hardcoded list).

## Files

### Scripts (`scripts/`)

| Script | Purpose |
|---|---|
| `ca_instr_analysis.py` | **Extractor** — parses `instr_log.dump` → per-case EX/SU/pred/LD/ST/SCALAR/MTE2 + categories + dual-issue + latency + IPC. `--log-root` (repeatable), `--json`, `--markdown`. |
| `cce_vmi_ca_report.py` | **Report generator** — merges CCE+VMI analysis + matching → 8-section `cce_vmi_ca_report.md`. Reads `docs/cce_vmi_instruction_breakdown.json` for CCE↔VMI kernel matching. |
| `cce_vmi_breakdown.py` | **Source-level matching** — scans `cce/*/_kernel.cpp` intrinsics + `dsl/*/*.py` `pto.vmi.*` ops, matches CCE↔VMI kernel pairs → `cce_vmi_instruction_breakdown.json`. (Manual run; not wired into orchestrators. Rewritten for the post-`0125c26` `dsl/`-only layout.) |
| `run_vmi_sim.sh` | Run small-shape VMI/DSL cases (`dsl/*_case*.py`, auto-generated via `gen_vmi_cases.py`) via `ptoas`/camodel → `logs/run_vmi_logs/`. Sources `vmi_sim_env.sh`. |
| `run_vmi_real.sh` | Run real-shape VMI/DSL cases (`dsl/*_real_*.py`, auto-generated via `gen_vmi_real_cases.py`) → `logs/run_vmi_real_logs/`. |
| `gen_vmi_cases.py` | Build the small-shape VMI cases file: maps each `dsl/<Kernel>/*_case*.py` → its VMI dir via the match JSON. (1-per-dir policy.) |
| `gen_vmi_real_cases.py` | Build the real-shape VMI cases file: maps each `dsl/<Kernel>/*_real_*.py` → its VMI dir via the match JSON. (1-per-dir policy.) |
| `run_cce_part1.sh` | Run all small-shape CCE cases (auto-discovers `TEST_F case1_*/case2_*` in `cce/*/main.cpp`) via each kernel's `run.sh` → `logs/run_cce_part1_logs/`. |
| `run_cce_real.sh` | Run all real-shape CCE cases (auto-discovers `TEST_F case_real_*` in `cce/*/main.cpp`) → `logs/run_cce_real_logs/`. |
| `run_cce_extra.sh` | **Deprecated stub** — the part2/part3 split is obsolete (commit `69be765` + `run_cce_part1.sh` auto-discovery). Accepts old `--part`/`-c` args, exits 0. |
| `vmi_sim_env.sh` | CANN 9.1.0 set_env + camodel LD_PRELOAD + ptoas/bisheng PATH. `PTO_VENV` overridable (144 uses `~/.venv-ptoas312`). |
| `run_ca.sh` | **Orchestrator** — modes: `full` (small-shape VMI+CCE), `real` (real-shape), `fails` (generic retry of FAILed cases). Each re-extracts + reports. Detached on 144. (`part3` obsolete.) |
| `fetch_reports.sh` | Copy 14 deliverables (small-shape + real-shape + source match) from `PTO_VMI_REPO/docs/` → skill `reports/`. |

All scripts resolve `PTO_VMI_REPO` (default `~/pto-vmi`) for the kernel checkout
(`cce/`, `dsl/`, `logs/`, `docs/` — the `vmi/` folder was removed in commit
`0125c26`) and `SCRIPT_DIR` for sibling scripts. **They do not modify `pto-vmi`** —
only read sources and write logs/docs there.

### Reports (`reports/`)

| File | Content |
|---|---|
| `cce_vmi_ca_report.md` | **The deliverable** — 8-section merged report (CCE vs VMI EX/SU/pred + IPC + dual + stalls) |
| `cce_vmi_ca_report.json` | Same, machine-readable (rows + matched_count) |
| `cce_ca_instr_analysis.json` | Raw per-case CCE analysis (counts, categories, dual-issue, latency, IPC) |
| `vmi_ca_instr_analysis.json` | Raw per-case VMI analysis |
| `cce_ca_instr_analysis.md` / `vmi_ca_instr_analysis.md` | Per-case raw instruction tables |
| `cce_vmi_instruction_breakdown.json` / `.md` | Source-level CCE↔VMI kernel matching + intrinsic frequency |
| `cce_vmi_ca_report_real.md` / `.json` | Real-shape merged report (CCE vs VMI) |
| `*_ca_instr_analysis_real.{json,md}` | Real-shape per-case CCE/VMI analysis |

## Key metrics & definitions

| Metric | Formula | Meaning |
|---|---|---|
| **EX** | count of `RVECEX` instructions | vector compute (VMUL/VCVT/VDINTLV/PSET…) |
| **SU** | count of `RVECSU` | scalar store-descriptor setup (SMOV/SADD…) |
| **predicate** | count of `PUSH_PB` | push predicate block |
| **vf_real** | `vf_real_execute_time` (PUSHQ summary) | end-to-end VF wall-clock (incl. MTE2 wait) |
| **VFcomp** | `last_RVEC_tick − first_RVEC_tick` | vector compute span (excl. MTE2 wait) |
| **IPC** | `instr_num / vf_real` | overall VF throughput (low ⇒ MTE2/prologue-bound) |
| **EX-IPC** | `EX / (last_EX − first_EX)` | vector-compute throughput (can exceed 1.0 via dual-issue; low ⇒ stalls) |
| **MTE2 wait** | `first_RVEC_tick − last_WAIT_FLAG_tick` | cycles VEC stalled on GM→UB data transfer (memory-bound indicator) |
| **EX subcategories** | arith/cast/broadcast/pred_setup/interleave/select_cmp/reduce | breaks EX into *what kind* of compute differs (e.g. VMI cast workaround) |
| **stalls** | RVEC tick-gaps ≥ threshold (EX≥4c, SU/LD/ST≥8c) | dependency chains |
| **dual** | ticks issuing >1 unique instruction | parallel issue (EX+EX, LD+EX) |

**Diagnostic pattern:**
- **Low EX-IPC + high EX count** → compute-bound with stalls (dependency chains, §1d)
- **Low overall IPC + fine EX-IPC** → memory/prologue-bound (high MTE2 wait or scalar setup dominates `vf_real`)
- **EX-IPC ratio > 1.5** → VMI's EX dual-issue is materially better; investigate CCE's stall chains (§1d top stall)
- **High MTE2 wait** (§1c) → memory-bound; `vf_real` dominated by GM→UB transfer, not compute
- **EX subcategory Δ** (§1c) → `cast Δ>0` = VMI multi-stage cast workaround; `intlv Δ<0` = CCE manual deintlv explosion

**Key findings (from the current 29-pair v0.59 report, CANN 9.1.0):**
- CCE has systemic problems: scalar prologue bloat (88/90), SU overhead (60/90), no dual-issue (62/90 fewer RVEC-dual), low IPC (55/90)
- VMI's main problem: EX explosion from missing fused ops (28 pairs) — but compensates with better dual-issue (EX-IPC higher in 72/90)
- Real VMI cost only when ΔEX ≥ 8 AND EX-IPC ratio < 1 (e.g. GeluDynamicQuantWorkspace)
- CCE stalls root in RV_PLT (predicate-load, 6-7c); VMI stalls root in RV_VDUPS (broadcast, 4-5c) — shorter chains

> The CA-analysis is current (29 matched pairs, 2026-08-19, CANN 9.1.0 + ptoas 0.59).

## 144 environment one-time setup

### Install ptoas v0.59 (cp312)
```bash
python3.12 -m venv ~/.venv-ptoas312
source ~/.venv-ptoas312/bin/activate
pip install --no-deps ptoas-0.59-cp312-cp312-manylinux_2_34_x86_64.whl
```

### Install ml_dtypes (needed by gen_data.py for bf16/fp8)
```bash
pip3 install --user --break-system-packages ml_dtypes-0.6.0-cp312-*.whl  # system python
source ~/.venv-ptoas312/bin/activate && pip install --no-deps ml_dtypes-0.6.0-cp312-*.whl  # venv
```

### CANN 9.1.0 environment
- Source `/usr/local/CANN/cann-9.0.0-beta.1/set_env.sh` (9.1.0 uses `set_env.sh`, not `setenv.bash`)
- Simulator at `tools/simulator/Ascend950PR_9599/lib` (not `x86_64-linux/simulator/`)
- `LD_PRELOAD` with `libruntime_camodel.so` + `libnpu_drv_camodel.so` (required for camodel sim)
- `bisheng_compiler/bin` on PATH (CCE CMake uses `set(CMAKE_CXX_COMPILER bisheng)`)
- System numpy at `/usr/lib/python3/dist-packages` (pip install times out in yellow zone)

## Relationship to other skills

| Skill | Layer | This skill adds |
|---|---|---|
| [`../vmi-performance-analysis/`](../vmi-performance-analysis/SKILL.md) | Roofline + `vf_real` gap decomposition (MTE2 wait vs VF compute) | Per-opcode instruction counts, dual-issue, stalls, EX-IPC |
| [`../shape-sweep/`](../shape-sweep/) | Shape-variation harness + theory predictor | Instruction-level "why" behind cycle differences |
| [`../../performance/log-analysis.md`](../../performance/log-analysis.md) | PMU counter analysis | CA runtime instruction-log (executed instrs, not counters) |
| [`../../architecture/a5-vector-pipeline.md`](../../architecture/a5-vector-pipeline.md) | Pipeline throughput/latency tables | Validated stall + dual-issue data from real kernels |

## Reference

- **CA dump format**: `[info] [tick] (PC: 0x..) UNIT: (Binary: 0x..) (ID: N) INSTR ...`
  Units: `RVECEX/RVECSU/RVECLD/RVECST` (vector), `PUSHQ` (predicate/VF-summary),
  `MTE2/MTE3` (DMA), `SCALAR` (addr/loop), `FLOWCTRL` (flags). `RV_SEND` is logged
  once per consuming unit (same ID) → deduped by (ID, tick).
- **VF section**: bounded by `PUSH_PB` (start) and `VF ... vf_real_execute_time: N` (end).
- **Kernel matching**: `cce_vmi_instruction_breakdown.json` `matched` array (`{cce, vmi}` pairs).

**Commit-snapshot source links**: Source/explore links in the dashboard point to the
specific pto-vmi commit that generated the results (not `main`), so links remain
stable even as pto-vmi evolves. The commit is captured by `build_data.py` and
stored as `meta.pto_vmi_commit` in data.js.

**Analyst conclusions**: The kernel detail modal includes an editable conclusion
text area. Conclusions are saved per-kernel via `/conclusion/<caseId>` endpoints
to `data/conclusions.json` and highlighted in yellow when content exists.
