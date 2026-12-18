# PyPTO Compiler Passes — Deep Dive: `incore_5` (Decode Attention)

This document walks every key compiler pass using **`qwen3_decode_layer_incore_5`** as the
running example — the decode-time attention kernel (online-softmax Q@K^T + score@V loop).

---

## Function Overview

`incore_5` is the most complex InCore function in the Qwen3 decode layer:
- **Type (final):** `Group` (runs AIC + AIV concurrently)
- **Compute:** For each KV-cache block: Q_rot @ K^T (MMAD) → online softmax (vector) → exp_scores @ V (MMAD)
- **Loop structure:** outer `pl.parallel(8)` (attention heads) × inner `pl.range(ctx_blocks)` (KV cache blocks)
- **Tensors:** Q_proj `[16,5120]`, K_cache `[524288,128]`, V_cache `[524288,128]`, attn_row `[1,5120]`
- **Split after pass 17:** `incore_5_aiv` (vector: RoPE, softmax, accumulate) + `incore_5_aic` (cube: MMAD Q@K^T + score@V)

---

## Pass 09: `OutlineIncoreScopes` — Extract InCore Leaf Functions

**What it does:** Finds all `with pl.auto_incore():` scopes in the top-level orchestration
function and extracts each as a separate `@pl.function(type=pl.FunctionType.InCore)`.
The top-level `qwen3_decode_layer` becomes type `Orchestration` with only control-flow left.

```python
# ── BEFORE (inside qwen3_decode_layer, pass 08 output) ──────────────────────
with pl.auto_incore():                                  # ← auto_incore scope
    for h__ci_idx_v0 in pl.parallel(8):                # 8 attention heads
        q_col = h__ci_idx_v0 * 128
        q_row = pl.tensor.cast(
            pl.tensor.slice(q_proj, [1,128], [b, q_col]),   # BF16 → FP32
            target_type=pl.FP32)
        q_lo = pl.tensor.slice(q_row, [1,64], [0,0])
        q_hi = pl.tensor.slice(q_row, [1,64], [0,64])
        # --- RoPE rotation ---
        # q_rot[lo] = q_lo*cos_lo - q_hi*sin_lo
        # q_rot[hi] = q_hi*cos_hi + q_lo*sin_hi
        q_rot_bf16 = pl.tensor.cast(q_rot, BF16)

        oi, li, mi = zeros[1,128], zeros[1,1], zeros[1,1]  # online-softmax accumulators
        for sb in pl.range(ctx_blocks):                # ← KV cache block loop
            s0 = sb * 120                              # KV block start row
            valid_len = min(120, ctx_len - s0)         # ← dynamic valid length
            k_tile = pl.tensor.slice(k_cache, [120,128], [cache_row0, 0], [valid_len, 128])
            v_tile = pl.tensor.slice(v_cache, [120,128], [cache_row0, 0], [valid_len, 128])

            # Q@K^T  [1,128] × [128,120] → [1,120]   ← MATMUL (cube)
            scores = pl.tensor.matmul(q_rot_bf16, k_tile, b_trans=True) * 0.0884

            # online softmax
            cur_mi = row_max(fillpad(scores, -inf))
            exp_scores = exp(scores - cur_mi)
            cur_li = row_sum(exp_scores)

            # rescale running accumulators
            alpha = exp(mi - cur_mi);  beta = alpha * li
            oi = oi * alpha + exp_scores @ v_tile      # ← MATMUL (cube): [1,120] × [120,128]
            li = beta + cur_li;  mi = cur_mi
        # write attn_row for this head
        attn_row = oi / li

# ── AFTER (qwen3_decode_layer_incore_5 is now a standalone @pl.function) ────
@pl.function(type=pl.FunctionType.InCore)
def qwen3_decode_layer_incore_5(self,
    attn_row__co_l0_iter_v2: pl.Tensor[[1,5120], pl.FP32],   # ← carries head accumulator
    b__idx_v0: pl.Scalar[pl.INDEX],                           # batch index
    ctx_blocks__ssa_v0: pl.Scalar[pl.INDEX],                  # number of KV blocks
    ctx_len__ssa_v0: pl.Scalar[pl.INT32],                     # actual context length
    k_cache__co_l0_rv_v3: pl.Tensor[[524288,128], pl.BF16],   # KV cache (all past tokens)
    q_proj__rv_v2: pl.Tensor[[16,5120], pl.BF16],             # Q projection output
    ...) -> pl.Tensor[[1,5120], pl.FP32]:                     # → updated attn_row

    for h__ci_idx_v0, (attn_row__co_l1_iter_v2,) in pl.parallel(8, init_values=(...)):
        # ... RoPE + online-softmax + accumulate (same body, now in isolated fn)
        for sb__idx_v0, (li__iter_v2, mi__iter_v2, oi__iter_v2) in pl.range(ctx_blocks__ssa_v0, ...):
            k_tile = pl.tensor.slice(k_cache, [120,128], [cache_row0, 0], [valid_len, 128])
            scores = pl.tensor.matmul(q_rot_bf16, k_tile, b_trans=True)   # still pl.tensor.matmul
            ...
```

**Key IR changes:**
- `pl.auto_incore()` scope removed; extracted as `@pl.function(type=FunctionType.InCore)`
- Return value + `init_values` pattern used for loop-carried accumulators (oi, li, mi)
- Top-level orchestration now calls `self.qwen3_decode_layer_incore_5(attn_row, b_idx, ...)`

---

## Pass 11: `ConvertTensorToTileOps` — Tensor → Tile Level

**What it does:** Lowers `pl.tensor.*` operations to `pl.tile.*` with explicit tile shapes
and offsets. Tensor slices become `pl.tile.load` with window parameters.
No memory spaces yet — all tiles are "untyped" at this stage.

```python
# ── BEFORE (pass 09 IR — tensor level) ──────────────────────────────────────
k_tile__ssa_v0: pl.Tensor[[120,128], pl.BF16, pl.TensorView(valid_shape=[valid_len,128])]
    = pl.tensor.slice(k_cache__co_l0_rv_v3,   # ← tensor.slice
                      [120,128],               # tile shape
                      [cache_row0__ssa_v0, 0], # offset in full tensor
                      [valid_len__ssa_v0, 128]) # valid window

scores: pl.Tensor[[1,120], pl.FP32] = pl.tensor.muls(
    pl.tensor.matmul(q_rot_bf16, k_tile, b_trans=True), # ← tensor.matmul
    0.0883883)

# ── AFTER (pass 11 IR — tile level, no Mem yet) ─────────────────────────────
k_tile__tile: pl.Tile[[120,128], pl.BF16,              # ← pl.Tile, not pl.Tensor
    pl.TileView(valid_shape=[valid_len__ssa_v0, 128])]
    = pl.tile.load(k_cache__co_l0_rv_v3,              # ← tile.load (explicit GM→UB/L1)
                   [cache_row0__ssa_v0, 0],            # offset
                   [120, 128],                          # tile window
                   [valid_len__ssa_v0, 128])            # valid shape

q_rot_bf16__tile_Left: pl.Tile[[1,128], pl.BF16]       # left operand for MMAD
    = pl.tile.move(q_rot_bf16__tile, ...)

k_tile__tile_Right: pl.Tile[[128,120], pl.BF16,        # transposed for K^T
    pl.TileView(valid_shape=[128, valid_len__ssa_v0])]
    = pl.tile.move(k_tile__tile, ...)

t__tile: pl.Tile[[1,120], pl.FP32]                     # ← MMAD result (still no Mem)
    = pl.tile.matmul(q_rot_bf16__tile_Left, k_tile__tile_Right)  # pl.tile.matmul

scores__tile: pl.Tile[[1,120], pl.FP32]
    = pl.tile.muls(t__tile, 0.0883883)                 # ← scale by 1/sqrt(128)
```

**Key IR changes:**
- `pl.tensor.slice` → `pl.tile.load(tensor, offset, tile_shape, valid_shape)`
- `pl.tensor.matmul` → `pl.tile.move(L0A) + pl.tile.move(L0B) + pl.tile.matmul`
- K is transposed: shape changes `[120,128] → [128,120]` for the right operand
- `TileView(valid_shape=...)` tracks dynamic valid length through pipeline

---

## Pass 13: `InferTileMemorySpace` — Assign Memory Locations

**What it does:** Propagates memory space annotations through the tile graph based on
hardware rules: vector ops → `Mem.Vec` (UB), MMAD left → `Mem.Left` (L0A),
MMAD right → `Mem.Right` (L0B), MMAD output → `Mem.Acc` (L0C),
weight/cache staging → `Mem.Mat` (L1).

```python
# ── BEFORE (pass 11 — no memory spaces) ─────────────────────────────────────
k_tile__tile: pl.Tile[[120,128], pl.BF16]               # ← no Mem annotation
    = pl.tile.load(k_cache, ...)
v_tile__tile: pl.Tile[[120,128], pl.BF16]               # ← no Mem annotation
    = pl.tile.load(v_cache, ...)
q_rot_bf16__tile_Left: pl.Tile[[1,128], pl.BF16]        # ← no Mem
    = pl.tile.move(q_rot_bf16__tile, ...)
t__tile: pl.Tile[[1,120], pl.FP32]                      # ← no Mem
    = pl.tile.matmul(...)

# ── AFTER (pass 13 — memory spaces explicit) ─────────────────────────────────
# ① K cache: loaded transposed GM→L1 (Mat) for K^T (right operand layout)
k_tile__tile: pl.Tile[[128,120], pl.BF16,               # shape is TRANSPOSED [128,120]
    pl.Mem.Mat,                                          # ← staged to L1
    pl.TileView(valid_shape=[128, valid_len__ssa_v0],
                blayout=pl.TileLayout.row_major,
                slayout=pl.TileLayout.col_major)]        # NZ sub-layout for L0B
    = pl.tile.load(k_cache__co_l0_rv_v3,
                   [cache_row0, 0], [120,128],
                   [valid_len,128],
                   target_memory=pl.Mem.Mat,             # ← L1
                   transpose=True)                       # ← K^T requested at load time

# ② V cache: loaded GM→L1 (Mat), normal orientation
v_tile__tile: pl.Tile[[120,128], pl.BF16,
    pl.Mem.Mat,                                          # ← L1
    pl.TileView(valid_shape=[valid_len__ssa_v0, 128])]
    = pl.tile.load(v_cache, ..., target_memory=pl.Mem.Mat, transpose=False)

# ③ Q_rot: will be sent to CUBE as left operand → Mem.Left (L0A)
q_rot_bf16__tile_Left: pl.Tile[[1,128], pl.BF16,
    pl.Mem.Left]                                         # ← L0A (MMAD left)
    = pl.tile.move(q_rot_bf16__tile, target_memory=pl.Mem.Left)

# ④ K^T: move L1→L0B for MMAD right operand
k_tile__tile_Right: pl.Tile[[128,120], pl.BF16,
    pl.Mem.Right,                                        # ← L0B (MMAD right)
    pl.TileView(valid_shape=[128, valid_len__ssa_v0])]
    = pl.tile.move(k_tile__tile, target_memory=pl.Mem.Right)

# ⑤ MMAD output: goes to L0C accumulator
t__tile: pl.Tile[[1,120], pl.FP32,
    pl.Mem.Acc]                                          # ← L0C (MMAD accumulator)
    = pl.tile.matmul(q_rot_bf16__tile_Left, k_tile__tile_Right)

# ⑥ Move L0C → UB for softmax
t__tile_Vec: pl.Tile[[1,120], pl.FP32,
    pl.Mem.Vec]                                          # ← UB (vector ops)
    = pl.tile.move(t__tile, target_memory=pl.Mem.Vec,
                   blayout=pl.TileLayout.row_major,
                   slayout=pl.TileLayout.none_box)       # ← ND layout for softmax

# ⑦ All softmax ops stay in UB (Mem.Vec)
scores__tile: pl.Tile[[1,120], pl.FP32, pl.Mem.Vec, ...]
    = pl.tile.muls(t__tile_Vec, 0.0883883)

# scores, exp_scores, cur_mi, cur_li, oi, li, mi: all Mem.Vec
```

**Key IR changes:**
- `Mem.Mat` assigned to K/V cache loads (L1 staging buffer, 512KB)
- `Mem.Left` / `Mem.Right` for MMAD operands (L0A/L0B, 64KB each)
- `Mem.Acc` for MMAD output (L0C, 256KB on A5)
- `Mem.Vec` for all softmax and accumulation ops (UB, 248KB on A5)
- **K shape is now `[128,120]`** (transposed at load time) matching R operand requirement

---

## Pass 17: `ExpandMixedKernel` — AIC + AIV Split with TPUSH/TPOP

**What it does:** Splits each `InCore` function that uses both AIC (cube) and AIV (vector)
operations into three functions:
- `incore_5_aic` — runs on CUBE core (MMAD only)
- `incore_5_aiv` — runs on VECTOR core (RoPE, softmax, accumulate)
- `incore_5` (Group) — scheduling wrapper, runs both concurrently

Data exchange between the two cores uses `TPUSH/TPOP` ops (= hardware FIFO between cores).

### `incore_5_aiv` (Vector Core)

```python
@pl.function(type=pl.FunctionType.AIV)
def qwen3_decode_layer_incore_5_aiv(self, ...):
    # ── Pre-loop: load RoPE tables once ─────────────────────────────────────
    cos_lo__tile: pl.Tile[[1,64], pl.FP32, pl.Mem.Vec]
        = pl.tile.load(cos_lo__ssa_v0, [0,0], [1,64], [1,64], target_memory=pl.Mem.Vec)
    # (same for cos_hi, sin_lo, sin_hi)

    for h__ci_idx_v0, (attn_row__co_l1_iter_v2,) in pl.parallel(8, ...):
        # ── Load Q for this head ─────────────────────────────────────────────
        t__tile: pl.Tile[[1,128], pl.BF16, pl.Mem.Vec]
            = pl.tile.load(q_proj__rv_v2, [b__idx_v0, q_col], [1,128], ...)

        # ── BF16→FP32 cast + RoPE rotation ──────────────────────────────────
        q_row__tile = pl.tile.cast(t__tile, FP32)                  # BF16→FP32
        q_lo__tile  = pl.tile.slice(q_row__tile, [1,64], [0,0])    # first 64 dims
        q_hi__tile  = pl.tile.slice(q_row__tile, [1,64], [0,64])   # last 64 dims
        # q_rot[lo] = q_lo*cos_lo - q_hi*sin_lo
        t__tile_1 = pl.tile.col_expand_mul(q_lo__tile, cos_lo__tile)  # VMUL broadcast
        t__tile_2 = pl.tile.col_expand_mul(q_hi__tile, sin_lo__tile)
        t__tile_3 = pl.tile.sub(t__tile_1, t__tile_2)
        q_rot__tile_1 = pl.tile.assemble(q_rot__tile, t__tile_3, [0,0])
        # q_rot[hi] = q_hi*cos_hi + q_lo*sin_hi
        q_rot_bf16__tile = pl.tile.cast(q_rot__tile_2, BF16)       # FP32→BF16 for CUBE

        # ── Init online-softmax accumulators ─────────────────────────────────
        oi__tile_1 = pl.tile.muls(oi__tile, 0.0)                   # [1,128] zeros
        li__tile_1 = pl.tile.muls(li__tile, 0.0)                   # [1,1] zeros
        mi__tile_1 = pl.tile.muls(mi__tile, 0.0)                   # [1,1] zeros

        for sb__idx_v0, (li__iter_v2, mi__iter_v2, oi__iter_v2) in pl.range(...):
            valid_len = pl.min(120, ctx_len - sb * 120)

            # ── ★ ND→NZ layout conversion: required before TPUSH to AIC ─────
            # CUBE L0A requires NZ fractal format (col_major blocks, row_major sub)
            q_rot_bf16__tile_nz: pl.Tile[[1,128], pl.BF16, pl.Mem.Vec,
                pl.TileView(blayout=pl.TileLayout.col_major,   # ← NZ: fractal block
                            slayout=pl.TileLayout.row_major)]  # ← NZ: sub-block
                = pl.tile.move(q_rot_bf16__tile,
                               target_memory=pl.Mem.Vec,
                               blayout=pl.TileLayout.col_major,  # ← ND→NZ here
                               slayout=pl.TileLayout.row_major)

            # ── TPUSH #0: send Q_rot (NZ) to AIC for Q@K^T matmul ───────────
            pl.tile.tpush_to_aic(q_rot_bf16__tile_nz, split=0)    # ──────► AIC

            # ── TPOP #0: receive Q@K^T result [1,120] FP32 from AIC ─────────
            t__tile_Vec: pl.Tile[[1,120], pl.FP32, pl.Mem.Vec]
                = pl.tile.tpop_from_aic(split=0)                   # ◄────── AIC
            pl.system.tfree_to_aic(t__tile_Vec)                    # release AIC's tile slot

            # ── Scale Q@K^T result by 1/sqrt(128) = 0.0884 ──────────────────
            scores__tile = pl.tile.muls(t__tile_Vec, 0.0883883)

            # ── TPOP #1: receive score@V result [1,128] FP32 from AIC ───────
            oi_tmp__tile_Vec: pl.Tile[[1,128], pl.FP32, pl.Mem.Vec, ...]
                = pl.tile.tpop_from_aic(split=0)                   # ◄────── AIC (score@V)
            t__tile_7 = pl.tile.row_expand_mul(oi_tmp__tile_Vec, beta__tile)  # rescale oi

            # ── Online softmax: fillpad + row_max + row_sum + exp ───────────
            scores_valid = pl.tile.slice(scores__tile, [1,120], [0,0], [1,valid_len])
            scores_padded = pl.tile.fillpad(scores_valid, pad_value=pl.PadValue.min)
            cur_mi = pl.tile.row_max(scores_padded)                # max for numerical stability
            t__tile_9 = pl.tile.row_expand_sub(scores_padded, cur_mi)  # scores - mi
            exp_scores = pl.tile.exp(t__tile_9)                    # exp(scores - mi)
            cur_li = pl.tile.row_sum(exp_scores)                   # sum of exp scores

            # ── Rescale running accumulator ──────────────────────────────────
            # mi_new = max(mi, cur_mi)
            # alpha = exp(mi - mi_new);  beta = alpha * li
            # oi = oi * alpha + ... (comes from AIC via TPOP #1)
            # li_new = beta + cur_li

            # ── TPUSH #1: send exp_scores (NZ) to AIC for score@V matmul ────
            t__tile_nz = pl.tile.move(t__tile_11, ..., blayout=col_major)  # ← NZ again
            pl.tile.tpush_to_aic(t__tile_nz, split=0)             # ──────► AIC

        # ── Store final attention output for this head ──────────────────────
        pl.tile.store(oi_final, [b__idx_v0 * 128, 0], attn_row__co_l0_iter_v2)
```

### `incore_5_aic` (Cube Core)

```python
@pl.function(type=pl.FunctionType.AIC)
def qwen3_decode_layer_incore_5_aic(self, ...):
    for h__ci_idx_v0 in pl.parallel(8):                           # head loop (no carry)
        kvh = (h__co_idx_v0 * 8 + h__ci_idx_v0) // 8            # KV head index (GQA)
        for sb__idx_v0 in pl.range(ctx_blocks__ssa_v0):           # KV block loop
            valid_len = min(120, ctx_len - sb * 120)
            cache_row0 = b * 8 * 4096 + kvh * 4096 + sb * 120

            # ── Load K tile from KV cache: GM → L1 (transposed for K^T) ─────
            k_tile__tile: pl.Tile[[128,120], pl.BF16, pl.Mem.Mat,
                pl.TileView(valid_shape=[128, valid_len],
                            blayout=row_major, slayout=col_major)]  # NZ in L1
                = pl.tile.load(k_cache, [cache_row0,0], [120,128],
                               [valid_len,128],
                               target_memory=pl.Mem.Mat,           # ← L1
                               transpose=True)                     # ← K^T at load time

            # ── Load V tile from KV cache: GM → L1 ─────────────────────────
            v_tile__tile: pl.Tile[[120,128], pl.BF16, pl.Mem.Mat,
                pl.TileView(valid_shape=[valid_len, 128])]
                = pl.tile.load(v_cache, [cache_row0,0], [120,128],
                               [valid_len,128], target_memory=pl.Mem.Mat)

            # ── TPOP #0: receive Q_rot (NZ) from AIV ────────────────────────
            q_rot_bf16__tile_Left_mat: pl.Tile[[1,128], pl.BF16, pl.Mem.Mat]
                = pl.tile.tpop_from_aiv(split=0)                   # ◄────── AIV

            # ── Move Q_rot: L1(Mat) → L0A(Left) ─────────────────────────────
            q_rot_bf16__tile_Left: pl.Tile[[1,128], pl.BF16, pl.Mem.Left]
                = pl.tile.move(q_rot_bf16__tile_Left_mat,
                               target_memory=pl.Mem.Left,
                               blayout=col_major, slayout=row_major)  # keep NZ
            pl.system.tfree_to_aiv(q_rot_bf16__tile_Left_mat)     # release staging slot

            # ── TPOP #1: receive exp_scores (NZ) from AIV ───────────────────
            t__tile_Left_mat: pl.Tile[[1,120], pl.BF16, pl.Mem.Mat, ...]
                = pl.tile.tpop_from_aiv(split=0)                   # ◄────── AIV (exp_scores)

            # ── Move exp_scores: L1(Mat) → L0A(Left) ────────────────────────
            t__tile_Left: pl.Tile[[1,120], pl.BF16, pl.Mem.Left, ...]
                = pl.tile.move(t__tile_Left_mat, target_memory=pl.Mem.Left, ...)
            pl.system.tfree_to_aiv(t__tile_Left_mat)

            # ── Move K^T: L1(Mat) → L0B(Right) ─────────────────────────────
            k_tile__tile_Right: pl.Tile[[128,120], pl.BF16, pl.Mem.Right, ...]
                = pl.tile.move(k_tile__tile, target_memory=pl.Mem.Right)

            # ── MMAD #1: Q_rot @ K^T → L0C  [1,128] × [128,120] → [1,120] ──
            t__tile: pl.Tile[[1,120], pl.FP32, pl.Mem.Acc]
                = pl.tile.matmul(q_rot_bf16__tile_Left, k_tile__tile_Right)

            # ── TPUSH #0: send Q@K^T result [1,120] FP32 → AIV ─────────────
            pl.tile.tpush_to_aiv(t__tile, split=0)                # ──────► AIV

            # ── Move V: L1(Mat) → L0B(Right) ────────────────────────────────
            v_tile__tile_Right: pl.Tile[[120,128], pl.BF16, pl.Mem.Right, ...]
                = pl.tile.move(v_tile__tile, target_memory=pl.Mem.Right)

            # ── MMAD #2: exp_scores @ V → L0C  [1,120] × [120,128] → [1,128] ─
            oi_tmp__tile: pl.Tile[[1,128], pl.FP32, pl.Mem.Acc]
                = pl.tile.matmul(t__tile_Left, v_tile__tile_Right)

            # ── TPUSH #1: send score@V result [1,128] FP32 → AIV ────────────
            pl.tile.tpush_to_aiv(oi_tmp__tile, split=0)           # ──────► AIV
```

---

## End-to-End Data Flow Diagram

```
Per KV-cache block iteration (incore_5, one attention head):
───────────────────────────────────────────────────────────────────────

 AIV (Vector Core)                        AIC (Cube Core)
 ─────────────────                        ────────────────
 Load q_proj[b, h*128:(h+1)*128]          Load k_cache[row0, :] → L1 (K^T)
 BF16→FP32 cast                           Load v_cache[row0, :] → L1
 RoPE rotate q_rot [1,128] FP32
 FP32→BF16 cast q_rot_bf16
 ND→NZ layout conversion
 ──── TPUSH(q_rot_nz, split=0) ──────────►  tpop_from_aiv → L1 (Mat)
                                             Mat→L0A (Left)
                                             K^T Mat→L0B (Right)
                                             MMAD: L0A×L0B → L0C  [1,128]×[128,120]
 ◄─── TPOP(split=0) t__tile_Vec ────────── tpush_to_aiv(t__tile)
 scale by 0.0884
 fillpad(-inf) for valid_len
 row_max → cur_mi
 row_expand_sub(scores, cur_mi) → scores-mi
 exp(scores-mi) → exp_scores
 row_sum → cur_li
 update mi, li, rescale alpha/beta
 FP32→BF16 cast exp_scores_bf16
 ND→NZ layout conversion
 ──── TPUSH(exp_scores_nz, split=0) ─────►  tpop_from_aiv → L1 (Mat)
                                             Mat→L0A (Left)
                                             V Mat→L0B (Right)
                                             MMAD: L0A×L0B → L0C  [1,120]×[120,128]
 ◄─── TPOP(split=0) oi_tmp_Vec ─────────── tpush_to_aiv(oi_tmp__tile)
 rescale oi += oi_tmp * alpha
 update li, mi
 [next KV block...]
 oi_final = oi / li
 store → attn_row[b*128:...]
```

**TPUSH/TPOP count per KV-cache block:** 2 pushes AIV→AIC, 2 pops AIV←AIC.
For 34 KV blocks (4096 ctx / 120 per block): **68 TPUSH + 68 TPOP** per attention head.

---

## CCE C++ Status

**Successfully compiled (via ptoas `--enable-insert-sync`):**

| File | Type | Status |
|------|------|--------|
| `cce_kernels/kernels/aiv/qwen3_decode_layer_incore_0.cpp` | AIV | ✅ |
| `cce_kernels/kernels/aiv/qwen3_decode_layer_incore_3.cpp` | AIV | ✅ |
| `cce_kernels/kernels/aiv/qwen3_decode_layer_incore_4.cpp` | AIV | ✅ |
| `cce_kernels/kernels/aiv/qwen3_decode_layer_incore_7.cpp` | AIV | ✅ |
| `cce_kernels/kernels/aiv/qwen3_decode_layer_incore_8.cpp` | AIV | ✅ |
| `cce_kernels/kernels/aiv/qwen3_decode_layer_incore_11.cpp` | AIV | ✅ |
| `cce_kernels/kernels/aiv/qwen3_decode_layer_incore_9_aiv.cpp` | AIV | ✅ |
| `cce_kernels/kernels/aiv/qwen3_decode_layer_incore_10_aiv.cpp` | AIV | ✅ |
| `cce_kernels/kernels/aic/qwen3_decode_layer_incore_9_aic.cpp` | AIC | ✅ |
| `cce_kernels/kernels/aic/qwen3_decode_layer_incore_10_aic.cpp` | AIC | ✅ |
| `cce_kernels/orchestration/qwen3_decode_layer.cpp` | Orch | ✅ |

**Not yet compiled (ptoas bug — `initialize_pipe` op missing for TPUSH/TPOP):**

| Function | Error |
|----------|-------|
| `incore_1` (Q proj) | `'pto.tpop_from_aiv' requires frontend initialize_pipe op` |
| `incore_2` (K/V proj) | Same |
| `incore_5` (Decode attn) | `MemRef not found in mapping` (codegen C++ crash for dynamic loop) |
| `incore_6` (Output proj) | Same `initialize_pipe` missing |

These are **known PyPTO bugs** to be fixed. The pure-AIV functions all compile cleanly.

---

## PTOs with TPUSH/TPOP (split-level MLIR)

The generated `cce_kernels/ptoas/*.pto` files for Group functions show the
post-split MLIR with explicit `pto.tpush_to_aiv` / `pto.tpop_from_aiv` ops:

```mlir
// incore_1.pto (AIC function, after ExpandMixedKernel)
// Error: requires pto.initialize_pipe — missing in current codegen

func.func @qwen3_decode_layer_incore_1_aic(...) {
  %pipe0 = pto.initialize_pipe ...  // ← THIS op is missing in generated .pto
  ...
  pto.tpop_from_aiv ins(%pipe0) outs(%q_rot_nz_mat) : ...  // needs pipe handle
  pto.tpush_to_aiv ins(%pipe0, %t__tile) : ...
}
```

The `initialize_pipe` op establishes the AIC↔AIV FIFO channel. It should be
inserted by `ExpandMixedKernel` but is currently omitted for the incore_1/2/6 group.
`incore_5` has a separate bug (dynamic valid_len inside KV loop breaks MemRef mapping).

