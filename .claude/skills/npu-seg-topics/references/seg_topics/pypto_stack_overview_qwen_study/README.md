# PyPTO Stack Overview — Qwen3 Decode Study

## Purpose

End-to-end study of how PyPTO compiles a real Transformer decode layer (Qwen3-32B single layer)
from Python DSL → 30 compiler passes → hardware-executable CCE C++ on A5 NPU (Ascend950).

**Model:** `test_qwen3_split_updown.py` — Qwen3-32B decode, `split=UP_DOWN` applied at key
AIC→AIV fusion sites.
**Target:** A5 (`dav-c310`, Ascend950PR_9599)
**Compiler:** New pypto + ptoas (PTOAS_ROOT = `~/PTOAS-official/build/tools/ptoas`)
**Server:** `happybot@192.168.0.106`

---

## Latest Regression Results (2026-05-08)

**Date:** 2026-05-08
**Server:** happybot@192.168.0.106 (pto-b10)
**pypto commit:** `cba8594c` (test: end-to-end manual_scope 2-stage pipeline)
**pypto-lib commit:** `23fe87c` (Re-enable DSv4 SwiGLU clamp)
**PTOAS commit:** `7961271` (Merge PR #644 — ptobc tdequant v0)

### Compilation Results

| Test | InCore Functions | AIC Kernels | AIV Kernels | Errors | Status |
|------|-----------------|-------------|-------------|--------|--------|
| Qwen3 split=UP_DOWN | 15 | 8 | 10 | 0 | ✅ PASS |

- **15 InCore functions** compiled cleanly (matches baseline of 15)
- **3 split=UP_DOWN Group wrappers** (incore_5, incore_9, incore_14) all have TPUSH/TPOP correctly generated
- **0 compilation errors** — clean build
- Only perf hints (PH001 TileInnermostDimGranularity) on tile store/load innermost dim = 4B
- Pass pipeline: 35 intermediate dumps generated (expanded from 30 due to new passes)

### A5 Sim Regression

| Test | Compile | Runtime | Status |
|------|---------|---------|--------|
| qk_attn_incore5 | ✅ Clean | ⚠️ 0 tests ran (sim lib missing) | Compiled OK |
| pypto_add | ❌ N/A | — | Not in supported test list |

**Note:** `qk_attn_incore5` compiled without errors but the gtest binary reported 0 tests
(simulator shared library `libnpu_drv_camodel.so` not found at runtime). The kernel
compilation itself is clean — same as baseline. `pypto_add` is not a recognized test
case in the current pto-isa-ptoas-ST framework; available basic add test is `tadd`.

### Key Changes Since Last Baseline (2026-04-23)

#### Pypto (424 files, +53K/-13K lines)
- **New passes added:** `InlineFunctions` (#1307), `AutoTileMatmulL0`, `InjectGMPipeBuffer`,
  `DeriveCallDirections`, `DeriveManualScopeDeps`, `SplitVectorKernel`, `LegalizePTOBufferReuse`
- **Removed:** `InsertSync` pass (replaced by PTOAS GraphSyncSolver)
- **New DSL features:** `manual_scope` DSL support, call arg directions, distributed compiled program
- **Refactor:** TPOP chain reordering → `TPOP_TFree finalizer`; warning verifier → diagnostic check registry
- **New runtime:** `worker.py`, `device_tensor.py`, `distributed_runner.py`
- **New examples:** Qwen3 JIT decode models (`qwen3_jit/`), paged attention SPMD

#### Pypto-lib (107 files, +18K/-11K lines)
- **LLM serving engine:** Full `llm/core/` with engine, executor, KV cache, tokenizer, sampler
- **Model reorganization:** Qwen3-14B/32B models moved from `examples/` to `models/` directory
- **DeepSeek V4:** New decode models (MoE router, sparse attention, SWA, HC pre/post)
- **Golden testing:** New `spec.py`, improved `validation.py`

#### PTOAS (261 files, +23K/-2K lines, v0.28→v0.36)
- **GraphSyncSolver:** Major new sync solver subsystem (EventIdSolver, GraphSolver, MemInfo,
  SyncSolver, SyncSolverCodeGen, SyncSolverIR, SyncSolverIRTranslator)
- **New passes:** `MaterializeTileHandles`, `AssignDefaultFrontendPipeId`, `InjectBarrierAllSync`,
  `LowerFrontendPipeOps` (rewritten)
- **PTO IR:** 3629-line rewrite of PTO.cpp, new ops and attributes
- **PTOBC:** v0 roundtrip tests for tdequant, frontend_pipe, func_call, internal_pipe
- **TPushTPop:** Extensive new lit tests for frontend pipe, globaltensor, multi-id, mixed split

### Bugs Fixed (upstream)
- Pypto #1296: preserve loop-carried tensor rebinds in orchestration ForStmt
- Pypto #1293: Expand scalar SSA defs when checking call-site loop-variance
- Pypto #1288: Set TileType memory_space from target_memory in DeduceTileLoadType
- PTOAS #644: ptobc v0 support for tdequant
- PTOAS #641: relax tmrgsort format2 tmp shape check
- PTOAS #628: port hivm-gss (HIVM GraphSyncSolver port)

---

---

## Model Input / Output Tensors

| Tensor | Shape | Dtype | Role |
|--------|-------|-------|------|
| `hidden_states` | [16, 8192] | BF16 | Input token embeddings (batch=16, hidden=8192) |
| `seq_lens` | [16] | INT32 | Context length per batch item |
| `rope_cos`, `rope_sin` | [4096, 128] | FP32 | Rotary positional encoding tables |
| `k_cache`, `v_cache` | [524288, 128] | BF16 | KV cache (batch × kv_heads × max_seq rows) |
| `input_rms_weight` | [1, 8192] | FP32 | Pre-attention RMSNorm scale |
| `wq` | [8192, 8192] | BF16 | Query projection weight |
| `wk`, `wv` | [8192, 1024] | BF16 | Key/Value projection (GQA, 8 KV heads) |
| `wo` | [8192, 8192] | BF16 | Output projection weight |
| `post_rms_weight` | [1, 8192] | FP32 | Post-attention RMSNorm scale |
| `w_gate`, `w_up` | [8192, 25600] | BF16 | MLP gate / up projection weights |
| `w_down` | [25600, 8192] | BF16 | MLP down projection weight |
| `out` | [16, 8192] | BF16 | Output token embeddings |

---

## Computation Graph — Scope Structure

The decode layer is organized into 3 scopes. Each `with pl.at(level=CORE_GROUP, ...)` block
compiles into one InCore function (or a Group of AIC+AIV for `split=UP_DOWN`).

```
hidden_states [16, 8192] BF16
        │
        ▼ ════════════ SCOPE 1: RMSNorm + Q/K/V Projections ════════════
        │
        ├─ RMSNorm (variance→inv_rms→normalize)
        │    pl.at(CORE_GROUP)                          incore_0  AIV
        │    output: normed_tile [16, 8192] BF16
        │
        ├─ Q projection: normed_tile [16,8192] @ Wq [8192,8192]
        │    pl.at(CORE_GROUP, chunked_loop_optimizer)  incore_1  AIC
        │    output: q_proj [16, 8192] FP32  ──────────────────────────► GM
        │
        └─ K/V projection: normed_tile @ Wk, Wv
             pl.at(CORE_GROUP, chunked_loop_optimizer)  incore_2  AIC
             output: k_proj [16, 1024] FP32, v_proj [16, 1024] FP32 ──► GM
        │
        ▼ ════════════ SCOPE 2: RoPE + KV Cache + Attention ════════════
        │
        ├─ Init q_padded zeros
        │    pl.at(CORE_GROUP)                          incore_3  AIV
        │
        ├─ RoPE rotate Q/K + write k_cache, v_cache
        │    pl.at(CORE_GROUP, chunked_loop_optimizer)  incore_4  AIV
        │    reads: q_proj, k_proj, v_proj from GM
        │    writes: k_cache, v_cache [524288,128] BF16 ─────────────► GM
        │            all_q_padded [16384, 128] BF16 ─────────────────► GM
        │
        ├─ QK matmul + attn_scale  ◄── split=UP_DOWN ──►  TPUSH/TPOP
        │    pl.at(CORE_GROUP, [auto_chunk, split(UP_DOWN)])
        │    ┌─ incore_5_aic  AIC: TLOAD K(DN) + TLOAD Q + TMATMUL → TPUSH
        │    └─ incore_5_aiv  AIV: TPOP → TMULS(×attn_scale) → TFREE → TSTORE
        │    Group wrapper: incore_5
        │    output: all_raw_scores [1024, 64] FP32 ────────────────► GM
        │
        ├─ Softmax: fillpad + row_max + exp + row_sum
        │    pl.at(CORE_GROUP, chunked_loop_optimizer)  incore_6  AIV
        │    reads: all_raw_scores from GM
        │    output: all_exp_padded [1024,64] BF16
        │             all_cur_mi [512,1] FP32, all_cur_li [512,1] FP32 ► GM
        │
        ├─ SV matmul: softmax_scores @ V_cache
        │    pl.at(CORE_GROUP, chunked_loop_optimizer)  incore_7  AIC
        │    output: all_oi_tmp [1024, 128] FP32 ──────────────────► GM
        │
        └─ Online-softmax accumulate + normalise → attn_out
             pl.at(CORE_GROUP)                          incore_8  AIV
             output: attn_out [16, 8192] BF16 ──────────────────────► GM
        │
        ▼ ════════════ SCOPE 3: Output Proj + RMSNorm + MLP ════════════
        │
        ├─ Output proj + residual add  ◄── split=UP_DOWN ──►  TPUSH/TPOP
        │    pl.at(CORE_GROUP, [auto_chunk, split(UP_DOWN)])
        │    ┌─ incore_9_aic  AIC: TMATMUL_ACC(attn_out @ Wo) → TPUSH
        │    └─ incore_9_aiv  AIV: TPOP → TADD(+hidden_states) → TFREE → TSTORE
        │    Group wrapper: incore_9
        │    output: resid1_tile [16, 8192] FP32 ──────────────────► GM
        │
        ├─ Post-attention RMSNorm
        │    pl.at(CORE_GROUP)                          incore_10  AIV
        │    output: post_norm_tile [16, 8192] BF16 ───────────────► GM
        │
        ├─ Gate projection: post_norm @ W_gate
        │    pl.at(CORE_GROUP)                          incore_11  AIC
        │    output: gate_acc [16, 256] FP32 tile ──────────────────► GM
        │
        ├─ Up projection: post_norm @ W_up
        │    pl.at(CORE_GROUP)                          incore_12  AIC
        │    output: up_acc [16, 256] FP32 tile ────────────────────► GM
        │
        ├─ SiLU: gate * sigmoid(gate) * up
        │    pl.at(CORE_GROUP, chunked_loop_optimizer)  incore_13  AIV
        │    reads: gate_acc, up_acc from GM
        │    output: mlp_tile [16, 25600] BF16 ──────────────────── ► GM
        │
        └─ Down proj + residual add  ◄── split=UP_DOWN ──►  TPUSH/TPOP
             pl.at(CORE_GROUP, [auto_chunk, split(UP_DOWN)])
             ┌─ incore_14_aic  AIC: TMATMUL_ACC(mlp @ W_down) → TPUSH
             └─ incore_14_aiv  AIV: TPOP → TADD(+resid1_tile) → TFREE → TSTORE
             Group wrapper: incore_14
             output: out [16, 8192] BF16 ────────────────────────► GM
        │
        ▼
   out [16, 8192] BF16
```

---

## InCore Function Map — 15 Functions (pass 19 ExpandMixedKernel)

| # | Function | Type | Compute | TPUSH/TPOP |
|---|----------|------|---------|-----------|
| 0 | `incore_0` | AIV | Input RMSNorm: sq_sum → inv_rms → normalize → normed_tile | — |
| 1 | `incore_1` | AIC | Q projection: normed_tile [16,8192] @ Wq [8192,8192] → q_proj | — |
| 2 | `incore_2` | AIC | K/V projection: normed_tile @ Wk/Wv → k_proj, v_proj | — |
| 3 | `incore_3` | AIV | Init q_padded zeros [16384,128] | — |
| 4 | `incore_4` | AIV | RoPE rotate Q/K + write k_cache/v_cache + fill q_padded | — |
| **5** | **`incore_5` (Group)** | **AIC+AIV** | **QK matmul [16,128]×[128,64] + attn_scale multiply** | ✅ **TPUSH/TPOP** |
| 5a | `incore_5_aic` | AIC | TLOAD K(DN) + TLOAD Q + TMOV L1→L0A/L0B + TMATMUL + TPUSH | ✅ |
| 5b | `incore_5_aiv` | AIV | TPOP + TMULS(×0.0884) + TFREE + TSTORE→GM | ✅ |
| 6 | `incore_6` | AIV | Softmax: fillpad + row_max + exp + cast + row_sum → exp_padded, mi, li | — |
| 7 | `incore_7` | AIC | SV matmul: exp_scores [16,64] @ V_cache [64,128] → oi_tmp | — |
| 8 | `incore_8` | AIV | Online-softmax accumulate + normalise: weighted sum → attn_out | — |
| **9** | **`incore_9` (Group)** | **AIC+AIV** | **Output proj attn_out @ Wo + residual add hidden_states** | ✅ **TPUSH/TPOP** |
| 9a | `incore_9_aic` | AIC | TMATMUL + TMATMUL_ACC (K-tile loop) + TPUSH | ✅ |
| 9b | `incore_9_aiv` | AIV | TPOP + TADD(+hidden_states F32) + TFREE + TSTORE→GM | ✅ |
| 10 | `incore_10` | AIV | Post-attention RMSNorm → post_norm_tile | — |
| 11 | `incore_11` | AIC | Gate projection: post_norm [16,8192] @ W_gate [8192,256] tile | — |
| 12 | `incore_12` | AIC | Up projection: post_norm [16,8192] @ W_up [8192,256] tile | — |
| 13 | `incore_13` | AIV | SiLU: gate * sigmoid(gate) * up → mlp_tile BF16 | — |
| **14** | **`incore_14` (Group)** | **AIC+AIV** | **Down proj mlp @ W_down + residual add** | ✅ **TPUSH/TPOP** |
| 14a | `incore_14_aic` | AIC | TMATMUL + TMATMUL_ACC (MLP-tile loop) + TPUSH | ✅ |
| 14b | `incore_14_aiv` | AIV | TPOP + TADD(+resid1_tile F32) + TFREE + TSTORE→GM | ✅ |

> **Note:** Gate (incore_11) and Up (incore_12) are separate pure-AIC blocks because two
> matmuls in one `split=UP_DOWN` block violates the compiler's `tpop→use→tfree→next tpop`
> ordering rule. SiLU (incore_13) reads from GM and is pure AIV.

---

## TPUSH/TPOP Details for the 3 Group Functions

### incore_5 — QK matmul + attn_scale

**DSL:**
```python
with pl.at(level=pl.Level.CORE_GROUP,
           optimizations=[pl.auto_chunk, pl.split(pl.SplitMode.UP_DOWN)]):
    for sb in pl.parallel(ctx_blocks, chunk=SB_BATCH):
        k_tile      = pl.slice(k_cache, [SEQ_TILE, HEAD_DIM], [cache_row0, 0])
        raw_scores  = pl.matmul(q_padded, k_tile, b_trans=True, out_dtype=pl.FP32)
        scaled      = pl.mul(raw_scores, attn_scale)    # ← Vec op → AIC/AIV boundary
        all_raw_scores = pl.assemble(all_raw_scores, scaled, [sb * Q_HEAD_PAD, 0])
```

**C2V FIFO params:** `TPipe<0, DIR_C2V, slot=4096B, depth=8>`, `TILE_UP_DOWN`
(`slot = 16×64×4B`, each AIV subblock pops 8×64 rows)

**AIC CCE (key lines):**
```cpp
// Load K transposed (DN layout), Load Q, Move L1→L0A/L0B
TLOAD(k_mat, k_gm_dn);           // MTE2: GM→L1, DN layout (K^T)
TLOAD(q_mat, q_gm);              // MTE2: GM→L1
TMOV(q_left, q_mat);             // MTE1: L1→L0A
TMOV(k_right, k_mat);            // MTE1: L1→L0B
TMATMUL(acc, q_left, k_right);   // M: [16,128] × [128,64] → Acc [16,64] FP32
TPUSH<TPipe<0, DIR_C2V, 4096, 8>,
      Tile<Acc, float, 16, 64, ColMajor, ..., 1024>,
      TILE_UP_DOWN>(pipe, acc);   // FIX: push L0C → C2V FIFO
```

**AIV CCE (key lines):**
```cpp
int64_t subblk = get_subblockid();   // 0 = upper 8 rows, 1 = lower 8
TPOP<TPipe<0, DIR_C2V, 4096, 8>,
     Tile<Vec, float, 8, 64, RowMajor, ..., 512>,
     TILE_UP_DOWN>(pipe, vec);        // S: Vec tile [8,64]
TMULS(scaled, vec, attn_scale);      // V: scalar multiply
TFREE<TPipe<0, DIR_C2V, 4096, 8>, TILE_UP_DOWN>(pipe);
TSTORE(gm_scores, scaled);           // MTE3: offset = (sb*16 + subblk*8)*64
```

**Pipeline:**
```
AIC: TLOAD K(DN)─►TLOAD Q─►TMOV→L0A/L0B─►TMATMUL─►TPUSH
                                                        │ C2V FIFO (4096B×8)
AIV:                                              TPOP─►TMULS─►TFREE─►TSTORE→GM
```

---

### incore_9 — Output proj + residual add

**DSL:**
```python
with pl.at(level=pl.Level.CORE_GROUP,
           optimizations=[pl.auto_chunk, pl.split(pl.SplitMode.UP_DOWN)]):
    for ob in pl.parallel(q_out_blocks, chunk=4):
        o_acc = pl.matmul(attn_out[b0, 0:K], wo[0:K, o0], out_dtype=pl.FP32)
        for kb in pl.range(1, hidden_blocks):
            o_acc = pl.matmul_acc(o_acc, attn_out[b0, k0:k0+K], wo[k0:k0+K, o0])
        resid = pl.cast(hidden_states[b0, o0:o0+64], pl.FP32)
        resid_sum = pl.add(o_acc, resid)      # ← Vec op → AIC/AIV boundary
        resid1_tile = pl.assemble(resid1_tile, resid_sum, [0, o0])
```

**C2V FIFO params:** `TPipe<0, DIR_C2V, slot=4096B, depth=8>`, `TILE_UP_DOWN`

**AIC CCE (key lines):**
```cpp
TMATMUL(acc, a_left, w_right);           // first K-tile
for kb in [1, hidden_blocks):
    TMATMUL_ACC(acc, ak_left, wk_right); // accumulate remaining K-tiles
TPUSH<TPipe<0, DIR_C2V, 4096, 8>,
      Tile<Acc, float, 16, 64, ..., 1024>,
      TILE_UP_DOWN>(pipe, acc);
```

**AIV CCE (key lines):**
```cpp
TPOP<TPipe<0, DIR_C2V, 4096, 8>,
     Tile<Vec, float, 8, 64, ..., 512>,
     TILE_UP_DOWN>(pipe, matmul_vec);
TADD(resid_sum, matmul_vec, hidden_vec); // V: residual add (FP32)
TFREE<TPipe<0, DIR_C2V, 4096, 8>, TILE_UP_DOWN>(pipe);
TSTORE(gm_resid1, resid_sum);
```

---

### incore_14 — Down proj + residual add

**DSL:**
```python
with pl.at(level=pl.Level.CORE_GROUP,
           optimizations=[pl.auto_chunk, pl.split(pl.SplitMode.UP_DOWN)]):
    for dob in pl.parallel(hidden_blocks, chunk=4):
        down_acc = pl.matmul(mlp_tile[0, 0:MLP], w_down[0:MLP, d0], out_dtype=pl.FP32)
        for ob in pl.range(1, mlp_out_blocks):
            down_acc = pl.matmul_acc(down_acc, mlp_tile[0, o0:o0+MLP], w_down[o0:o0+MLP, d0])
        out_chunk = pl.add(down_acc, resid1_tile[0, d0:d0+K])  # ← Vec op → boundary
        out = pl.assemble(out, pl.cast(out_chunk, pl.BF16), [b0, d0])
```

**C2V FIFO params:** `TPipe<0, DIR_C2V, slot=8192B, depth=8>`, `TILE_UP_DOWN`
(larger slot: `16×128×4B`, output hidden dim is 128 not 64)

**AIC CCE (key lines):**
```cpp
TMATMUL(acc, mlp_left, wdown_right);
for ob in [1, mlp_out_blocks):
    TMATMUL_ACC(acc, mlp_ob_left, wdown_ob_right);
TPUSH<TPipe<0, DIR_C2V, 8192, 8>,
      Tile<Acc, float, 16, 128, ..., 1024>,
      TILE_UP_DOWN>(pipe, acc);
```

**AIV CCE (key lines):**
```cpp
TPOP<TPipe<0, DIR_C2V, 8192, 8>,
     Tile<Vec, float, 8, 128, ..., 512>,
     TILE_UP_DOWN>(pipe, down_vec);
TADD(out_chunk, down_vec, resid_vec); // V: residual add (FP32)
TFREE<TPipe<0, DIR_C2V, 8192, 8>, TILE_UP_DOWN>(pipe);
TSTORE(gm_out, cast_bf16);           // MTE3: cast FP32→BF16 + store
```

---

## C2V FIFO Parameters Compared

| Function | Compute | Tile (AIC push) | Tile (AIV pop) | Slot size | Vec op |
|----------|---------|-----------------|----------------|-----------|--------|
| `incore_5` | Q@K^T + scale | Acc[16,64] FP32 | Vec[8,64] FP32 | 4096 B | TMULS |
| `incore_9` | out_proj + add | Acc[16,64] FP32 | Vec[8,64] FP32 | 4096 B | TADD |
| `incore_14` | down_proj + add | Acc[16,128] FP32 | Vec[8,128] FP32 | 8192 B | TADD |

All three use: `pipe_id=0`, `DIR_C2V`, `depth=8`, `TILE_UP_DOWN`, `get_subblockid()` on AIV.

---

## DSL Rule: How to Trigger split=UP_DOWN

```python
# Required:
# 1. optimizations=[pl.auto_chunk, pl.split(pl.SplitMode.UP_DOWN)]   ← list syntax
# 2. At least one Vec op after pl.matmul/pl.matmul_acc                ← Acc→Vec boundary
# 3. Only ONE matmul chain per pl.at block                            ← compiler constraint

# ✅ Works: single matmul chain + Vec op
with pl.at(level=pl.Level.CORE_GROUP,
           optimizations=[pl.auto_chunk, pl.split(pl.SplitMode.UP_DOWN)]):
    acc = pl.matmul(a, w, out_dtype=pl.FP32)
    out = pl.add(acc, residual)       # Vec op → TPUSH/TPOP

# ❌ Fails: two matmul chains (gate + up) in one block
# Error: tpop chains must be ordered tpop->use->tfree->next tpop
with pl.at(level=pl.Level.CORE_GROUP,
           optimizations=[pl.auto_chunk, pl.split(pl.SplitMode.UP_DOWN)]):
    gate = pl.matmul(x, w_gate, out_dtype=pl.FP32)
    up   = pl.matmul(x, w_up,   out_dtype=pl.FP32)  # ← second matmul = error
    silu = pl.mul(gate * sigmoid(gate), up)
```

---

## Pass Pipeline Summary (30 passes)

| Pass | Name | Key transformation |
|------|------|--------------------|
| 00 | Frontend | `@pl.program` parsed, `pl.tensor.*` ops |
| 01–04 | UnrollLoops, CtrlFlow, SSA, Simplify | Normalization |
| 05–08 | NormalizeStmt, FlattenCall, SplitChunked, InterchangeChunk | Loop prep |
| 09 | OutlineHierarchyScopes | Scope hierarchy extracted |
| **10** | **OutlineIncoreScopes** | **15 InCore functions extracted** |
| 11 | OutlineClusterScopes | Cluster isolation |
| **12** | **ConvertTensorToTileOps** | **`pl.tensor.*` → `pl.tile.*`**, `b_trans` → DN layout |
| 13 | OptimizeOrchTensors | Orchestration tensor opts |
| 14 | FlattenTileNdTo2D | ND tile shapes → 2D |
| **15** | **InferTileMemorySpace** | **Mat/Left/Right/Acc/Vec assigned** |
| 16–17 | ResolveTransposeLayout, ResolveBackendOpLayouts | Layout finalization |
| 18 | NormalizeStmtStructure | Cleanup |
| **19** | **ExpandMixedKernel** | **AIC/AIV/Group split; TPUSH/TPOP/TFREE inserted** |
| 20 | SplitVectorKernel | AIV subblock split (`get_subblockid`) |
| 21–23 | NormalizeReturnOrder, LowerPipelineLoops, CanonicalizeIOOrder | IR normalization |
| 24–27 | InitMemRef, MemoryReuse, LegalizePTOBufferReuse, AllocateMemoryAddr | Memory allocation |
| 28–29 | FuseCreateAssembleToSlice, Simplify | Final opts |

### Pass 10 → Pass 19 IR evolution for `incore_5`

**Pass 10 (after OutlineIncoreScopes)** — tensor-level, type unassigned:
```python
@pl.function    # type not yet known
def qwen3_decode_split_incore_5(self, all_raw_scores, sb_co_idx, ctx_blocks,
                                 b_idx, kvh, k_cache, q_padded, ...):
    for sb_inner in pl.parallel(64, ...):
        if (sb_co_idx * 64 + sb_inner) < ctx_blocks:
            k_tile     = pl.tensor.slice(k_cache, [64,128], [cache_row0, 0])
            raw_scores = pl.tensor.matmul(q_padded, k_tile,
                             b_trans=True, out_dtype=pl.FP32)   # b_trans not yet resolved
            scaled     = pl.tensor.mul(raw_scores, 0.0884)
            all_raw_scores = pl.tensor.assemble(all_raw_scores, scaled, [sb*16, 0])
```

**Pass 12 (after ConvertTensorToTileOps)** — tile ops, DN layout appears:
```python
# k_cache gets TensorView(layout=DN) annotation
k_tile: pl.Tile[[128,64], BF16, Mem.Mat, TileView(blayout=RowMajor, slayout=ColMajor)]
    = pl.tile.load(k_cache, [cache_row0,0], [64,128], [64,128],
                   target_memory=Mem.Mat, transpose=True)   # ← DN layout
raw_scores: pl.Tile[[16,64], FP32, Mem.Acc]
    = pl.tile.matmul(q_left, k_right)
scaled: pl.Tile[[16,64], FP32, Mem.Vec]
    = pl.tile.muls(raw_scores, 0.0884)                      # ← Acc→Vec already visible
```

**Pass 15 (after InferTileMemorySpace)** — hardware memory explicit:
```python
k_tile_Right:  pl.Tile[[128,64], BF16, Mem.Right]   # L0B
q_left_Left:   pl.Tile[[16,128], BF16, Mem.Left]    # L0A
raw_scores:    pl.Tile[[16,64],  FP32, Mem.Acc]     # L0C
scaled:        pl.Tile[[16,64],  FP32, Mem.Vec]     # UB (after TPOP)
```

**Pass 19 (after ExpandMixedKernel)** — split into 3 functions:
```python
@pl.function(type=pl.FunctionType.AIC, attrs={"split": pl.SplitMode.UP_DOWN})
def qwen3_decode_split_incore_5_aic(self, ...):
    c2v = pl.system.import_peer_buffer(name='...c2v_slot_buffer', peer_func='..._aiv')
    pl.system.aic_initialize_pipe(c2v, 0, dir_mask=1, slot_size=4096)
    for sb in pl.parallel(64, ...):
        if ...:
            # TLOAD, TMOV, TMATMUL
            pl.tile.tpush_to_aiv(raw_scores, split=0)   # ← L0C → C2V FIFO

@pl.function(type=pl.FunctionType.AIV, attrs={"split": pl.SplitMode.UP_DOWN})
def qwen3_decode_split_incore_5_aiv(self, ...) -> ...:
    c2v = pl.system.reserve_buffer(name='...c2v_slot_buffer', size=32768, base=-1)
    pl.system.aiv_initialize_pipe(c2v, 0, dir_mask=1, slot_size=4096)
    for sb in pl.parallel(64, ...):
        if ...:
            scaled = pl.tile.tpop_from_aic(split=0)     # ← Vec tile from FIFO
            pl.tile.muls(scaled, 0.0884)
            pl.system.tfree_to_aic(scaled)               # ← return FIFO credit
            pl.tile.store(scaled, [sb*16, 0], gm_buf)

@pl.function(type=pl.FunctionType.Group, attrs={"split": pl.SplitMode.UP_DOWN})
def qwen3_decode_split_incore_5(self, ...) -> ...:
    self.qwen3_decode_split_incore_5_aic(...)
    return self.qwen3_decode_split_incore_5_aiv(...)
```

---

## How to Reproduce

```bash
ssh happybot@192.168.0.106
source ~/venv/bin/activate
export PTOAS_ROOT=/home/happybot/PTOAS-official/build/tools/ptoas

# Compile (produces 15 InCore CCE C++ kernels + 30 pass dumps):
env PTOAS_ROOT=$PTOAS_ROOT python3 \
    ~/npu_skills/seg_topics/pypto_stack_overview_qwen_study/test_qwen3_split_updown.py

# Outputs:
#   qwen3_a5_split_updown/kernels/aic/   — 8 AIC CCE kernels
#   qwen3_a5_split_updown/kernels/aiv/   — 10 AIV CCE kernels
#   qwen3_a5_split_updown/ptoas/         — 15 .pto MLIR + .cpp
#   qwen3_a5_split_updown/passes_dump/   — 30 pass dumps
#   qwen3_a5_split_updown/orchestration/ — host orchestration C++

# Rebuild pypto_core if needed (stale .so):
cd ~/pypto/build && /usr/bin/cmake . && ninja -j8 pypto_core
cp build/python/bindings/pypto_core*.so ~/venv/lib/python3.12/site-packages/pypto/
```

---

## Folder Contents

| File / Folder | Description |
|---------------|-------------|
| `README.md` | This file |
| `test_qwen3_split_updown.py` | **Primary compile script** — Qwen3 decode with split=UP_DOWN |
| `qwen3_a5_split_updown/` | Compile outputs for `test_qwen3_split_updown.py` |
| `qwen3_a5_split_updown/kernels/aic/` | 8 AIC CCE kernels (pure AIC + Group-AIC halves) |
| `qwen3_a5_split_updown/kernels/aiv/` | 10 AIV CCE kernels (pure AIV + Group-AIV halves) |
| `qwen3_a5_split_updown/ptoas/` | 15 PTO MLIR `.pto` + CCE `.cpp` (ptoas output) |
| `qwen3_a5_split_updown/passes_dump/` | 30 pass dumps (00_frontend → 29_after_Simplify) |
| `qwen3_a5_split_updown/orchestration/` | Host-side task submission C++ |
| `add_kernel.pto` / `add_kernel.cpp` | Simple vector add: reference for ptoas pipeline |
| `add_kernel_insert_sync_a5.cpp` | Add kernel with `--enable-insert-sync` pass |


---

## Hardware Validation: A5 Sim ST Testcase (`qk_attn_incore5`)

The CCE kernel from `incore_5` (AIC TPUSH + AIV TPOP) has been validated on the A5 simulator
as a standalone ST testcase. Full profiling data, pipeline SVGs, and a step-by-step SKILLS.md
are in the pto-isa repo.

**Repo:** `https://gitcode.com/ChanKaLok/pto-isa` branch `ptoas-small-tile-st`
**Path:** `tests/npu/a5/src/st/testcase/qk_attn_incore5/`

### What was validated

```
Q [16, 128] BF16  x  K^T [128, 64] BF16  ->  scores [16, 64] FP32  x  0.0884
K stored in DN (column-major) layout -- transposed on-chip by TLOAD
64 K-tile iterations (ctx_blocks=1)
```

Test result: `[  PASSED  ] QKAttnIncore5Test.case_bf16_ctx1` OK

### A5 Sim Timing (msprof, Ascend950PR_9599)

| Core | Duration (us) |
|------|--------------|
| cubecore0 (AIC) | 42.86 |
| veccore0 (AIV-0) | 43.16 |
| veccore1 (AIV-1) | 43.17 |

~43 us total for 64 K-tile iterations = ~0.67 us/iteration

### Cycle breakdown -- cubecore0 (AIC)

| Pipe | Cycles | % | What it represents |
|------|--------|---|--------------------|
| FLOWCTRL | 1,222,773 | **24.4%** | Sync flags + loop control between pipes |
| CUBE | 1,206,254 | **24.0%** | TMATMUL (MMAD) |
| MTE1 | 1,191,333 | **23.7%** | TMOV L1->L0A/B |
| MTE2 | 781,222 | 15.6% | TLOAD K(DN)+Q GM->L1 |
| FIXP | 611,760 | 12.2% | FIX_L0C_TO_DST (TPUSH drain) |
| SCALAR | 4,889 | 0.1% | Address computation |

Key finding: MTE1 (23.7%) is nearly equal to CUBE (24.0%) -- the L1->L0 tile-move costs
as much as the matmul itself for this [16,128]x[128,64] shape. FLOWCTRL overhead (24.4%)
is the single largest cost; reducing sync frequency would yield the biggest gains.

### Cycle breakdown -- veccore0/1 (AIV, symmetric)

| Pipe | Cycles | % | What it represents |
|------|--------|---|--------------------|
| VECTOR | 295,525 | **42.6%** | TMULS attn_scale multiply |
| MTE3 | 221,121 | **31.9%** | TSTORE -> GM output |
| FLOWCTRL | 147,329 | 21.3% | Sync + loop control |
| PUSHQ | 4,372 | **0.6%** | TPOP + TFREE (C2V receive + credit return) |

Key finding: PUSHQ (TPOP/TFREE) is only **0.6%** of AIV cost -- C2V FIFO overhead is
negligible. The TPUSH/TPOP pattern adds essentially zero cost on the AIV side.

### AIC/AIV Parallelism Timeline

The C2V FIFO (TPUSH/TPOP, depth=8) allows AIC and AIV to run fully concurrently in steady state:

```
Time ->       0       0.67us     1.34us     2.01us  ...  42.86us
              |         |          |          |            |
AIC:  [k=0 MTE2][MTE1][MMAD][PUSH] [k=1 MTE2][MTE1][MMAD][PUSH] ...
                               | C2V FIFO (4096B/slot, depth=8)
AIV0:        (warm-up)  [k=0 POP][VMULS][TSTORE] [k=1 POP][VMULS][TSTORE] ...
AIV1:        (warm-up)  [k=0 POP][VMULS][TSTORE] [k=1 POP][VMULS][TSTORE] ...
                          subblk=0: rows 0-7        subblk=1: rows 8-15
```

- Warm-up latency: ~1.4 us before first TPOP fires
- From k=2: AIC and AIV fully overlap -- FIFO hides C2V latency
- FIFO depth=8 absorbs timing jitter; PUSHQ overhead only 0.6% of AIV cycles

### Pipeline diagram -- Startup window (0-10 us)

First ~15 K-tile iterations showing warm-up and entry to steady-state:

<img src="profiling/pipeline_startup.svg" alt="Pipeline startup 0-10us" width="980"/>

**Colour key:** Orange=MTE2(TLOAD) · Green=MTE1(TMOV) · Red=MMAD · Dark-orange=FIXP/TPUSH · Yellow=TPOP · Light-blue=VEC/TMULS · Teal=TSTORE

### Pipeline diagram -- Full run (0-44 us)

All 64 K-tile iterations -- steady-state AIC+AIV overlap visible throughout:

<img src="profiling/pipeline_full.svg" alt="Pipeline full run 0-44us" width="980"/>

### Key pipeline observations

1. AIC stages in order: MTE2(TLOAD) -> MTE1(TMOV) -> MMAD -> FIXP(TPUSH drain)
2. AIV starts ~1.4 us after AIC -- first TPOP fires after first TPUSH completes
3. AIC + AIV overlap from k=2 onwards -- TPUSH/TPOP FIFO hides C2V transfer latency
4. MTE1 (23.7%) nearly equals MMAD (24.0%) -- L1->L0 tile-move costs as much as matmul
5. Steady-state cadence: ~0.66 us/iteration across all 64 K-tile iterations

### Files in the ST testcase

```
tests/npu/a5/src/st/testcase/qk_attn_incore5/
  README.md                         -- Full performance analysis
  SKILLS.md                         -- End-to-end PyPTO workflow (build/profile/SVG)
  qk_attn_incore5_kernel.cpp        -- AIC TPUSH + AIV TPOP mixed kernel
  main.cpp                          -- GTest harness
  gen_data.py                       -- Input/golden data generator
  profiling/
    trace.json                      -- msprof combined trace (10,828 events)
    pipeline_startup.svg            -- Pipeline: 0-10 us startup window
    pipeline_full.svg               -- Pipeline: full 44 us run
    cubecore0_instr_exe.csv         -- AIC per-instruction cycles
    veccore0_instr_exe.csv          -- AIV-0 per-instruction cycles
    veccore1_instr_exe.csv          -- AIV-1 per-instruction cycles
```

---

## Key Latest Changes (since 2026-04-22 baseline)

### 1. Fused incore_5+6 — Q@K^T + scale + softmax in ONE split=UP_DOWN Group

**Commit:** `a962ca4` (2026-04-23)

The biggest architectural change: **incore_5 (QK matmul + attn_scale) and incore_6 (softmax)
are now fused into a single split=UP_DOWN Group** at `qwen3_a5_fused_qk_softmax/`.

**Before (separate):**
```
incore_5 → all_raw_scores → GM → incore_6 → all_exp_padded
```

**After (fused):**
```
incore_5 (Group): AIC TMATMUL → TPUSH → AIV TMULS+TROWMAX+TEXP+TROWSUM+TSTORE
```

**Impact:**
- Eliminates GM round-trip for `all_raw_scores [1024, 64]` between QK and softmax stages
- Fused AIV chain: `TPOP → TMULS (×attn_scale) → TFREE → TROWMAX → TROWEXPANDSUB → TEXP → TROWSUM → TSTORE`
- 14 incore functions total (one fewer than split=UP_DOWN baseline — old incore_6 eliminated)
- Test script: `test_qwen3_fused_qk_softmax.py`

### 2. Full Qwen3 Decode Compile — 3 TPUSH/TPOP Functions

**Commit:** `da87466` (2026-04-22)

Full model compilation (`qwen3_a5_split_updown/`) produces **15 incore functions** with
**3 split=UP_DOWN Group wrappers** (incore_5, incore_9, incore_14) enabling TPUSH/TPOP
AIC→AIV fusion at attention QK, attention output, and MLP stages.

### 3. Profiling + Pipeline SVGs

**Commit:** `cc77b8a` (2026-04-23)

`qk_attn_incore5` now includes profiling data under `profiling/`:
- `trace.json` — msprof combined trace (10,828 events)
- `pipeline_startup.svg` — 0–10 µs startup window
- `pipeline_full.svg` — full 44 µs run
- Per-core cycle CSVs: AIC (42.86 µs), AIV-0/AIV-1 (43.16 µs)

Key finding: **PUSHQ (TPOP/TFREE) overhead is only 0.6%** of AIV cycles — C2V FIFO cost is negligible.

### 4. Regression Workflow Document

**Commit:** `5a9392b` → `7678753` (2026-05-07)

`regression_skill.md` added: end-to-end workflow for pulling code, running PyPTO→PTOAS→.pto IR
dumps, A5 sim regression tests, msprof profiling, and pipeline SVG generation on `pto-b10`.

### 5. Codegen Status

| Mode | Incore funcs | .pto files | CCE .cpp files | Status |
|------|-------------|-----------|----------------|--------|
| split=UP_DOWN (full model) | 15 | 15 | 15 | ✅ All OK |
| fused QK+softmax | 14 | 14 | 14 | ✅ All OK |
| qwen3_decode_layer (newer) | 12 | 12 | 12 | ✅ All OK |


---
## Leaf Function Details — Input/Output Shapes & Block Launch Counts

**Runtime config:** `block_dim = 24` (24 AICPU threads total), `aicpu_thread_num = 4` (3 schedulers + 1 orchestrator).

18 kernel functions are registered in `kernel_config.py` (func_id 0–17). The orchestration
code determines how many times each kernel is **launched** (i.e. submitted via `pto2_rt_submit_*`).
Launch counts below assume `batch=16`, `ctx_blocks=1` (context length ≤ 64).

| Func ID | InCore | Core | Launches | Loop Structure | Input Tensors | Output Tensors |
|---------|--------|------|----------|----------------|---------------|----------------|
| 0 | `incore_0` | AIV | **1** | `b0: 0..16 step 16` (1 iter) | `hidden_states [16,8192] BF16`, `input_rms_weight [1,8192] FP32`, `b0` scalar | `normed_tile [16,8192] BF16` |
| 1 | `incore_1` | AIC | **32** | `b0:1 × ob: 0..32 step 1` | `normed_tile [16,8192] BF16`, `wq [8192,8192] BF16`, `ob`, `b0` | `q_proj [16,8192] FP32` (inout, accumulates) |
| 2 | `incore_2` | AIC | **4** | `b0:1 × ob: 0..4 step 1` | `normed_tile [16,8192] BF16`, `wk [8192,1024] BF16`, `wv [8192,1024] BF16`, `ob`, `b0` | `k_proj [16,1024] FP32`, `v_proj [16,1024] FP32` |
| 3 | `incore_3` | AIV | **1** | no loop | — | `all_q_padded [16384,128] BF16` (zeros init) |
| 4 | `incore_4` | AIV | **16** | `b: 0..16 step 1 × ki: 0..1` (1 iter) | `all_q_padded`, `k_proj`, `v_proj`, `k_cache [524288,128] BF16`, `v_cache [524288,128] BF16`, `rope_cos [1,128] FP32`, `rope_sin [1,128] FP32`, `b`, `pos` | `all_q_padded`, `k_cache`, `v_cache` (updated in-place) |
| 5 | `incore_5_aic` | AIC (Group) | **1,024** | `b:16 × gi:64 × sb: 0..((ctx_blocks+63)/64)` | `k_cache`, `q_padded [16,128] BF16`, `sb`, `ctx_blocks`, `b`, `kvh` | C2V FIFO push → `all_raw_scores [1024,64] FP32` (via AIV) |
| 6 | `incore_5_aiv` | AIV (Group) | **1,024** | same as incore_5 | C2V FIFO pop (from incore_5_aic) | `all_raw_scores [1024,64] FP32` |
| 7 | `incore_6` | AIV | **1,024** | `b:16 × gi:64 × sb: same as above` | `all_raw_scores [1024,64] FP32`, `sb`, `ctx_blocks`, `ctx_len` | `all_exp_padded [1024,64] BF16`, `all_cur_mi [512,1] FP32`, `all_cur_li [512,1] FP32` |
| 8 | `incore_7` | AIC | **1,024** | `b:16 × gi:64 × sb: same as above` | `all_exp_padded [1024,64] BF16`, `v_cache [524288,128] BF16`, `sb`, `ctx_blocks`, `b`, `kvh` | `all_oi_tmp [1024,128] FP32` |
| 9 | `incore_8` | AIV | **1,024** | `b:16 × gi:64` (no sb loop) | `all_oi_tmp [1024,128] FP32`, `all_cur_mi [512,1] FP32`, `all_cur_li [512,1] FP32`, `ctx_blocks`, `q_base` | `attn_out [16,8192] BF16` (per-row slice) |
| 10 | `incore_9_aic` | AIC (Group) | **32** | `b0:1 × ob: 0..32 step 1` | `attn_out [16,8192] BF16`, `wo [8192,8192] BF16`, `hidden_states [16,8192] BF16`, `ob`, `b0` | C2V FIFO push → `resid1_tile [16,8192] FP32` (via AIV) |
| 11 | `incore_9_aiv` | AIV (Group) | **32** | same as incore_9 | C2V FIFO pop (from incore_9_aic), `hidden_states` | `resid1_tile [16,8192] FP32` |
| 12 | `incore_10` | AIV | **1** | `b0:1` (no inner loop) | `resid1_tile [16,8192] FP32`, `post_rms_weight [1,8192] FP32` | `post_norm_tile [16,8192] BF16` |
| 13 | `incore_11` | AIC | **100** | `b0:1 × ob: 0..100 step 1` | `post_norm_tile [16,8192] BF16`, `w_gate [8192,25600] BF16`, `o0` | `gate_acc [16,256] FP32` (per-ob tile) |
| 14 | `incore_12` | AIC | **100** | `b0:1 × ob: 0..100 step 1` | `post_norm_tile [16,8192] BF16`, `w_up [8192,25600] BF16`, `o0` | `up_acc [16,256] FP32` (per-ob tile) |
| 15 | `incore_13` | AIV | **100** | same outer loop as 11+12 | `gate_acc [16,256] FP32`, `up_acc [16,256] FP32` | `mlp_tile [16,25600] BF16` (assembled from 100 tiles) |
| 16 | `incore_14_aic` | AIC (Group) | **16** | `b0:1 × dob: 0..16 step 1` | `mlp_tile [16,25600] BF16`, `w_down [25600,8192] BF16`, `resid1_tile [16,8192] FP32`, `dob`, `b0` | C2V FIFO push → `out [16,8192] BF16` (via AIV) |
| 17 | `incore_14_aiv` | AIV (Group) | **16** | same as incore_14 | C2V FIFO pop (from incore_14_aic) | `out [16,8192] BF16` |

### Block Dim Summary

The runtime uses **`block_dim = 24`** — this is the number of AICPU threads allocated.
The orchestrator runs on thread 3; 3 scheduler threads dispatch tasks to AIC/AIV cores.

**Total kernel launches per decode forward pass** (batch=16, ctx_blocks=1):

| Stage | Launches | Description |
|-------|----------|-------------|
| Scope 1: RMSNorm + Projections | 38 | incore_0(1) + incore_1(32) + incore_2(4) + incore_3(1) |
| Scope 2: RoPE + Attention | 3,089 | incore_4(16) + incore_5(1024×2) + incore_6(1024) + incore_7(1024) + incore_8(1024) |
| Scope 3: Output Proj + MLP | 349 | incore_9(32×2) + incore_10(1) + incore_11(100) + incore_12(100) + incore_13(100) + incore_14(16×2) |
| **Total** | **3,476** | kernel submissions per forward pass |

> Note: Group kernels (incore_5, incore_9, incore_14) each launch as a single `pto2_rt_submit_task(MixedKernels)` call that triggers both AIC and AIV lanes. The "×2" counts above reflect the two lane submissions per group call.

### Computation Stage Graph (Full Layer)

The full decode layer follows a 3-scope, 15-stage pipeline:

```
hidden_states [16, 8192] BF16
        │
        ▼ ━━━━━━━━━━ SCOPE 1: Normalization + Linear Projections ━━━━━━━━━━
        │
  ┌─────┼─────────────────────────────────────────────────────────────┐
  │     ├─ Stage 0: RMSNorm (incore_0, AIV)                          │
  │     │   hidden_states → normed_tile [16, 8192] BF16              │
  │     │   launches: 1                                               │
  │     ├─ Stage 1: Q Projection (incore_1, AIC)                     │
  │     │   normed_tile @ Wq [8192,8192] → q_proj [16, 8192] FP32   │
  │     │   launches: 32 (ob chunks of 256 cols)                     │
  │     └─ Stage 2: K/V Projection (incore_2, AIC)                   │
  │         normed_tile @ Wk/Wv → k_proj [16,1024], v_proj [16,1024]│
  │         launches: 4 (ob chunks of 256 cols)                      │
  └─────┼─────────────────────────────────────────────────────────────┘
        │
        ▼ ━━━━━━━━━━ SCOPE 2: Positional Encoding + Attention ━━━━━━━━━━
        │
  ┌─────┼─────────────────────────────────────────────────────────────┐
  │     ├─ Stage 3: Zero Init (incore_3, AIV)                        │
  │     │   all_q_padded [16384, 128] ← zeros                        │
  │     │   launches: 1                                               │
  │     ├─ Stage 4: RoPE + KV Cache Write (incore_4, AIV)            │
  │     │   q_proj/k_proj/v_proj → RoPE rotated                      │
  │     │   writes: k_cache, v_cache, all_q_padded                   │
  │     │   launches: 16 (per batch item)                            │
  │     ├─ Stage 5: QK Matmul + Scale (incore_5, AIC+AIV Group)      │
  │     │   q_padded [16,128] @ k_cache^T [128,64] → scores [16,64] │
  │     │   TPUSH(AIC) → TMULS(AIV) → TSTORE→GM                     │
  │     │   launches: 1,024 (batch×heads×ctx_blocks)                 │
  │     ├─ Stage 6: Softmax (incore_6, AIV)                          │
  │     │   fillpad + row_max + exp + row_sum                        │
  │     │   launches: 1,024                                          │
  │     ├─ Stage 7: SV Matmul (incore_7, AIC)                        │
  │     │   softmax_scores [16,64] @ v_cache [64,128] → oi [16,128] │
  │     │   launches: 1,024                                          │
  │     └─ Stage 8: Online Softmax Accumulate (incore_8, AIV)        │
  │         weighted sum + normalize → attn_out [16, 8192] BF16      │
  │         launches: 1,024                                          │
  └─────┼─────────────────────────────────────────────────────────────┘
        │
        ▼ ━━━━━━━━━━ SCOPE 3: Output Projection + MLP ━━━━━━━━━━
        │
  ┌─────┼─────────────────────────────────────────────────────────────┐
  │     ├─ Stage 9: Output Proj + Residual (incore_9, AIC+AIV Group) │
  │     │   attn_out @ Wo [8192,8192] + hidden_states → resid1       │
  │     │   TPUSH(AIC) → TADD(AIV) → TSTORE→GM                      │
  │     │   launches: 32 (ob chunks of 256 cols)                     │
  │     ├─ Stage 10: Post-Attention RMSNorm (incore_10, AIV)         │
  │     │   resid1 → post_norm_tile [16, 8192] BF16                  │
  │     │   launches: 1                                               │
  │     ├─ Stage 11: Gate Proj (incore_11, AIC)                      │
  │     │   post_norm @ W_gate → gate_acc [16, 256] FP32 per tile   │
  │     │   launches: 100 (ob chunks of 256 cols)                    │
  │     ├─ Stage 12: Up Proj (incore_12, AIC)                        │
  │     │   post_norm @ W_up → up_acc [16, 256] FP32 per tile       │
  │     │   launches: 100 (ob chunks of 256 cols)                    │
  │     ├─ Stage 13: SiLU Activation (incore_13, AIV)                │
  │     │   gate * sigmoid(gate) * up → mlp_tile [16, 25600] BF16   │
  │     │   launches: 100                                            │
  │     └─ Stage 14: Down Proj + Residual (incore_14, AIC+AIV Group) │
  │         mlp @ W_down [25600,8192] + resid1 → out [16,8192] BF16 │
  │         TPUSH(AIC) → TADD(AIV) → TSTORE→GM                      │
  │         launches: 16 (dob chunks of 512 cols)                    │
  └─────┼─────────────────────────────────────────────────────────────┘
        │
        ▼
   out [16, 8192] BF16
```

### Memory Usage per Leaf Function (Post-Allocation)

| Function | Core | Vec Used | Mat Used | Left | Right | Acc |
|----------|------|----------|----------|------|-------|-----|
| incore_0 | AIV | 82.2 KB / 248 KB (33%) | — | — | — | — |
| incore_1 | AIC | — | 80 KB / 512 KB (16%) | 16 KB (25%) | 64 KB (**100%**) | 4 KB (2%) |
| incore_2 | AIC | — | 80 KB / 512 KB (16%) | 16 KB (25%) | 64 KB (**100%**) | 8 KB (3%) |
| incore_3 | AIV | 6 KB / 248 KB (2%) | — | — | — | — |
| incore_4 | AIV | 3 KB / 248 KB (1%) | — | — | — | — |
| incore_5_aic | AIC | — | 20 KB / 512 KB (4%) | 4 KB (6%) | 16 KB (25%) | 4 KB (2%) |
| incore_5_aiv | AIV | 36 KB / 248 KB (15%) | — | — | — | — |
| incore_6 | AIV | — | — | — | — | — |
| incore_7 | AIC | — | — | — | — | — |
| incore_8 | AIV | — | — | — | — | — |
| incore_9_aic | AIC | — | — | — | — | — |
| incore_9_aiv | AIV | — | — | — | — | — |
| incore_10 | AIV | 20.7 KB / 248 KB (8%) | — | — | — | — |
| incore_11 | AIC | — | 68 KB / 512 KB (13%) | 4 KB (6%) | 64 KB (**100%**) | 16 KB (6%) |
| incore_12 | AIC | — | 68 KB / 512 KB (13%) | 4 KB (6%) | 64 KB (**100%**) | 16 KB (6%) |
| incore_13 | AIV | 72 KB / 248 KB (29%) | — | — | — | — |
| incore_14_aic | AIC | — | 72 KB / 512 KB (14%) | 8 KB (13%) | 64 KB (**100%**) | 8 KB (3%) |
| incore_14_aiv | AIV | 74 KB / 248 KB (30%) | — | — | — | — |

> **Right memory is always saturated at 64 KB** across all AIC matmul kernels — this is the
> weight tile buffer limit. AIC kernels load one K-tile (64 KB of BF16 weights) into Right
> memory per matmul iteration.


---

*Generated: 2026-05-08 | Server: happybot@192.168.0.106 | Latest commit: 7678753*