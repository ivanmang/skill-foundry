---
name: dsl-baseline-generation-easyasc
disable-model-invocation: true
description: Use when generating initial easyasc-DSL code (Python @kernel() with GMTensor/Tensor/Var) from functional PyTorch. Default target `from easyasc.a2 import *`.
category: ascendc-dev
license: CANN Open Software License Agreement Version 2.0
origin: cannbot
maturity: ready
owner: cannbot
relations:
  specializes: [dsl-baseline-generation]
---

## What I do

Generate `output/{op_name}/{op_name}_dsl.py` — a Python file using **easyasc DSL** (`@kernel()` decorator, `GMTensor` / `Tensor` / `Var` primitives, `<<=` dataflow operator, `with auto_sync()` blocks). This file is both the **algorithm specification** (read by humans / reviewers) and the **codegen input** (read by `OpExec(simulator=False)` to emit AscendC).

This skill replaces `dsl-baseline-generation` in the cake agent. The downstream `dsl-lowering` skill is **not** used afterwards — easyasc has its own codegen.

**Operator scope**: this skill supports **both** target devices via `target_device` (a2|a5; default a2). On **a2** (`from easyasc.a2 import *`, ascend910b — CAKE's evaluation hardware) it covers both Vector and CV/cube operators:
- **Vector** (Sigmoid, Softmax, LayerNorm, ...): A2 UB-only primitives. End-to-end verified on 910B2.
- **CV / cube** (matmul, batched matmul, attention QK^T, ...): A2 also exposes `DBuff`, `Position.L1`, `Position.L0C`, `matmul()`, `GetCubeNum()`, `GetCubeIdx()`. End-to-end verified on 910B2 with bf16 matmul (5/5 precision pass).

On **a5** (`from easyasc.a5 import *`, ascend950) the surface adds A5-specific features — `@vf` register kernels, cumsum-style scan, `Position.L0A`/`L0B` direct access, fp8 micro-cast. Per the a2/a5 design (mirrors fm-easyasc), the a5 path is **simulator-only / report-only** on non-a5 hosts: stage 5 codegen refuses and validation is the DSL file's `__main__` self-check. **Default to a2** unless the op_desc requests `easyasc-a5` or an A5-only primitive is strictly required.

## Sub-Agent Strategy — three-phase split (brief → write → debug)

This skill reads **large reference files** (easyasc primer, pointers to the upstream `ops-easyasc-dsl` docs) that should not pollute the orchestrator context. It also must not run as ONE long sub-agent: heavy reference reads + an iterative simulator debug loop blow up a single sub-agent's context, and an oversized final message can be dropped (`[Tool result missing due to internal error]`). So the orchestrator splits stage 4 into up to three sub-agents that hand off **via files** and report back only short summaries.

### Stage-4 prelude (orchestrator MUST run before delegating)

Before invoking the sub-agent, the **cake orchestrator** computes a `tiling_classification` triple:

1. **Operator category** — from `op_desc.json["category"]` plus inspection of `module_fn` for the typical features (e.g. `torch.sum(dim=)`, `(x-mean)/std*weight+bias`, `torch.matmul`, etc). Buckets: Reduction / NN-Normalization / Elementwise / Loss-Reduce / Pooling / MatMul / Random / Broadcast / Conversion.
2. **TOP3 pitfalls** for that category — from this skill's own `references/constraints/` files (e.g. `reduction.md`, `precision.md`, `tail-safety.md`, `vec-reduction-a2.md`): take the 2–3 most relevant "高频坑" for the matched category.
3. **Conservative starting point** — a safe initial tiling for that category (e.g. for NN-Normalization: fix `hiddenDim ≤ SINGLE_ROW_SIZE` SingleRow path first; for Elementwise: Var-tile `Min(CeilDiv(N,64)*64, TILE_MAX)`).

The triple is injected into the sub-agent prompt as a prelude block named `TILING_PRELUDE`. The constraint files live inside this skill, so no external (now-removed) tiling-design skill is needed.

> **Target device**: the orchestrator also resolves `target_device` (a2|a5) from `output/{op_name}/easyasc_workspace/codegen_status.json` (or `op_desc.json["operator_type"]` = `easyasc-a2` / `easyasc-a5`; default **a2**) and passes it into the prompt so the sub-agent picks the right `from easyasc.<target> import *` line.

### Phase A — design-brief agent (reads the big references, returns a path)

Prompt includes: `op_name`, paths to `op_desc.json` / `{op_name}_functional.py`, `TILING_PRELUDE`, target device + operator surface (a2 default; CV vs Vector hint from grepping `module_fn` for `torch.matmul` / `@` / `F.linear` / `torch.bmm`), `${EASYASC_DSL_HOME}`, and the sections "Algorithm path selection" / "Dtype path" / "TILE sizing" of this SKILL.md.

The agent reads `references/easyasc_dsl_primer.md`, the mandatory `references/constraints/` files for the category (Workflow step 3), ≤2 pointers from `references/easyasc_dsl_pointers.md`, and exactly 1 closest match from `references/output_example/` (dtype instance MUST match op_desc: fp32 → `leaky_relu.py`/`add_rms_norm.py`; bf16/fp16 → `mish_bf16.py`/`rms_norm_bf16.py`). It writes `output/{op_name}/easyasc_workspace/dsl_design_brief.md` (≤100 lines): import line, algorithm style, tiling pattern + TILE_MAX, dtype path, UB tile inventory, top pitfalls (from constraint files), and the example file to copy.

**Final message: brief path + ≤3 lines summary. No file contents.**

### Phase B — DSL writer agent (reads only the brief + functional.py)

Prompt includes: brief path, functional.py path, the "Output requirements" + "Common Pitfalls" + "Verification Checklist" sections, `${EASYASC_DSL_HOME}`. It must NOT re-read the large references — the brief carries the design.

Writes `output/{op_name}/{op_name}_dsl.py`, runs the simulator self-check, pipes output to `scripts/check_ub_usage.py --dsl` (Var-tile recommended; see "TILE sizing"). Self-fix at most 2 rounds, always saving the latest simulator output to `output/{op_name}/easyasc_workspace/sim_check.log`.

**Final message: only `{dsl_path, simulator_pass, max_abs_diff, ub_usage, notes<200}` — no DSL source.**

### Phase C — debug agent (only if B failed; one agent per round, ≤3 rounds)

A fresh agent each round, prompted to read ONLY: the DSL file, `sim_check.log`, the brief, and the constraint file matching the failure. Each round fixes → reruns simulator → overwrites `sim_check.log`. Same final-message contract as B. >3 failed rounds → surface to cake (do not weaken the simulator check).

**Recovery**: if any phase's tool result is lost (e.g. `Tool result missing due to internal error`), do NOT relaunch — the artifacts are on disk: check the brief / DSL file / `sim_check.log` and continue.

Simple ops (Elementwise, ≤2 inputs, single dtype) may merge A+B into one agent; keep C separate.

**Example phase-A delegation** (B/C analogous):
```
Agent({
  description: "Design brief for {op_name} DSL",
  prompt: """Write dsl_design_brief.md for {op_name}.
  TILING_PRELUDE: Category NN-Normalization; TOP3 pitfalls 1.Welford nRec 2.epsilon 3.Normalize cfg; start hiddenDim<=6144 SingleRow.
  Target a2; Vector (UB-only); EASYASC_DSL_HOME=...
  [paste: Algorithm path selection / Dtype path / TILE sizing sections]
  Read primer + category constraints + <=2 pointers + 1 example; write output/{op}/easyasc_workspace/dsl_design_brief.md.
  Final message: brief path + 3-line summary ONLY."""
})
```

**When called directly** (not from cake): execute the workflow below in the current context — no sub-agents. Derive the tiling triple yourself from `op_desc.json["category"]` + this skill's `references/constraints/` files (no external tiling-design skill is required).

## Algorithm path selection

**Default everything to A2 (`from easyasc.a2 import *`).** A2 covers both UB-only Vector primitives and cube primitives needed for matmul.

| `module_fn` features | Algorithm style | Imports | Status |
|---|---|---|---|
| Pure elementwise / reduction / norm / quant / loss (no matmul) | **Vector** (UB-only) | `from easyasc.a2 import *` | ✅ End-to-end verified on 910B2 (Sigmoid 10/10) |
| `torch.matmul` / `@` / `F.linear` / `torch.bmm` / einsum matmul | **CV / cube** (uses A2 cube tiles) | `from easyasc.a2 import *` — `DBuff`/`Position.L1`/`Position.L0C`/`matmul`/`GetCubeNum`/`GetCubeIdx` | ✅ End-to-end verified on 910B2 (A2 cube bf16 matmul 5/5) |
| A5-only features: `@vf` register kernels, `Position.L0A`/`L0B` direct access, cumsum-style scan, fp8 micro-cast | A5-specific | `from easyasc.a5 import *` | 🧪 codegen targets ascend950, not validated on 910B2 — last resort only |

CV/cube examples to mimic (pick by closest pattern):
- **Base cube matmul** — `references/output_example/qk_matmul_batched.py` (A2 cube matmul — DBuff / L0C / matmul / GetCubeNum, identical to upstream). Use for: vanilla matmul, batched matmul, attention QK^T tiles. Upstream mirror: `${EASYASC_DSL_HOME}/agent/example/kernels/a2/qk_matmul_batched.py`.
- **Grouped matmul / MoE (cross-group dispatch)** — `references/output_example/grouped_matmul.py` (**canonical**, A2, fp16 in/out, fp32 L0C accumulator). Extends `qk_matmul_batched.py` with: (1) cross-group core round-robin via `count <<= (count + blocks_in_g) % core_num` (CANN GMMProcess equivalent — keeps cores busy across group boundaries), (2) multi-K-tile accumulate loop with `valid_m/valid_n/valid_k < TILE` padding via `set_constant_to_l1`, (3) mandatory `split_workspace` allocation to keep `userWorkspaceSize > 0` (without it device hangs silently at 507015), (4) `core_num_step = Var(1); core_num_step <<= core_num` alias trick so `range(start, stop, core_num)` doesn't trip codegen `.value=0`. Bias is **not** fused in cube — host-side post-add (the upstream `bias_mmad` BT path was tested and does not work on a2 device). Use for: grouped_matmul, MoE FFN, any algorithm with `for g in range(E): y[rows_g] = x[rows_g] @ w[g]`.
- **Flash attention — PREFILL** (long query S1, square QK/PV GEMMs): `references/output_example/flash_attn_full.py` (online-max rescale, TILE_M=128 M-tiling, BH×ceil(S1/128) parallelism, CvMutex/VcMutex cube↔vec overlap). Causal variants: `flash_attn_full_pj_*_causal.py` (in-kernel col-index + `compare_scalar`/`select` diagonal mask). Use for: standard attention where the query sequence is long (FIA "prefill" / PFA template).
- **Flash attention — DECODE / incremental** (tiny query Sq∈{1,2} vs long KV cache; FIA "decode"/IFA + MTP template): `references/output_example/flash_attn_decode.py` (**canonical**, 5/5 **sim + 910B2 device** verified fp16+bf16, D∈{128,256}). FULL flash online-softmax (running-max rescale, numerically safe for any score range) with **in-kernel normalisation** (single final output — no plugin post-divide). Hard-won a2-sim rules baked in (see file header): `exp` on a narrow `[MH,8]` tile returns **inf** → keep exp'd per-row scalars `[MH,64]`-wide; `[1,MH]` arithmetic is unreliable → use only as transient cmax/cadd output; **clamp exp args ≥ -80** (sim exp overflows on large negatives); a runtime-loop-Var slice offset (`acc[dc*64:...]`) trips codegen → **unroll D-chunks with Python-constant offsets**. For **SPLIT-KV / flash-decoding** (when BH < #cores with long KV), the companion `flash_attn_decode_splitkv.py` is a **two-kernel pipeline** (partial per (head,kv-split) → LSE-combine), 4/4 sim + 910B2 device verified. The decode-specific differences from prefill: (1) **M = Sq** (1 decode / 2 MTP) → ONE tiny query tile padded to `MH=16`, valid rows in the lower quarter `[0, MH/4)`, **no `tiles_m` loop**; (2) parallelism over **work-items (b,n) heads only** (each core streams a head's full KV cache — for cann-bench MHA decode BH=B·N is 32..4096 ≥ 24 cores, so split-KV/flash-decoding cross-core combine is **unnecessary**; the file documents where to add it if BH < cores); (3) bounded cann-bench scores ⇒ **no max-stabilisation, no online rescale** — just `exp` + plain accumulate; (4) emits **un-normalised `acc` + per-row `den`** (plugin divides, dodges the in-kernel `div` odd-row corruption); (5) branch-free **additive causal mask** `mbias [Sq,Skv]` (0/-1e30, plugin-built) for MTP. One kernel serves fp16+bf16 via `q.dtype`-typed L1/P buffers. Use for: MHA/GQA decode, incremental/autoregressive attention, MTP (multi-token-predict).

Vector examples to mimic, by pattern (all marked **canonical** are 2-D and simulator-verified):
- Pure elementwise / activation: **prefer `references/output_example/mish_var_tile.py`** (**Var-tile canonical**, shape-aware UB, same .run serves any N, +41% geomean vs fixed-TILE on mixed-shape bench). For first prototypes or single-target deploys, `leaky_relu.py` (fixed `[1, TILE_N]` 2-D row+col tile) is the simpler fallback. Copy `mish_var_tile.py` for any new elementwise op that sees mixed N (PReLU / ELU / Hardsigmoid / Hardswish / GELU / Swish / Sigmoid all benefit).
- Norm-along-last-dim / per-row reduce-then-scale: `references/output_example/add_rms_norm.py` (**canonical**, replaces the deleted stale `layer_norm.py`; cadd group reduction, `brcb([M,1]→[M,8])`, dup+rec for runtime `1/H`, tail handling via `gm_to_ub_pad`).
- Per-row reduce → row stat (sum/max/min/L1/L2): `references/output_example/sum_reduction_over_a_dimension.py` (**canonical**, 2-D 64×64 tile pattern, demonstrates cadd → brcb → broadcast-mul; chain after this for mean / sqrt / abs variants).
- Softmax (single op, 3-pass tiled): `references/output_example/softmax.py` (**canonical**, supports H multiples of 64). For non-aligned H or softmax-fused-in-attn, see `flash_attn_score.py` / `flash_attn_full.py`.
- Cumsum / scan: `references/output_example/cumsum.py`.

## Prerequisites

- `${EASYASC_DSL_HOME}` is set to the root of `ops-easyasc-dsl` (cake stage 0 enforces this). It is needed at **runtime** (PYTHONPATH for `import easyasc.*`, simulator, codegen scripts), not for documentation reads — all docs and examples are mirrored locally under `references/`.
- `${EASYASC_DSL_HOME}/easyasc/` exists (cake stage 0 runs `bash ${EASYASC_DSL_HOME}/agent/scripts/init.sh` to restore the runtime tarball on first use).
- `output/{op_name}/{op_name}_functional.py` exists (from the `functional-conversion` stage).
- `output/{op_name}/{op_name}_op_desc.json` exists (from the `op-desc-generation` stage).

## Workflow

1. **Read input**: `output/{op_name}/{op_name}_functional.py`.
2. **Required primer**: read `references/easyasc_dsl_primer.md` (5–10 minutes; covers the minimum viable DSL surface).
3. **Mandatory constraint reads — by operator category** (NEW, P0 fix — added after a debugging session where a sub-agent reproduced 5 separate known-pitfall failures because none of these files were proactively loaded):

   Look at the `TILING_PRELUDE` category injected by the orchestrator (or, when called standalone, classify the op yourself from `op_desc.json["category"]` + `module_fn` features). Then **read the matching row's constraint files in full** before opening any example:

   | Category (from TILING_PRELUDE) | Mandatory reads (under `references/constraints/`) |
   |--------------------------------|---------------------------------------------------|
   | **Reduction**, **NN-Normalization**, **Loss-Reduce** | `vec-reduction-a2.md` (cadd group semantics + brcb broadcast), `reduction.md` (multi-pass row stats), `autosync.md` (V↔MTE pipe edges only — control-lane Var reads are NOT auto-synced with vec writes), `tail-safety.md` (`valid_h`/`valid_m` at GM boundary, full local tile shape) |
   | **Elementwise**, **Loss-Elementwise** | `autosync.md`, `tail-safety.md` |
   | **MatMul** (CV path) | `vec-reduction-a2.md` (if a vec postprocess is fused), `tiling.md`, `datamove.md` (L1/L0 staging), `autosync.md` |
   | **Pooling**, **Conversion**, **Random**, **Broadcast** | `tail-safety.md`, plus the closest pattern doc from `easyasc_dsl_pointers.md` |

   These four files are small (each <300 lines) and answer ~90% of the recurring A2-DSL pitfalls: cadd-is-not-whole-reduce, `[M,1]→[M,8]` brcb idiom, `auto_sync()` doesn't cross V→MTE2, partial-load auto-zero padding. Skipping them is the #1 cause of "simulator passed, device gave wrong/garbage output" bugs.

4. **Optional targeted depth**: pick **at most 2** docs from `references/easyasc_dsl_pointers.md` based on the operator's compute pattern (e.g. an `api_reference` page for exact APIs, plus a `kernel_patterns` page for a similar topology). Do not preload all docs.
5. **Concrete example**: in `references/output_example/`, find the file most similar to `{op_name}` (by computation pattern, not by name). For norm/reduce ops the canonical reference is `add_rms_norm.py` (replaces the deleted stale `layer_norm.py`). For elementwise ops, the 2-D allocation pattern in `output/Sigmoid/Sigmoid_dsl.py` or `output/ReLU/ReLU_dsl.py` is the working baseline — the in-skill `leaky_relu.py` still has a STALE 1-D allocation banner. Read the chosen file carefully. If no close match locally — only then — run `${EASYASC_DSL_HOME}/agent/scripts/select_kernel_example.py` to search the upstream library.
6. **Generate** `output/{op_name}/{op_name}_dsl.py` — output requirements (dtype instance rules, `@kernel()` structure, `build_codegen_inputs`): `references/implementation-details.md` §Output requirements.
7. **Self-check**: run `python output/{op_name}/{op_name}_dsl.py`. The simulator should pass `torch.testing.assert_close` against the reference. If it fails, debug and fix the DSL (do **not** soften the assertion or skip the check).
8. Continue to the next stage in the cake workflow (`easyasc-codegen`).

## When NOT to use

- Not when `{op_name}_functional.py` is missing — run the `functional-conversion` stage first.
- Not for hand-writing AscendC directly — easyasc has its own codegen; the `dsl-lowering` skill is **not** used downstream of this one.
- Not for A5 device-validated output on non-A5 hosts — the a5 path is simulator-only / report-only there.

Fallback: if `${EASYASC_DSL_HOME}` is unset or the simulator cannot run, stop at the cake stage-0 gate and report — do not generate unvalidated DSL.

## Verification Checklist (must all be YES)

- [ ] Top-level import is `from easyasc.a2 import *` (DEFAULT — Vector path). Only use `from easyasc.a5 import *` if cube primitives are strictly required; if so, the choice must be flagged in PROGRESS.md (CV path is not end-to-end validated)
- [ ] Kernel function is decorated with `@kernel()`
- [ ] Kernel function name is exactly `{op_name}_custom`
- [ ] Parameters are annotated as `GMTensor` / `Var`
- [ ] Argument order is `input GMTensor* → output GMTensor* → Var*`
- [ ] All on-chip buffers carry an explicit `Position`
- [ ] All data movement is inside `with auto_sync():`
- [ ] Implementation is complete — no placeholders, no simplifications, no skipped steps
- [ ] All input tensors are loaded; all reductions accumulate across tiles
- [ ] Module-level `build_codegen_inputs()` returns `(input_tensors..., output_tensors..., var_scalars...)` in argument order
- [ ] `if __name__ == "__main__":` block calls `build_codegen_inputs()`, runs `OpExec(..., simulator=True)`, asserts vs torch reference
- [ ] Running `python {op_name}_dsl.py` prints `max_abs_diff` and exits 0
- [ ] **No `Var.value` reads inside the kernel body** — runtime-variable shapes must use `CeilDiv` / `var_div` / `Min` / `Max` (see `references/implementation-details.md` §Common Pitfalls)
- [ ] **Simulator self-check covers ≥ 2 distinct `Var` value combinations** — proves the kernel is not baked to a single shape
- [ ] **TILE pattern + UB utilization verified**:
      Recommended: write a **Var-tile** DSL (`tile_var = Min(64*CeilDiv(N, 64), TILE_MAX)`, see `references/output_example/mish_var_tile.py`). Run `python3 path/to/{op}_dsl.py 2>&1 | python3 skills/dsl-baseline-generation-easyasc/scripts/check_ub_usage.py --dsl path/to/{op}_dsl.py`; exit 0 required.
      Legacy: if you used fixed-TILE (e.g. simple first prototype copying `leaky_relu.py`), run the same script **without `--dsl`** and require utilization ≥ 30%; otherwise bump TILE or migrate to Var-tile.
      Exception: memory-tight / cadd-granularity-bound ops can ignore with PROGRESS.md justification.
- [ ] **DSL dtype instance matches op_desc dtype** (universal rule: vec compute is always fp32 in UB; caller dtype only adds boundary cast):
      - op_desc input dtype is **fp32** → start from `leaky_relu.py` (elementwise) or `add_rms_norm.py` (norm). DSL uses `Tensor(DT.float, ...)` only, `build_codegen_inputs` returns fp32 tensors.
      - op_desc input dtype is **bf16 / fp16** → start from `mish_bf16.py` (elementwise) or `rms_norm_bf16.py` (norm). DSL declares BOTH caller-dtype and fp32 UB tiles + uses `cast()` at every GM↔UB boundary, `build_codegen_inputs` returns bf16/fp16 tensors.
      - Mismatch (fp32-only DSL with bf16 op_desc) triggers a 3-5× HBM host-cast warning at stage 6 and is rejected unless explicitly justified in PROGRESS.md.
      - **Do NOT try to write one unified DSL with `if x.dtype is DT.float: ...`** — easyasc's `@kernel()` AST rewrites `if` to `with If(cond):` context managers that execute both branches' Python bodies, so the gating doesn't work. See "Dtype path" section for the AST constraint and the two-file pattern.

If any checkbox fails, fix the DSL before reporting completion. Do not weaken the simulator check.

## Output files

- `output/{op_name}/{op_name}_dsl.py`  — the easyasc DSL, naming-compliant and simulator-verified

## Notes

- Do NOT generate AscendC C++ here — that is `easyasc-codegen`'s job in the next stage.
- Do NOT call `OpExec(..., simulator=False)` from this stage — that triggers full codegen + build, which belongs to the next skill.
- If the simulator check fails consistently, surface the error to cake; do not paper over it. Common root causes: argument order, missing `auto_sync` wrap, wrong `Position`, mis-shaped Tensor allocation.
