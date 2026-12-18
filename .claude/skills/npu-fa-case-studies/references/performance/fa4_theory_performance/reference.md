# FA4 MXFP8 Theory Performance — Reference

## 1. Forward FLOPs (standard attention forward)

For one head, ignoring small normalization terms relative to matmuls:

- **QKᵀ**: dimensions `(S0 × H) · (H × S1)` → **2 · S0 · S1 · H** multiply-adds.
- **PV** (with softmax weights): `(S0 × S1) · (S1 × H)` → **2 · S0 · S1 · H** multiply-adds.

**Total (two matmuls):**

```
FLOPs_main = 4 × S0 × S1 × H
```

Softmax, masking, rescaling, and PLT-heavy paths add **effective** work not fully captured here; compare against measured **GOPS** from logs when available.

**TFLOPS from time:**

```
TFLOPS = (FLOPs_main / T_seconds) / 1e12
       = (FLOPs_main / (ticks / freq_Hz)) / 1e12
```

## 2. FIFO_MODE — three UB/GM path modes (`fa_performance_dn_kernel.cpp`)

The kernel sets **`FIFO_MODE`** (default **2** in-tree). Flags derived from mode:

| Mode | Macro name | `USE_L0C_TO_DUAL_UB_PATH_QK` | `USE_L0C_TO_UB_PV_PATH` | `USE_UB_TO_L1_PATH` |
|:---:|:---|:---:|:---:|:---:|
| 0 | `ALL_GM_PATH` | 0 | 0 | 0 |
| 1 | `ALL_UB_PATH` | 1 | 1 | 1 |
| 2 | `QK_PV_UB_ONLY` | 1 | 1 | 0 |

**Data paths (from kernel header comments):**

- **Mode 0 — ALL_GM_PATH**  
  - QK: L0C → **GM** → UB (TSTORE / TLOAD)  
  - P: UB → **GM** → L1 (TSTORE / TLOAD)  
  - PV: L0C → **GM** → UB (TSTORE / TLOAD)  

- **Mode 1 — ALL_UB_PATH**  
  - QK: L0C → UB (**TMOV**)  
  - P: UB → L1 (**TMOV** ND2NZ + **TINSERT**)  
  - PV: L0C → UB (**TMOV**)  

- **Mode 2 — QK_PV_UB_ONLY**  
  - QK: L0C → UB (**TMOV**)  
  - P: UB → **GM** → L1 (TSTORE / TLOAD) — *same GM round-trip style as mode 0 for this edge only*  
  - PV: L0C → UB (**TMOV**)  

**Theory cycle impact:**

- **FLOPs** do **not** change with `FIFO_MODE` for fixed `(S0, S1, H)`.
- **Cycles** change when the bound is **MTE / GM traffic / barriers** on Cube↔Vec edges:
  - Mode **0** exposes **GM** on **QK, P, and PV** — typically **largest** intermediate **MTE** and sync cost (matches optimization notes: all-GM paths inflate AIC MTE2 in traces).
  - Mode **1** removes **GM round-trips** for those stages → typically **smallest** MTE component **if** UB/L1 buffering and sync patterns fit (otherwise UB pressure or `TINSERT` cost can limit).
  - Mode **2** removes GM for **QK** and **PV** only; **P still hits GM** → **between** 0 and 1 for GM-heavy regimes.

**Baseline rule:** When extrapolating `ticks_ref` by `(S0×S1)`, keep **`FIFO_MODE` constant** or apply an explicit correction measured between modes on the same shape.

**Build:** `UF_ENABLE` must be **0** for modes **1** and **2** (kernel static assert).

## 3. S1 multi-tile scaling

Let **`n_s1 = ceil(S1 / CUBE_S1)`** be the number of K/V tiles along the sequence (must match the kernel’s actual tiling).

**Qualitative models:**

1. **Large S1 (many tiles)**  
   Wall time often behaves approximately:

   ```
   T ≈ T_warmup + n_s1 × T_tile_steady + T_drain
   ```

   For large `n_s1`, **T ∝ n_s1 ∝ S1** when `CUBE_S1` is fixed (startup/drain amortized). See double-buffer discussion in [prediction.md](../prediction.md) §8.2.

2. **Linear work scaling**  
   Total matmul work scales as **S0 × S1 × H**, so **FLOPs_main ∝ S0 × S1** for fixed `H`.

3. **Scaling from a reference measurement** (rough):

   ```
   ticks_est ≈ ticks_ref × (S0×S1) / (S0_ref×S1_ref) × correction_overhead
   ```

   Use **`correction_overhead ≥ 1`** when increasing `n_s1` adds barrier/FIFO effects; use **≤ 1** only if logs show super-linear overlap improvement (rare).

## 4. MXFP8 and memory-bound time

When the **AIC MTE2 path** (GM→L1, K/V loads) dominates ([fa-pipeline-bottleneck.md](../case-studies/fa-pipeline-bottleneck.md) §3–4), **time scales with bytes moved**, not only FLOPs.

**First-order byte model per S1 tile** (illustrative; use actual layout sizes from the kernel):

- **K tile**: `S_k_rows × CUBE_S1 × bytes_kv`
- **V tile**: similar volume depending on layout.

If **`bytes_kv` is halved** (e.g., MXFP8 vs fp16 for K/V), **MTE2-bound** contribution often scales ~**0.5×** for that component — but **FIXP, CUBE, VEC** may still limit overall time.

**Mixed roofline:**

```
T_bound = max(T_compute, T_mte, T_vec, …)
```

Identify the limiting unit from PMU (`mte2_*`, `simd_busy_cycle`, `cube_*`) when grounding estimates.

## 5. S0 and multi-core

**Within one AI Core:**

- Two **AIV** cores often split rows: **S0/2** rows each; cube matmuls still use full **S0** rows on **AIC** for that block.

**Across AI Cores (`N` cores):**

- **Ideal** independent blocks: throughput scales **`~ N ×` single-core throughput**.
- **DDR-limited**: if each core streams full K/V with no reuse, total BW may saturate — scaling **sub-linear**.

Document assumptions explicitly when reporting multi-core theory numbers.

## 6. Constants (defaults)

- **DDR-oriented sustained BW** (order of magnitude for modeling): see `bandwidth_limit` and MTE linear fits in [prediction.md](../prediction.md) §8.1–8.2 (`~30 B/cycle` scale on A5-class configs in this repo).
- **Clock**: use the simulator or device frequency the user specifies (e.g., **1 GHz** → 1 tick = 1 ns).

## 7. Related measured baseline

Single-core FA reference (fp path, simulator): **H=128, S0=128, S1=1024** → ~**1.925 TFLOPS** achieved, **vector-limited** with heavy MTE2 on AIC — see [fa-pipeline-bottleneck.md](../case-studies/fa-pipeline-bottleneck.md) §13.
