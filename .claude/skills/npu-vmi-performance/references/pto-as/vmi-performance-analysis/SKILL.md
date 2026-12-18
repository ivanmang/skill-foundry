---
name: vmi-performance-analysis
description: Use when debugging vector kernel performance gaps between CCE and DSL implementations, or when checking if kernel performance matches theoretical roofline estimates. Trigger keywords: performance, vf ticks, RVEC, CCE vs DSL, roofline, IPC, EPC, vf_real_execute_time, instr_log.dump, performance gap, underperform, VPTO lowering.
---

# Performance Debug Skill for PTO DSL vs CCE Kernels

This skill provides a systematic workflow for diagnosing performance gaps
between CCE and DSL kernel implementations on the Ascend A5 vector unit.

> **Regular regression** (2026-08-03): 439 cases, 149 kernels, 61% memory-bound. Run `./run_regression.sh [--grid]` from `shape-sweep/`. Latest report: [`vmi-performance-final-report.md`](vmi-performance-final-report.md).
>
> **Auto-trigger on pto-vmi DSL changes**: When the pto-vmi DSL repo changes (new version,
> kernel add/modify, VMI lowering update), launch a b10-hosted background worker that
> runs the full CCE+DSL sweep on ecs (144) and auto-generates + auto-updates this report.
> See [`regression-skill.md`](regression-skill.md) §"How to trigger a regression" → Method 2.

## Workflow Overview

```
1. Theory Estimation (roofline model)
   ↓
2a. CCE Benchmark (if CCE exists) — is CCE close to theory?
    ↓ No → CCE bug, find the bottleneck
    ↓ Yes
2b. No CCE — skip to Step 3, compare DSL directly with theory
   ↓
3. DSL Benchmark — run DSL sim, extract vf_real_execute_time
   ↓ CCE exists → compare DSL vs CCE (Step 4)
   ↓ No CCE → compare DSL vs theory (Step 4b)
   ↓ DSL data unavailable → Step 5 (debug environment)
   ↓
4. Debug Gap (if DSL and CCE differ significantly)
   ↓ CCE >> DSL (CCE much slower) → check if small kernel MTE2 stall
   │   (decompose vf_real into MTE2_wait + VF_compute, compare VF_compute)
   ↓ DSL >> CCE → semantic check, IR comparison, VPTO issues
   ↓
4b. Debug DSL vs Theory (if no CCE) — compare DSL VF compute with theory,
    identify bottlenecks, check for VPTO lowering inefficiencies
   ↓
5. Debug Environment (if DSL log unavailable) — truncated log detection,
   fallback metrics. NOT a CANN version or disk space problem — it is an
   aarch64 simulator I/O buffer flush bug.
   ↓
6. Output Format — generate performance_analysis.md
```

## Reference Documents

| Document | Purpose |
|---|---|
| [../../performance/prediction.md](../../performance/prediction.md) | Roofline model, cycle estimation formulas, bottleneck analysis |
| [../../performance/predictor.py](../../performance/predictor.py) | Interactive roofline predictor (known-kernel presets) |
| [`../shape-sweep/theory_predict.py`](../shape-sweep/theory_predict.py) | Batch theory predictor (instruction-mix based, used by regression suite) |
| [../../architecture/a5-vector-pipeline.md](../../architecture/a5-vector-pipeline.md) | Pipeline stages, EXU throughput/latency tables |
| [../../architecture/a5-core.md](../../architecture/a5-core.md) | Memory hierarchy, MTE bandwidths |
| [../../case-writing/instruction-families.md](../../case-writing/instruction-families.md) | Instruction throughput/latency reference |
| [../../performance/log-analysis.md](../../performance/log-analysis.md) | Simulator log analysis guide |
| [`../ca-instruction-breakdown/SKILL.md`](../ca-instruction-breakdown/SKILL.md) | **Deeper instruction-level layer**: per-opcode EX/SU/predicate counts, EX subcategories (arith/cast/broadcast), dual-issue analysis, MTE2 wait decomposition, stall chains, EX-IPC — for matched CCE↔VMI pairs. Use when you need *which instructions* differ, not just cycle totals. |
| [vmi-performance-final-report.md](vmi-performance-final-report.md) | **Latest regression report** (2026-07-31): 1176 cases, 149 kernels, shape variation + bound classification |
| `/path/to/pto-vmi/dsl/Fa2VsstbNzStoreKernel/performance_analysis.md` | Worked example: single-kernel analysis output |
| `/path/to/pto-vmi/docs/vf_ticks_comparison_part2.md` | Benchmark comparison table |

> **Path conventions:** Links to `../../` resolve within the `npu_skills` repo
> (this skill lives at `pto-as/vmi-performance-analysis/`). Paths under
> `/path/to/pto-vmi/` are external — they point at the
> `pto-vmi` project where the DSL/CCE kernel sources and sim build artifacts
> live. Adjust the `pto-vmi` root if your checkout is elsewhere.

## Step 1: Theory Estimation

### Roofline model

```
Compute roof (EXU peak):
  fp32: 2 EXUs × 64 elems = 128 elements/cycle
  fp16: 2 EXUs × 128 elems = 256 elements/cycle

UB memory roof:
  VLD: 2 loads/cycle × 256B = 512 B/cycle (read)
  VST: 1 store/cycle × 256B = 256 B/cycle (write)

MTE roof (GM ↔ UB):
  MTE2: 381 + bytes/29.5 cycles
  MTE3: 284 + bytes/30.2 cycles
```

### Cycle estimation formula

```
VF_overhead = 44 + max_instruction_latency_in_loop
VEC_busy = n_iterations × per_iter_cycles + VF_overhead
Total = scalar_overhead + MTE2_cycles + VEC_busy + MTE3_cycles + stall_cycles
```

### Per-iteration cycle estimation

Identify the loop body from the VLOOP instruction (`instr_num` field), then:

```
per_iter = max(
    compute_cycles,     # ceil(num_EXU_instrs / 2) for dual-issuable
    load_cycles,        # ceil(num_VLD / 2)
    store_cycles,       # num_VST × 1
    slide_cycles        # num_SLIDE × throughput (typically 4)
) + loop_overhead       # ~5 cycles
```

### Key instruction latencies (validated)

| Instruction | Latency | Throughput | Sub-unit | Dual-issue |
|---|---|---|---|---|
| VADD/VSUB | 6 | 1 | ADD | Yes |
| VMUL | 7 | 1 | MUL | Yes |
| VCVT | 6 | 1 | ADD | Yes |
| VMULSCVT | ~6 | 1 | ADD | Yes |
| VEXP | 15 | 1 | LNEXP | Yes |
| VDIV | 16 | 1 | LNEXP | Yes |
| VDINTLV | 8 | 4 | SLIDE | No (EXQ0 only) |
| VPACK | 8 | 4 | SLIDE | No (EXQ0 only) |
| VOR | 5 | 1 | ADD | Yes |
| VLD | 9 | 1 | LSU | — |
| VST/VSSTB | 9 | 1 | LSU | — |

### Metrics to compute

**Two key metrics from `instr_log.dump`:**

1. **`vf_real_execute_time`** — total VF wall-clock time from the PUSHQ instruction.
   Includes MTE2 data-transfer wait (VEC stalled on `WAIT_FLAG` waiting for MTE2 to
   deliver data from GM to UB). This is the **end-to-end VF latency**.

2. **VF compute time (RVEC execution span)** — actual vector compute time, excluding
   MTE2 wait. Extracted from tick timestamps:
   ```
   VF_compute = last_RVEC_tick - first_RVEC_tick
   ```
   Where `first_RVEC_tick` = tick of first `RVEC` instruction after `WAIT_FLAG`,
   `last_RVEC_tick` = tick of last `RVEC` instruction before `PUSHQ ... VF`.

**Relationship (validated on 20 kernel runs, all match exactly):**
```
vf_real_execute_time = (PUSHQ_VF_tick - WAIT_FLAG_tick) - 2
                     = MTE2_wait + VF_compute + overhead(~2)
```

**When to use which metric:**

| Metric | What it measures | Use when |
|---|---|---|
| `vf_real_execute_time` | End-to-end VF latency (MTE2 wait + compute) | Comparing total kernel wall-clock time; MTE2 transfer is part of the kernel |
| VF compute time | Vector compute only (RVEC span) | Comparing vector instruction selection / lowering quality; isolating compute from data transfer |

**Caveat: `vf_real_execute_time` can be misleading for small kernels.** For kernels
with few RVEC instructions (5-15), the MTE2 wait can dominate `vf_real_execute_time`,
making a 2× gap appear when vector compute is actually identical. Example
(VmulscvtKernel, 2026-07-28):

| | CCE | DSL |
|---|---|---|
| `vf_real_execute_time` | 116 | 54 |
| MTE2 wait | 87 | 22 |
| VF compute (RVEC span) | 25 | 28 |

The 2× gap in `vf_real_execute_time` is entirely from MTE2 transfer time (87 vs 22),
caused by different MTE2 instruction encoding (CCE uses LOOP-based MTE2 with `MOV_SPR`
register setup; PTOAS uses inline MTE2 with immediate operands). The actual vector
compute is nearly identical (25 vs 28).

**Extraction commands:**
```bash
# vf_real_execute_time (from PUSHQ VF line)
grep "PUSHQ.*VF" "$DUMP" | grep -oP 'vf_real_execute_time: \K\d+'

# VF compute time (from tick timestamps)
WAIT_TICK=$(grep "WAIT_FLAG.*MTE2.*VEC" "$DUMP" | tail -1 | grep -oP '^\[info\] \[\K\d+' | sed 's/^0*//')
FIRST_RVEC=$(grep "RVEC" "$DUMP" | head -1 | grep -oP '^\[info\] \[\K\d+' | sed 's/^0*//')
LAST_RVEC=$(grep "RVEC" "$DUMP" | tail -1 | grep -oP '^\[info\] \[\K\d+' | sed 's/^0*//')
VF_COMPUTE=$((LAST_RVEC - FIRST_RVEC))
MTE2_WAIT=$((FIRST_RVEC - WAIT_TICK))
```

**IPC and EPC** should use VF compute time (not `vf_real_execute_time`) to avoid
MTE2 wait diluting the metric:

```
IPC (Instructions Per Cycle) = total_RVEC_EX_instructions / VF_compute_cycles
  - Max theoretical: 2.0 (dual-issue)
  - Good: > 1.0
  - Concern: < 0.5

EPC (Elements Per Cycle) = total_elements_processed / VF_compute_cycles
  - Compare against roofline (128 for fp32, 256 for fp16)
  - Good: > 50% of roofline
  - Concern: < 25% of roofline
```

### Using the predictor tool

```bash
cd /path/to/npu_skills/performance
python3 predictor.py --custom
# Enter instruction mix, dtype, shape, MTE bytes
# Outputs: roofline, estimated cycles, IPC, EPC
```

## Step 2: CCE Benchmark

### Run CCE sim and extract metrics

```bash
source /usr/local/Ascend/cann_9b2/cann-9.0.0-beta.2/set_env.sh
cd /path/to/pto-vmi/cce/<KernelName>
bash run.sh -r sim -v Ascend950PR_9599
```

### Case matching (critical for fair comparison)

CCE kernels may have multiple test cases. The simulator dump (`build/`) only
captures the **last** test case run. DSL runs each case separately. To get a
fair comparison, match CCE and DSL cases by shape/dtype:

1. List DSL cases: `bash run_st2.sh --list | grep <KernelName>`
2. List CCE tests: `grep "TEST_F" cce/<KernelName>/main.cpp`
3. Run CCE with `-c <case_name>` to isolate the matching case:

```bash
bash run.sh -r sim -v Ascend950PR_9599 -c <case_name>
```

Example: if DSL has `case1_float_Rows_1_Cols_64` and CCE has tests for case1
(float, 1×64), case2 (half, 1×64), case3 (float, 2×48), run CCE with:
```bash
bash run.sh -r sim -v Ascend950PR_9599 -c case1_float_Rows_1_Cols_64
```

This ensures the CCE dump captures the same case as DSL for apples-to-apples
comparison.

### Extract from CCE sim dump

```bash
DUMP=build/core0.veccore0.instr_log.dump

# vf_real_execute_time (end-to-end VF latency, includes MTE2 wait)
grep "vf_real_execute_time" "$DUMP"

# VF compute time (RVEC execution span, excludes MTE2 wait)
WAIT_TICK=$(grep "WAIT_FLAG.*MTE2.*VEC" "$DUMP" | tail -1 | grep -oP '^\[info\] \[\K\d+' | sed 's/^0*//')
FIRST_RVEC=$(grep "RVEC" "$DUMP" | head -1 | grep -oP '^\[info\] \[\K\d+' | sed 's/^0*//')
LAST_RVEC=$(grep "RVEC" "$DUMP" | tail -1 | grep -oP '^\[info\] \[\K\d+' | sed 's/^0*//')
VF_COMPUTE=$((LAST_RVEC - FIRST_RVEC))
MTE2_WAIT=$((FIRST_RVEC - WAIT_TICK))
echo "vf_real_execute_time=$(grep -oP 'vf_real_execute_time: \K\d+' "$DUMP")"
echo "MTE2_wait=${MTE2_WAIT}  VF_compute=${VF_COMPUTE}"

# VLOOP (loop body size)
grep "VLOOP" "$DUMP"

# Instruction counts
grep -oP 'RV_\w+' "$DUMP" | sort | uniq -c | sort -rn

# Total RVEC count
grep -c "RVEC" "$DUMP"
```

### Compare CCE vs theory

Use **`vf_real_execute_time`** for initial comparison (easy to extract, one grep).
If the gap is unexpectedly large, decompose into MTE2 wait + VF compute to check
whether the gap is from MTE2 or vector compute:

```
CCE_gap = (CCE_vf_real_execute_time - theory_VEC_busy) / theory_VEC_busy
  - < 10%: CCE is well-optimized
  - 10-30%: moderate gap, decompose to check MTE2 vs compute
  - > 30%: likely CCE bug or MTE2 stall, find the bottleneck
```

If CCE gap > 30%, identify which resource is the bottleneck:

**Bottleneck classification:**

| Bottleneck | How to identify | Explanation |
|---|---|---|
| **Data dependency bound** | `SRC_NOT_READY_VREG` dominates ISU stalls; IPC < 0.5 despite few ops | VLD→compute→VST dependency chain forces serialization. Expected for simple element-wise ops (6 cyc/iter even with 1-cyc ops). |
| **SLIDE bound** | `SHQ_TO_EXQ0_ISSUE_LIMIT` stalls; SLIDE ops (VDINTLV/VPACK/VCADD) in loop; EXQ0 much busier than EXQ1 | SLIDE ops are EXQ0-only, cannot dual-issue. thpt=4 means 4 cycles between issues. |
| **Store bound** | `ST_ISSUED_CNT_LIMIT` stalls; many Vst/VSSTB per iter | VST throughput = 1/cycle. If loop has >1 store, stores serialize. |
| **Load bound** | `c_cycle_shq_ex_src_bound_by_ld` high; few EXU stalls but high LD wait | VLD throughput = 2/cycle. If loads can't keep up with compute. |
| **Register pressure** | `c_cycle_phy_vreg_stall` high; complex loop body with many live VREGs | 68 physical VREGs exhausted. OOO.dump shows `preg avail` near 0. |
| **EXQ saturation** | `EXQ_ISSUED_CNT_LIMIT` stalls; EXQ depth=13 full | Too many in-flight instructions. Common in deep dependency chains. |
| **MTE bound** | `mte2_busy` or `mte3_busy` >> `simd_busy`; data transfer time dominates compute | GM↔UB transfer is the bottleneck, not vector compute. Expected for large data with low arithmetic intensity. |
| **Pipeline overhead** | VF_overhead (44+max_lat) is a large fraction of total; few iterations | Startup/teardown cost not amortized. Expected for small kernels (< 32 iterations). |

For each case, note whether the bottleneck is **expected** (architectural limit) or **unexpected** (potential bug):
- Expected: data dependency bound for element-wise ops, MTE bound for low-AI kernels, pipeline overhead for small kernels
- Unexpected: SLIDE bound when no SLIDE ops should be needed, register pressure for simple loops, store bound with single store


## Step 3: DSL Benchmark

### Run DSL sim

```bash
source /path/to/pto-vmi/pto-vmi-config.sh
cd /path/to/pto-vmi/dsl
bash run_st2.sh -c <KernelName>.<case_name>
```

### Compare DSL vs CCE

**Phase 1: Compare `vf_real_execute_time` (primary, fast)**

`vf_real_execute_time` is the easiest metric to extract — a single grep from the
PUSHQ VF line. Use it for the initial comparison:

```bash
DUMP=$(find <KernelName>/msprof_res/<case> -name "core0.veccore0.instr_log.dump" | head -1)

# vf_real_execute_time (one grep, includes MTE2 wait)
grep "vf_real_execute_time" "$DUMP"
```

```
DSL_gap = (DSL_vf_real - CCE_vf_real) / CCE_vf_real
  - < 10%: OK, DSL matches CCE
  - 10-50%: moderate gap, proceed to Phase 2
  - > 50%: large gap, proceed to Phase 2
```

**Phase 2: Decompose into MTE2 wait + VF compute (if gap > 10%)**

If the `vf_real_execute_time` gap is significant, decompose both CCE and DSL into
MTE2 wait and VF compute to find the real source of the gap:

```bash
# Extract for both CCE and DSL dumps
WAIT_TICK=$(grep "WAIT_FLAG.*MTE2.*VEC" "$DUMP" | tail -1 | grep -oP '^\[info\] \[\K\d+' | sed 's/^0*//')
FIRST_RVEC=$(grep "RVEC" "$DUMP" | head -1 | grep -oP '^\[info\] \[\K\d+' | sed 's/^0*//')
LAST_RVEC=$(grep "RVEC" "$DUMP" | tail -1 | grep -oP '^\[info\] \[\K\d+' | sed 's/^0*//')
VF_COMPUTE=$((LAST_RVEC - FIRST_RVEC))
MTE2_WAIT=$((FIRST_RVEC - WAIT_TICK))
echo "MTE2_wait=${MTE2_WAIT}  VF_compute=${VF_COMPUTE}"
```

Then compare VF compute time:
```
DSL_compute_gap = (DSL_VF_compute - CCE_VF_compute) / CCE_VF_compute
  - < 10%: vector compute is well-optimized, gap is from MTE2
  - 10-50%: moderate compute gap, check instruction selection (Step 4)
  - > 50%: large compute gap, check for VPTO lowering issues (Step 4)
```

**Decision flow:**

| `vf_real` gap | VF compute gap | Diagnosis | Action |
|---|---|---|---|
| < 10% | — | DSL matches CCE | Done, no gap |
| > 10% | < 10% | Gap is from MTE2 instruction selection (CCE uses LOOP-based MTE2, PTOAS uses inline MTE2). Common for small kernels (5-15 RVEC instrs) where MTE2 wait dominates. | Document as MTE2 selection difference, not a compute issue |
| > 10% (DSL slower) | > 10% | Workaround or VPTO lowering bug | Proceed to Step 4 — check golden match, then classify as workaround (VMI limitation) or bug |
| > 10% (DSL faster) | > 10% | More efficient approach via VMI abstraction | No fix needed. Document as DSL advantage. Verify golden matches. |

**Small kernel MTE2 stall pattern:** Kernels with 5-15 RVEC instructions
(e.g., Vmulscvt, Dropmask) often show 2× `vf_real` gap because CCE's LOOP-based
MTE2 adds ~65 cycles of transfer overhead. The VF compute time is nearly
identical. This is expected — not a DSL performance bug.

If DSL log is unavailable (truncated), fall back to RVEC instruction count or
`running_time` as described in Step 5.

## Step 4: Debug Compute Gap (if VF compute gap > 10%)

This step is only needed when the **VF compute time gap** (not `vf_real` gap) is
> 10%. If the `vf_real` gap is large but VF compute gap is small, the gap is from
MTE2 instruction selection — document it and skip this step.

### 4a: Check semantic/functional equivalence

Before debugging the instruction-level gap, verify whether CCE and DSL are
semantically/functionally matched. A performance gap is **expected** if the DSL
uses a workaround or different instruction path due to unsupported VMI API.

**Step 1: Golden output comparison**

Check if CCE and DSL produce the same golden output. Both CCE `gen_data.py`
and DSL `reference()` function should produce identical results for the same
input. If the test cases use the same input data and golden files, they are
functionally matched.

```bash
# Check if CCE and DSL share the same golden
ls cce/<Kernel>/build/*/golden_y.bin dsl/<Kernel>/msprof_res/*/output_y.bin
# Or compare the reference() functions in both implementations
```

If golden outputs differ → DSL implements a different algorithm. Fix DSL first.

**Step 2: MI IR comparison**

Dump both CCE-equivalent MI IR (from DSL VMI→MI lowering) and compare
instruction sequences:

```bash
# DSL VMI IR
bash run_st2.sh -c <Kernel>.<case> --emit-mlir 2>/dev/null > /tmp/dsl_vmi.mlir
# Lower to MI IR
ptoas --pto-arch=a5 --pto-backend=vpto --pto-level=level3 --emit-vpto /tmp/dsl_vmi.mlir -o /tmp/dsl_mi.mlir
# Compare instruction types
grep -E "pto\.(vlds|vcvt|vsstb|vpack|vdintlv|vor|vmulscvt|vadds|vmuls|vexp|vdiv)" /tmp/dsl_mi.mlir
```

Compare with CCE instruction types from the sim dump:
```bash
grep -oP 'RV_\w+' cce/<Kernel>/build/core0.veccore0.instr_log.dump | sort | uniq -c | sort -rn
```

**Classification:**

| Situation | Classification | Action |
|---|---|---|
| Same golden, same MI IR ops, compute gap > 10% | VPTO lowering bug | Proceed to 4b — investigate why same instructions take more cycles |
| Same golden, DSL uses more ops (missing VMI op) | Workaround | Document as VMI limitation. DSL is slower because VMI lacks a fused/specialized op that CCE has. Consider adding the op to VMI. |
| Same golden, DSL uses fewer ops (VMI high-level abstraction) | More efficient approach | No fix needed. DSL leverages VMI abstraction (e.g., `dist_mode="dintlv"` in load/store) to eliminate explicit instructions. Performance improvement is reasonable. |
| Same golden, different ops (neither clearly better) | VPTO optimization choice | Check if better lowering exists. May be VPTO optimization miss. |
| Different golden | Functional mismatch | DSL implements different algorithm → fix DSL first, then re-benchmark |

**Key distinction — workaround vs more efficient approach:**
- **Workaround** (DSL slower): VMI lacks a CCE instruction (e.g., `VLRELU`, `VADDC`,
  direct f16→i8 cast). DSL emulates it with multiple ops. This is a VMI limitation
  that may warrant adding the missing op. Example: B2ToB1CastKernel uses 5 ops
  (VCVT_F2F+VCVT_F2I+VCVT_I2I+VAND+VDUPS) instead of CCE's 1 VCVT_F2I.
- **More efficient approach** (DSL faster): VMI provides a higher-level abstraction
  (e.g., `dist_mode="dintlv"` in vload/vstore) that lets the compiler use load/store
  hardware features directly, eliminating explicit instructions. This is a DSL
  advantage — no fix needed. Example: deintlvF16Kernel uses 6 EX instrs vs CCE's 28.

**Common VMI workaround patterns to look for:**

- `vmulscvt` (fused mul+cast): VMI has no fused equivalent → DSL uses `vcvt`+`vor`
- `vpack`: VMI lowers differently, may use `vbitcast`+`vpack`
- `POST_UPDATE` on `vlds`/`vsstb`: VMI `vload`/`vstore` do not expose this
- `vdintlv` as standalone op: VMI only generates it as a lowering artifact
- `vadds`/`vmaxs` (scalar variants): VMI may use `vbrc`+`vadd`/`vmax` instead

### 4b: Dump and compare IR

```bash
# Dump VMI IR
bash run_st2.sh -c <Kernel>.<case> --emit-mlir 2>/dev/null | grep -v "^\[" | grep -v "^$" > /tmp/kernel_vmi.mlir

# Lower to MI IR
ptoas --pto-arch=a5 --pto-backend=vpto --pto-level=level3 --emit-vpto /tmp/kernel_vmi.mlir -o /tmp/kernel_mi.mlir

# Compare MI IR vector ops
grep -E "pto\.(vlds|vcvt|vsstb|vpack|vdintlv|vor|vmulscvt)" /tmp/kernel_mi.mlir
```

### 4c: Compare CA log instruction sequences

Compare the loop body instruction-by-instruction between CCE and DSL:

```bash
# CCE loop body
sed -n '/RV_VLOOPv2/,/RV_VLOOPv2/p' <cce_dump> | grep "RV_"

# DSL loop body
sed -n '/RV_VLOOPv2/,/RV_VLOOPv2/p' <dsl_dump> | grep "RV_"
```

### 4d: Common VPTO lowering issues to check

1. **Missing POST_UPDATE on vsstb**: VMI `vstore` lowers to plain `VsstbOp`
   without `updated_base`, causing scalar address computation (SADD/SMOV/SADDI)
   in every loop iteration. Check: `Sn2=0x0` in VLOOP = no auto-advance.

2. **Wrong instruction selection**: VMI `vcvt` lowers to `vcvt`+`vor` instead
   of fused `vmulscvt`. Check: CCE uses `RV_VMULSCVT` but DSL uses
   `RV_VCVT_F2F` + `RV_VOR`.

3. **Deinterleave timing**: CCE does `vdintlv` after cast (on f16), DSL does
   `vdintlv` before cast (on f32). Check: CCE has fewer ops per pair.

4. **Register spills**: Check for `RV_VSTS`/`RV_VLDI` in loop body.

5. **Non-POST_UPDATE vsstb codegen bug**: Without POST_UPDATE, `repeat_stride`
   may be encoded incorrectly (packed as `0x410002` instead of separate
   `Sm=0x1, Sm2=0x41`).

### 4e: Low-level workaround test

If VMI lowering is the issue, test with `pto.*` low-level intrinsics:

```python
# Replace VMI ops with low-level equivalents:
# pto.vmi.vload  → pto.vlds
# pto.vmi.vcvt   → pto.vmulscvt (fused mul+cast)
# pto.vmi.vstore → pto.vsstb(post_update="POST_UPDATE")
```

If low-level version matches CCE, the gap is confirmed in VPTO VMI lowering.

## Step 4b: Debug DSL vs Theory (if no CCE implementation)

When there is no CCE reference implementation, compare DSL performance directly
against the roofline theory estimation from Step 1.

### Extract DSL metrics

```bash
DUMP=$(find <KernelName>/msprof_res/<case> -name "core0.veccore0.instr_log.dump" | head -1)

# vf_real_execute_time and VF compute time (see Step 1 extraction commands)
grep "PUSHQ.*VF" "$DUMP" | grep -oP 'vf_real_execute_time: \K\d+'
# ... (full extraction as in Step 2)

# Instruction breakdown
grep -oP 'RV_\w+' "$DUMP" | sort | uniq -c | sort -rn
```

### Compare DSL vs theory

```
DSL_gap = (DSL_VF_compute - theory_VEC_busy) / theory_VEC_busy
  - < 10%: DSL is well-optimized
  - 10-30%: moderate gap, check instruction selection
  - > 30%: large gap, check for VPTO lowering issues or unnecessary ops
```

Use **VF compute time** (not `vf_real_execute_time`) for theory comparison,
since the roofline model estimates vector compute only. If `vf_real` is much
larger than VF compute, the difference is MTE2 wait — expected and not a compute
issue.

### Identify DSL bottlenecks (without CCE reference)

When there is no CCE to compare against, use the following checks:

1. **Instruction count vs theory**: Count RVEC EX instructions (excluding RV_SEND,
   RV_PSET, RV_SMOVI/SMOVK). If the count is much higher than expected from the
   algorithm (e.g., 4 ops for a simple element-wise op that should be 1-2),
   check for VMI workaround patterns (Step 4d).

2. **VF compute vs theory**: If VF compute >> theory, classify the bottleneck
   using the same bottleneck table in Step 2 (data dependency, SLIDE bound,
   store bound, etc.).

3. **VMI IR inspection**: Emit VMI IR and check for unnecessary ops:
   ```bash
   bash run_st2.sh -c <Kernel>.<case> --emit-mlir 2>/dev/null | grep "pto.vmi\."
   ```
   Look for:
   - Extra VCVT ops (type conversion that could be fused)
   - VDUPS+VADD instead of VADDS (scalar variant)
   - Missing fused ops (vmulscvt, etc.)
   - Extra PSET/PLT predicates

4. **MI IR inspection**: Lower to VPTO MI IR and check instruction selection:
   ```bash
   ptoas --pto-arch=a5 --pto-backend=vpto --pto-level=level3 --emit-vpto <vmi.mlir> -o /dev/null 2>/dev/null
   # Or extract from sim dump instruction breakdown
   ```

5. **Low-level intrinsic test**: If VMI IR shows workaround patterns, test with
   `pto.*` low-level intrinsics (Step 4e) to see if performance improves.

### Output for no-CCE case

In the performance analysis output, use theory as the reference instead of CCE:

```markdown
## Measured Results

| Case | Theory | DSL cycles | DSL VF compute | Gap (compute vs theory) | Status |
|---|---|---|---|---|---|
| case1 (VMI) | XXX | XXX | XXX | XXX% | OK/MODERATE/CONCERN |
```

## Step 5: Debug Environment (if DSL performance data unavailable)

If Step 3 cannot extract DSL `vf_real_execute_time` or RVEC instruction count
from the sim dump, debug the environment before proceeding to gap analysis.

### 5a: Check for truncated instr_log.dump (aarch64 simulator bug)

On aarch64 machines (e.g., b10), the msprof simulator may truncate
`instr_log.dump` at exactly **4096 bytes** (one page boundary). The file
contains only SCALAR instructions — the PUSHQ (which launches the VF) and all
`RV_` vector instructions are lost.

**Detect:**
```bash
DUMP=$(find <KernelName>/msprof_res/<case> -name "core0.veccore0.instr_log.dump" | head -1)
SIZE=$(stat -c%s "$DUMP" 2>/dev/null || echo 0)
if [ "$SIZE" -eq 4096 ] || ! grep -q "PUSHQ" "$DUMP" 2>/dev/null; then
  echo "TRUNCATED LOG (size=$SIZE, no PUSHQ) — aarch64 simulator buffer flush bug"
fi
```

**Root cause:** The simulator writes `instr_log.dump` in 4096-byte page-aligned
chunks on aarch64. The final partial buffer is not flushed on process exit.
Kernels whose SCALAR setup code fills exactly one 4096-byte page lose the second
page (PUSHQ + all RV_ instructions).

**This is NOT:**
- **A CANN version issue** — confirmed by testing both CANN 9.0.0-beta.1
  (`cann_90b1`) and 9.0.0-beta.2 (`cann_9b2`) on the same aarch64 machine (b10);
  both produce the same truncated result. The same CANN 9.0.0-beta.1 on x86_64
  (machine 144) produces full logs, ruling out CANN version as the cause.
- **A disk space issue** — confirmed by cleaning disk space and re-running;
  truncation persists regardless of available disk space. (b10 disk was 100%
  full at 916G/916G, but this was a contributing factor, not root cause —
  truncation is reproducible even with adequate free space.)
- **A PTOAS issue** — confirmed by rebuilding PTOAS; truncation persists.
  The truncated dump is written by the CANN msprof simulator, not PTOAS.

**This IS:**
- **An aarch64 simulator I/O buffer flush bug** — the msprof simulator's
  `instr_log.dump` writer does not call `fflush()`/`fclose()` on the final
  partial buffer in the cleanup/exit path on aarch64. The same kernels produce
  full logs on x86_64 machines (e.g., machine 144) due to different glibc
  buffering behavior.

**Evidence (2026-07-28 cross-machine validation):**

| Machine | Arch | CANN version | Result |
|---|---|---|---|
| b10 | aarch64 | 9.0.0-beta.1 (`cann_90b1`) | TRUNCATED (no PUSHQ, no RV_ instructions) |
| b10 | aarch64 | 9.0.0-beta.2 (`cann_9b2`) | TRUNCATED (same result) |
| 144 | x86_64 | 9.0.0-beta.1 (`cann_90b1`) | FULL LOG (PUSHQ + all RV_ instructions present) |

Tested with 3 kernels (VmulscvtKernel, DropmaskVfKernel, ReluClipKernel):
- On b10 (aarch64): all 3 kernels produce truncated dumps (~4096 bytes, SCALAR-only)
  regardless of CANN version.
- On 144 (x86_64): all 3 kernels produce complete dumps (7-8 KB) with
  `vf_real_execute_time` and full `RV_` instruction sequences, using the same
  PTOAS version and same kernel source code.

**Conclusion:** The truncation is reproducible across CANN versions on aarch64
but does not occur on x86_64 with the same CANN version. This confirms the bug
is **architecture-specific** (aarch64 glibc I/O buffering), not CANN-version-specific.

**Simulator bug report:** The msprof simulator team should fix the
`instr_log.dump` writer to call `fflush()` + `fclose()` on all open dump files
in the cleanup/exit path, ensuring no partial buffer is lost on aarch64.

### 5b: Fallback metrics when full log is unavailable

**Workarounds (in priority order):**

1. **Run on x86_64 machine** if available — produces full `instr_log.dump` with
   `vf_real_execute_time` and `RV_` instruction counts.

2. **Use `running_time` from msprof output** as a rough proxy for VF time:
   ```bash
   grep "core0.veccore0" <msprof_dir>/msprof.stdout.log
   # Returns: core0.veccore0  <duration_us>  <running_us>
   ```
   Note: `running_time` includes MTE2/MTE3/scalar overhead, so it's an upper
   bound on VF time. For small kernels, MTE overhead dominates — compare CCE
   `vf_real_execute_time` with DSL `running_time` only for relative gap.

3. **Use MI IR instruction count** as a proxy:
   ```bash
   ptoas --pto-arch=a5 --pto-backend=vpto --pto-level=level3 --emit-vpto <vmi.mlir> -o <mi.mlir>
   grep -cE "pto\.(vlds|vcvt|vsstb|vpack|vdintlv|vor|vmulscvt|vadds|vmuls|vexp|vdiv|vmin|vmax|vdup|pset|vsts)" <mi.mlir>
   ```
   Compare with CCE's RVEC instruction count. This doesn't capture pipeline
   stalls or latency, but detects instruction count differences (workarounds,
   missing POST_UPDATE, etc.).

4. **Compare VMI IR ops** to check semantic equivalence:
   ```bash
   grep -E "pto\.vmi\." <vmi.mlir>
   ```
   If the VMI IR has the same ops as CCE's RVEC instruction types, the
   implementations are likely semantically matched.

### 5c: Extract full DSL metrics (when log is available)

```bash
DUMP=$(find <KernelName>/msprof_res/<case> -name "core0.veccore0.instr_log.dump" | head -1)

# vf_real_execute_time (primary metric)
grep "vf_real_execute_time" "$DUMP"

# VLOOP (loop body size)
grep "VLOOP" "$DUMP"

# Instruction counts
grep -oP 'RV_\w+' "$DUMP" | sort | uniq -c | sort -rn

# Total RVEC span
grep -c "RVEC" "$DUMP"

# Check VLOOP auto-advance (Sn2 field)
# Sn2=0x0: NO auto-advance (bad — scalar addr ops in loop)
# Sn2≠0x0: auto-advance enabled (good — matches CCE)
grep "VLOOP" "$DUMP" | grep -oP 'Sn2\[\d+\]=0x[0-9a-f]+'
```

**Status tracking:** Record affected kernels with status `TRUNCATED LOG` and
note which workaround was used. Once full logs are obtained (from x86_64 or
after simulator fix), update the analysis with `vf_real_execute_time` comparison.

## Step 6: Output Format

Generate a `performance_analysis.md` in the kernel's DSL directory with:

```markdown
# <KernelName>: Performance Analysis

## Measured Results

| Kernel | Shape | dtype | Theory | CCE cycles | CCE IPC | CCE EPC | DSL cycles | Gap | Status |
|---|---|---|---|---|---|---|---|---|---|
| <name> | M×N | f32 | XXX | XXX | X.XX | X.X | XXX | XXX% | OK/MODERATE/CONCERN |

If no CCE implementation exists, use this table instead:

| Kernel | Shape | dtype | Theory | DSL cycles | DSL VF compute | DSL IPC | DSL EPC | Gap (compute vs theory) | Status |
|---|---|---|---|---|---|---|---|---|---|
| <name> | M×N | f32 | XXX | XXX | XXX | X.XX | X.X | XXX% | OK/MODERATE/CONCERN |

`Theory` = estimated VF cycles from roofline model.
`cycles` = `vf_real_execute_time` (end-to-end VF latency, includes MTE2 wait).
`IPC` = RVEC EX instructions / VF compute cycles. `EPC` = elements / VF compute cycles.
`Gap` = `(DSL_cycles - CCE_cycles) / CCE_cycles` — positive means DSL slower.
For no-CCE case, `Gap` = `(DSL_VF_compute - Theory) / Theory`.

## CCE vs Theory (if CCE exists)

| Kernel | CCE cycles | Theory | Gap | Explanation |
|---|---|---|---|---|
| ... | XXX | XXX | XXX% | ... |

**CCE vs theory gap explanation:** [which resource is the bottleneck and whether
it is expected or unexpected]

## CCE Bottleneck Analysis (if CCE exists)

| Bottleneck | Identified? | Evidence |
|---|---|---|
| Data dependency | Yes/No | ... |
| SLIDE bound | Yes/No | ... |
| Store bound | Yes/No | ... |
| MTE bound | Yes/No | ... |
| Register pressure | Yes/No | ... |

## Gap Analysis (if Gap > 10%)

Decompose `vf_real_execute_time` into MTE2 wait + VF compute to find the source:

| Metric | CCE | DSL | Note |
|---|---|---|---|
| vf_real_execute_time | XXX | XXX | end-to-end |
| MTE2 wait | XXX | XXX | data transfer stall |
| VF compute | XXX | XXX | RVEC execution span |

If VF compute gap is small but `vf_real` gap is large → MTE2 instruction selection
difference (CCE uses LOOP-based MTE2, PTOAS uses inline MTE2). Common for small
kernels. Not a vector compute issue.
If VF compute gap is large → vector instruction selection / VPTO lowering issue.

## Semantic/Functional Equivalence

| Aspect | Matched? | Note |
|---|---|---|
| Output layout | Yes/No | ... |
| Same VMI ops | Yes/No | ... |
| Workaround used | Yes/No | ... |
| Unsupported VMI op | Yes/No | ... |
| case2/case3 exists | Yes/No | ... |

**Classification:** [semantically matched / workaround / not matched]

## Per-iteration loop body comparison

| | CCE (N ops) | DSL caseN (N ops) |
|---|---|---|
| Load | ... | ... |
| Cast | ... | ... |
| Store | ... | ... |
| Scalar addr | ... | ... |

## Root causes of gap

1. ...
2. ...

## Conclusion

...
```

## Worked Example: Fa2VsstbNzStoreKernel

See `/path/to/pto-vmi/dsl/Fa2VsstbNzStoreKernel/performance_analysis.md`
for the complete analysis of this kernel, including:

- Theory estimation (128×64 f32→f16, 8192 elements)
- CCE benchmark (vf_real_execute_time=279, 12 ops/iter)
- DSL case1 benchmark (RVEC=669, 21 ops/iter)
- DSL case2 benchmark (RVEC=535, 17 ops/iter)
- DSL case3 benchmark (vf_real_execute_time=281, 12 ops/iter)
- Root cause analysis (missing POST_UPDATE, wrong instruction selection)
- VPTO source code analysis (VMIToVPTO.cpp lowering pattern)

## Batch Example: 35-kernel analysis (2026-07-28)

See [vmi-performance-final-report.md](vmi-performance-final-report.md) for a complete
batch analysis of 35 DSL kernels vs CCE, including:

- Methodology (`vf_real_execute_time` vs VF compute time decomposition)
- Results table (35 kernels with Theory/CCE/DSL/Gap/Status)
- CCE vs theory gap analysis
- CCE vs DSL gap decomposition (MTE2 wait vs VF compute)
- MTE2 instruction selection divergence (CCE `TLoad.hpp` vs PTOAS `VPTOExpandWrapperOps.cpp`)
- Per-kernel instruction comparison (12 kernels detailed)
- Summary: 31 OK, 2 MODERATE, 2 DSL FASTER

## Quick Reference: Key Formulas

```
# Metrics from instr_log.dump
vf_real_execute_time = (PUSHQ_VF_tick - WAIT_FLAG_tick) - 2  (includes MTE2 wait)
VF_compute = last_RVEC_tick - first_RVEC_tick                 (vector compute only)
MTE2_wait = first_RVEC_tick - WAIT_FLAG_tick

# Relationship
vf_real_execute_time = MTE2_wait + VF_compute + overhead(~2)

# Theory estimation
VF_overhead = 44 + max_instr_latency
MTE2_cycles = 381 + mte2_bytes / 29.5
MTE3_cycles = 284 + mte3_bytes / 30.2
VEC_busy = n_iters × per_iter_cycles + VF_overhead
IPC = RVEC_EX_count / VF_compute
EPC = total_elements / VF_compute
per_iter = max(compute, load, store, slide) + 5
```

## Quick Reference: Gap Thresholds

| Metric | Good | Moderate | Concern |
|---|---|---|---|
| DSL vs CCE VF compute gap | < 10% | 10-50% | > 50% |
| DSL vs CCE vf_real gap | < 10% | 10-50% | > 50% (check MTE2 wait decomposition) |
| CCE vs theory gap | < 10% | 10-30% | > 30% |
| IPC | > 1.0 | 0.5-1.0 | < 0.5 |
| EPC vs roofline | > 50% | 25-50% | < 25% |
