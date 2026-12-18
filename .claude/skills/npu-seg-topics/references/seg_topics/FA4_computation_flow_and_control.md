# FA4 on Ascend 950PR (A5): Computation Flow, Conditional Rescale, and Cross-Core Control

This document describes the FlashAttention-4 (FA4) DN-kernel implementation for Ascend 950PR (A5), with emphasis on:

1. The **CVCV** cross-core pipeline and how **`skip_rescale`** switches between full **CVCV** and reduced **CVC** paths.
2. **Tile-ID-dependent** cube control driven by per-tile `emax` (running-max) delta from `compute_p`.
3. Comparison with **GPU FA4** (warp specialization + correction warpgroup).
4. Broader **tile-level dynamic sparse** patterns (BLASST/BLaST, MoE top-k) and when decoupled control is preferable to a tightly fused megakernel.

Primary sources in this tree:

| File | Role |
|------|------|
| `fa_performance_dn_kernel.cpp` | Main kernel: `compute_qk`, `compute_p`, `compute_pv`, `compute_gu`, `runTFA` |
| `pto_macro_fa_dn_softmax.hpp` | Streaming softmax + skip-status write |
| `pto_macro_fa_dn_gu.hpp` | Running output update (GU) |
| `fa_performance_kernel.h` | FIFO sizes, skip-status layout, launch API |
| `CMakeLists.txt` | `SKIP_RESCALE` → `skip_rescale` compile flag |

---

## 1. High-Level Architecture: CVCV on A5

A5 FA uses a **physically split Cube + Vector (CV)** pipeline coordinated by FFTS flags and explicit FIFOs. Each logical S1 tile (`tile_id`) walks through four stages:

```
  tile_id along S1 ──────────────────────────────────────────────────────────►

  ┌─────────┐    ┌─────────┐    ┌─────────┐    ┌─────────┐
  │ QK      │    │ P       │    │ PV      │    │ GU      │
  │ Cube    │───►│ Vector  │───►│ Cube    │───►│ Vector  │
  │ fp32    │    │ fp16 P  │    │ fp32    │    │ fp32 O  │
  └─────────┘    └─────────┘    └─────────┘    └─────────┘
   compute_qk     compute_p      compute_pv     compute_gu
```

**Naming used in this doc:**

| Abbreviation | Meaning |
|--------------|---------|
| **CVCV** | Full four-stage path: Cube → Vec → Cube → Vec (includes GU rescale/update) |
| **CVC** | Cube → Vec → Cube only for this tile: **GU vector stage is skipped** because conditional rescale determined the tile contributes no rescale work |

On A5, Cube and Vector are **different AI Cores** on the same die. They do not share a single CTA; synchronization is via:

- **FFTS buffer flags** (`TSync_Custom`, `FftsBufferFlag`)
- **Intra-block SS buffer** (`__ssbuf__`) for skip-status handoff Vec → Cube
- **Ping-pong FIFOs** (`kFaCvFifoSize = 8`) between stages

Default tuning (`fa_performance_kernel.h`):

```cpp
constexpr int kFaCvFifoSize = 8;
constexpr int kFaCvFifoConsSyncPeriod = kFaCvFifoSize / 2;  // = 4
constexpr int kFaQkPreload = 4;
constexpr int kFaCubeS1 = 128;
constexpr int kFaTileS1 = 256;
```

Build knob (`CMakeLists.txt`):

```cmake
set(SKIP_RESCALE "OFF" CACHE STRING "Enable conditional rescaling (ON/OFF)")
# Requires FIFO_MODE=1 (ALL_UB path)
```

---

## 2. FA4 Conditional Softmax Rescaling (Algorithm)

FA4 (Tri Dao et al., Blackwell) introduces **conditional online softmax rescaling**: skip expensive `O ← exp(m_old − m_new) · O` updates when the running-max change is numerically insignificant, while preserving correctness via final normalization.

### 2.1 FA4 update rule (GPU reference)

From [FlashAttention-4 paper](https://arxiv.org/html/2603.05451) (Eq. 6):

$$
O_j = \begin{cases}
\exp(m_{j-1}-m_j)\,O_{j-1} + \exp(S_j-m_j)\,V_j & \text{if } m_j - m_{j-1} > \tau \\
O_{j-1} + \exp(S_j-m_{j-1})\,V_j & \text{otherwise}
\end{cases}
$$

- Threshold $\tau = \log_2(256) = 8.0$ in **unscaled logit space** (factor 256 slack).
- Final output still normalized by true $(m_{\text{final}}, \ell_{\text{final}})$.
- Decision at **warp granularity** to avoid divergence: if **any** lane needs rescale, whole warp rescales.

### 2.2 A5 implementation in `compute_p`

When `skip_rescale=1`, after each non-initial tile the vector softmax macro computes:

```cpp
constexpr float scale = 1.0f / sqrt(HEAD_SIZE);
constexpr float threshold = 8.0f / scale;   // ≡ 8 · sqrt(d) in raw logit space

TSUB(deltaMaxTile, local_max, new_global_max);   // per-row delta
TROWMAX(ctrlTile, deltaMaxTile, local_sum);      // reduce to scalar decision

if (*(ctrlTile.data()) < threshold)
    write_skip_status_slot(tile_id, is_vec1, 1);  // SKIP rescale
else
    write_skip_status_slot(tile_id, is_vec1, 0);  // DO rescale
```

**Interpretation:**

| Quantity | Meaning |
|----------|---------|
| `local_max` | Row-wise max of current QK tile (after merging with prior global max in the softmax path) |
| `new_global_max` | Running global max **before** this tile |
| `deltaMaxTile` | Per-row $\tilde{m} - m_{\text{prev}}$ |
| `ctrlTile` | Row-reduced scalar compared against threshold |
| `threshold = 8/scale` | FA4's $\tau=8$ mapped into the kernel's scaled softmax domain |

The manual vector path (`USE_MANUAL`) computes the same delta via `vsub(vreg_delta_max, max_0a, vreg_x_max_f32_b)` and stores it in UB scratch at **254 KiB** before the scalar compare at **255 KiB**.

**Outputs per tile from `compute_p`:**

| Artifact | Consumer |
|----------|----------|
| `x_exp` / `pMatTile` (fp16 P) | Cube `compute_pv` |
| `l1_exp_max_ififo` (= `exp(m_old − m_new)` when rescale happens) | Vec `compute_gu` |
| `write_skip_status_slot(tile_id, …)` | Cube `compute_pv`, Vec `compute_gu` |

When `skip_rescale=0`, every tile always rescales (standard FlashAttention-2 streaming path).

---

## 3. Skip Status: Tile-ID Slot Layout and CV Handoff

### 3.1 SS buffer slots

Defined in `pto_macro_fa_dn_softmax.hpp` / `fa_performance_kernel.h`:

```cpp
constexpr int SKIP_STATUS_FIFO_SIZE = kFaCvFifoSize;  // 8
constexpr uint64_t SKIP_STATUS_SSBUF_BASE = 0x100;

// Per tile_id slot (ring buffer):
//   [vec0_flag : uint64] [vec1_flag : uint64]
//   slot index = tile_id % SKIP_STATUS_FIFO_SIZE
```

A5 has **two vector subblocks** (`VEC_CORES = 2`). Both must agree for a tile to be treated as "skip":

```cpp
curr_skip = (read_skip_status_slot(tile_id, false) != 0 &&
             read_skip_status_slot(tile_id, true)  != 0);
```

This mirrors GPU FA4's warp-level "any lane needs rescale → whole group rescales", adapted to **subblock-level AND** on A5.

### 3.2 Producer / consumer timing

```
compute_p(tile=N)  ──write──►  SS[slot N%8]  ──read──►  compute_pv(tile=N)
                              ──read──►  compute_gu(tile=N)
```

**Pipeline lag:** In steady state (`runTFA`), `compute_p` runs on `next_qk_tile = tile_id + qkPreloadNum` while `compute_pv`/`compute_gu` run on `tile_id`. With default `qkPreloadNum = 4` and `SKIP_STATUS_FIFO_SIZE = 8`, the skip-status ring has sufficient depth so Cube reads complete before Vec overwrites the slot.

### 3.3 FIFO consume synchronization

Both Vec and Cube use phased wait/notify on `SS_BUF_READY`:

```cpp
// Vec (producer): after writing skip status
set_intra_block(PIPE_S, FftsBufferFlag::SS_BUF_READY);

// Cube (consumer): before reading skip status
wait_intra_block(PIPE_S, FftsBufferFlag::SS_BUF_READY);
wait_intra_block(PIPE_S, FftsBufferFlag::SS_BUF_READY + 16);  // dual-core
```

`aiv_should_wait_consumption` / `should_notify_consumption` gate these every `kFaCvFifoConsSyncPeriod` (= 4) tiles to match FIFO drain semantics — same pattern as QK→P and PV→GU FIFOs.

---

## 4. Cube Control: `compute_pv` State Machine (Tile-ID Dependent)

When `skip_rescale=1`, Cube reads **current and previous** tile skip flags and selects among four modes. This is the core **tile-ID-dependent cube control** path.

```cpp
prev_skip = (tile_id==0) ? false : both_vec_cores_skipped(tile_id-1);
curr_skip = both_vec_cores_skipped(tile_id);

cond2 =  curr_skip && prev_skip;   // skip → skip
cond3 = !curr_skip && !prev_skip; // rescale → rescale  (normal FA2 GU path)
cond4 = !curr_skip && prev_skip;  // skip → rescale     (transition / merge)
```

### 4.1 PV matmul destination and accumulator mode

| Condition | `dstTile` | `AccMode` (sub_tile 0) | Semantics |
|-----------|-----------|------------------------|-----------|
| `curr_skip` | `pvAccPendTile` | `Acc` if `cond2`, else `Init` | Accumulate PV into **pending** buffer without exposing to GU |
| `!curr_skip` | `pvAccTile` | `Init` | Normal current-tile PV for GU |

`pvAccPendTile` and `pvAccCurrTile` live at distinct L0C addresses (`0x20000`, `0x30000`).

### 4.2 TMOV to Vector after PV (end of sub-tile loop)

| Condition | Cube → UB action |
|-----------|------------------|
| **cond3** (normal) | `TMOV(pvVecTile, pvAccTile)` — standard CVCV |
| **cond4** (transition) | `TMOV(pvPendTile, pvAccPendTile)` **and** `TMOV(pvVecTile, pvAccTile)` — flush deferred accumulation |
| **cond2** / `curr_skip` | Sync only; no PV payload to GU |

### 4.3 GU path: CVCV vs CVC

In `compute_gu`:

```cpp
if (vec0_cur_skip && vec1_cur_skip) {
    // CVC path: skip entire GU stage for this tile_id
    pv2guSync.wait(); pvUbBufSync.wait();
    return;
}

skip_cond = !curr_skip && prev_skip;  // cond4 at GU
pto_macro_fa_gu(..., skip_cond);
```

**GU macro behavior** (`pto_macro_fa_dn_gu.hpp`):

- Normal: `O = O * exp_max + PV_tile`
- `skip_cond` (transition): first `O += pv_pend_tile` (merge deferred PV), then multiply by `exp_max` and add current PV

| Tile pattern | Pipeline | GU work |
|--------------|----------|---------|
| rescale (`skip=0`) | **CVCV** | Full `exp_max` rescale + add PV |
| skip after skip | **CVC** | GU **return early** |
| skip → rescale | **CVCV** (special) | Merge `pv_pend` then rescale |

---

## 5. End-to-End Pipeline Schedule

### 5.1 Stage ownership

| Stage | Core | Exclusive with |
|-------|------|----------------|
| `compute_qk` | Cube | `compute_pv` |
| `compute_p` | Vector | `compute_gu` |
| `compute_pv` | Cube | `compute_qk` |
| `compute_gu` | Vector | `compute_p` |

### 5.2 Loop structure in `runTFA`

The host loop has **three phases** (see `fa_performance_dn_kernel.cpp`):

| Phase | Loop variable | Cube | Vector |
|-------|---------------|------|--------|
| **Preload** | `preload_tile = 0 … qkPreload−1` | `compute_qk(preload_tile)` | `compute_p(preload_tile)` |
| **Steady** | `tile_id = 0 … num_tiles − qkPreload − 1` | `compute_qk(tile_id + qkPreload)` then `compute_pv(tile_id)` | `compute_p(tile_id + qkPreload)` then `compute_gu(tile_id)` |
| **Drain** | `tile_id = steady_end … num_tiles − 1` | `compute_pv(tile_id)` only | `compute_gu(tile_id)` only |

Naming in steady state:

- `next_qk_tile = tile_id + qkPreloadNum` — QK/P **run ahead** by `qkPreload` tiles.
- PV/GU consume **lagging** tiles `0, 1, 2, …` whose P stage finished in preload or earlier steady iterations.

Within each `(tile_id, sub_tile)` iteration the source order is fixed:

```
Cube QK(next)  →  Vec P(next)  →  Cube PV(tile_id)     // per sub_tile
                 Vec GU(tile_id)                        // once after all sub_tiles
```

Cube never runs QK and PV concurrently; Vector never runs P and GU concurrently. Cross-core overlap comes from **different tile indices** executing at the same wall-clock time on the two cores.

### 5.3 Worked example: `qkPreload = 2` (logical tile view)

Assume `num_tiles` is large enough to show steady state, **`skip_rescale = 0`** (always CVCV), **`FIFO_MODE=1`** (UB handoff path), and **`kTileFactor = 1`** (one cube matmul atom per logical tile — see §5.4 for `kTileFactor = 2` expansion). Default config uses `Tile_S1=256`, `Cube_S1=128` so `kTileFactor=2`; the logical-tile trace below is the collapsed view; §5.3.2 adds the default two-sub-tile case.

#### 5.3.1 Micro-pipelines, FIFO slots, and CV `tpush`/`tpop` control

On A5, **AIC-SU** (Cube scalar/control) and **AIV-SU** (Vector scalar/control) issue MTE/M/Fix/V ops and drive **FFTS cross-core flags**. In this kernel, inter-core handoffs use `TSync_Custom` (`fa_performance_dn_kernel.cpp`):

| Sync object | Producer (tpush-ctrl) | Consumer (tpop-ctrl) | Payload | Ring index |
|-------------|----------------------|----------------------|---------|------------|
| `qk2smSync` | Cube after `TMOV` L0C→`qkVecTile` → `record()` | Vec `P` at `row_slice==0` → `wait()` | QK scores in UB | `tile_id % 8` (`qkVecTile`) |
| `sm2pvSync` | Vec after `TINSERT` P→L1 → `record()` | Cube `PV` at `sub_tile==0` → `wait()` | fp16 `P` in L1 `pMatTile` | `tile_id % 8` (`pMatTile`) |
| `pv2guSync` | Cube after `TMOV` L0C→UB → `record()` | Vec `GU` → `wait()` | PV partial sum | `tile_id % 8` |
| `pvUbBufSync` | Cube `record()` after `TMOV` | Vec `GU` → `wait()` before macro | UB PV buffer ready | ping-pong `tile_id % 2` |

**Backward FIFO credit** (same flags, `flag_id+1`): producer `allocate()` blocks when the ring slot is still owned by the consumer; consumer `free()` after consumption. Example: `qk2smSync.allocate()` at start of `QK` when `tile_id >= 8`; `qk2smSync.free()` at end of `P` when the ring slot can be reused.

Below, **tpush** = `record()` (data ready), **tpop** = `wait()` (data available). Intra-core `set_flag`/`wait_flag` between MTE2/MTE1/M/FIX/V are omitted for space.

**`QK₀` on AIC-SU** (tile `0`, buffer slot `0 % 8`):

| Step | Pipe | Action |
|------|------|--------|
| 1 | MTE2 | `TLOAD` Q (tile 0 only), `TLOAD` K strip |
| 2 | MTE1 | wait MTE2 |
| 3 | M | `MMAD` K^T·Q → L0C (`AccMode::Init`) |
| 4 | FIX | `TMOV` L0C → `qkVecTile[0]` |
| 5 | FFTS | **`qk2smSync.record()`** — tpush QK₀ → AIV |

**`P₀` on AIV-SU** (starts after tpop QK₀; can overlap AIC `QK₁` once QK₀ tpush completes):

| Step | Pipe | Action |
|------|------|--------|
| 1 | FFTS | **`qk2smSync.wait()`** — tpop QK₀ |
| 2 | V | streaming softmax on `qkVecTile[0]` → `x_exp`, `exp_max` |
| 3 | MTE3 | `TINSERT` fp16 P → `pMatTile[0 % 8]` |
| 4 | FFTS | **`sm2pvSync.record()`** — tpush P₀ → AIC (arms future `PV₀`) |
| 5 | FFTS | `qk2smSync.free()` — release QK slot 0 (when period allows) |

**Steady iteration `tile_id = 0`** (source order per sub-tile: `QK₂` → `P₂` → `PV₀` → then `GU₀`):

| Core | Tile | Key deps | Notes |
|------|------|----------|-------|
| AIC | `QK₂` | — | Runs **ahead**; tpush `qkVecTile[2%8]` |
| AIV | `P₂` | tpop `QK₂` | Not on critical path for `PV₀` |
| AIC | `PV₀` | **`sm2pvSync.wait()` = tpop `P₀`** (from preload) | `MMAD` P₀@V₀ **`AccMode::Init`**; not waiting on `P₂` |
| AIC | end `PV₀` | — | `TMOV` L0C → `runningOTile`; **`pv2guSync.record()`** tpush PV₀ |
| AIV | `GU₀` | **`pv2guSync.wait()`** tpop PV₀ | `tile_id==0`: sync only, **no** `O*exp_max+PV` macro |

**Steady iteration `tile_id = 1`** (shows P→PV and PV→GU chain the user asked about):

| Core | Tile | Key deps | Notes |
|------|------|----------|-------|
| AIC | `PV₁` | **`sm2pvSync.wait()` = tpop `P₁`** | `MMAD` **`AccMode::Init`** on sub_tile 0 |
| AIC | end `PV₁` | — | **`TMOV` L0C → `pvVecTile[1%2]`**; `pv2guSync.record()` |
| AIV | `GU₁` | tpop PV₁ via `pv2guSync` + `pvUbBufSync` | `O ← O·exp_max[P₁] + PV₁` (first real rescale) |

Similarly, **`PV₂` tpop-ctrl waits on `P₂`** (finished in steady iter 0), and **`GU₂`** tpop-ctrl waits on the **`PV₂` tpush** (`TMOV` to `pvVecTile[2%2]`).

#### Preload (`qkPreload = 2`) — collapsed logical view

Cube and Vector each run two tiles with **no PV/GU yet**:

```
Core │  time →
─────┼──────────────────────────────────
Cube │  QK₀   QK₁
Vec  │  P₀    P₁
```

Sync edges established during preload:

- `P₀` **tpop** `QK₀` (`qk2smSync.wait()`); `P₁` **tpop** `QK₁`.
- `P₀`, `P₁` **tpush** `sm2pvSync.record()` so later `PV₀`, `PV₁` can **tpop** before `MMAD`.

#### 5.3.2 Time-domain pipeline (`qkPreload = 2`, `kTileFactor = 1`)

Use only the real pipe groups when reasoning about timing:

| Core | Pipe group | What it carries in this kernel |
|------|------------|---------------------------------|
| **AIC** | `SU` | FFTS waits/records (`qk2sm`, `sm2pv`, `pv2gu`, `pvUbBuf`) |
| **AIC** | `MTE2` | Q/K/V tile loads into cube-side operands |
| **AIC** | `M` | QK and PV matmul |
| **AIC** | `FIX` | L0C → Vector handoff (`TMOV`/fixpipe), then data-ready record |
| **AIV** | `SU / TPOP` | FFTS waits/records; TPOP for QK/PV/P availability and SS-buffer ctrl push |
| **AIV** | `V` | Softmax `P` and GU vector update |
| **AIV** | `MTE3` | `TINSERT` P into `pMatTile` for later PV |

The important time-domain fact is the **index skew**:

```
steady loop index = t

AIC: QK(t+2)  then  PV(t)
AIV: P(t+2)   then  GU(t)
```

So `P₂` can run at the same wall-clock region as `PV₀`, but **`PV₀` consumes `P₀`, not `P₂`**. The preload phase has already produced `P₀` and `P₁`.

There are two different producer products from `P_t`:

| Product | Producer pipe | Consumer |
|---------|---------------|----------|
| `P_t` data (`pMatTile`) | AIV `MTE3` (`TINSERT`) + `sm2pvSync.record()` | AIC `PV_t` matmul data path |
| `P_tctrl` skip status | AIV `SU` (`write_skip_status_slot`, `SS_BUF_READY`) | AIC skip-rescale control path |

The control path should be read as `P_tctrl`, not as P data. In the current code, `compute_pv` waits/reads ctrl for every tile before the PV matmul, including `PV0`. Semantically, `P0ctrl` is forced non-skip by the init softmax path, so it does not make a real branch decision for `PV0`; it only keeps the generic per-tile control protocol uniform.

Shifted physical pipeline slots:

The columns below are **pipeline-order slots**, not equal-cycle timing. They intentionally shift each tile across `MTE2 → M → FIX` so the data dependencies are visible. Entries in the same column can overlap when they use different pipes or are a producer/consumer handshake (`record` on one side, `TPOP` on the other).

```
slot          S0          S1          S2                  S3                  S4                         S5                         S6                         S7                         S8
---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
AIC MTE2      ld QK0      ld QK1      ld QK2              -                   ld V0                      ld QK3                     -                          ld V1                      ld QK4
AIC M         -           QK0         QK1                 QK2                 -                          PV0 Init                   QK3                        -                          PV1 Init/pend
AIC FIX       -           -           push QK0            push QK1            push QK2                   -                          TMOV PV0 → runningO        push QK3                   -
AIC SU        -           -           -                   -                   TPOP P0ctrl                -                          -                          TPOP P1ctrl                -

AIV TPOP      -           -           TPOP QK0            TPOP QK1            TPOP QK2                   -                          TPOP PV0                   TPOP QK3                   -
AIV V         -           -           -                   P0                  P1                         P2                         GU0 sync                   P3                         -
AIV MTE3      -           -           -                   -                   push P0                    push P1                    push P2                    -                          push P3
AIV SU        -           -           -                   -                   push P0ctrl                push P1ctrl                push P2ctrl                -                          push P3ctrl
```

Read the important overlaps from the table:

- `S2`: AIC `FIX` **push QK0** and AIV `TPOP QK0` can be the same handoff window.
- The actual QK data dependency is **AIC FIX → AIV V softmax** (`QK0 → P0`, `QK1 → P1`, `QK2 → P2`). `TPOP` only arms the consumer; it is not the compute consumer.
- `S4`: AIV `MTE3/SU` **push P0 + P0ctrl** while AIC prepares the fixed `PV0` path. `P0ctrl` is protocol-only because `PV0` must seed `runningO`.
- In the skip-rescale case, `PV1`/`PV2` may compute into pending L0C and then **skip FIX/L0C→UB and skip GU compute**; only sync/credit bookkeeping remains.
- Later ctrl dependencies must only point forward in time: `P2ctrl`/`P3ctrl` are useful examples because they decide whether later PV results stay pending or trigger a current+pending L0C→UB flush for GU.

![FA4 msprof pipeline correlation](./fa4_msprof_pipeline_correlation.svg)

Data arrows, written by tile index. The QK→P edge is the real data dependency from AIC FIX output to AIV softmax compute; `TPOP` only gates the consumer. The PV→GU edge is conditional in `skip_rescale=1` because skipped tiles only do sync/credit bookkeeping:

```
QK0 data: AIC FIX(QK0) --qk2sm--> AIV V(P0)
QK1 data: AIC FIX(QK1) --qk2sm--> AIV V(P1)
QK2 data: AIC FIX(QK2) --qk2sm--> AIV V(P2)
P2ctrl/P3ctrl: AIV SU(ctrl) --> later AIC PV compute/FIX decision
PV skip tile: PV sync/credit only, no AIV GU compute
```

The **producer side** of tile `2` (`QK2 → P2`) appears before the **consumer side** of tile `0` (`PV0 → GU0`) in the source loop, but they are independent except for sharing the same physical core resources. `PV0` is gated only by the previously pushed `P0`; `GU0` is gated only by the just-finished `PV0`.

**PV0 special case:** `PV0` is a fixed normal schedule. It does a cube matmul and FIX handoff to seed `runningOTile`; `GU0` waits for the handoff but does not call the GU update macro because there is no previous running output to rescale. Do not draw a timing dependency from `P0ctrl` back into `PV0`; `P0ctrl` is forced non-skip and only keeps the generic protocol uniform.

**First meaningful skip-control point:** `PV1` compute starts from a fixed init schedule as well. The tighter timing problem is the next control handoff: `P2ctrl` must arrive before the later `PV2` compute/FIX decisions. In the skip→non-skip case, `PV2` needs to choose the current accumulator mode and its FIX/TMOV path may also flush the pending `PV1` result to UB for GU. This gives only roughly one `QK(i+3)` wave of latency budget between producing `P(i+2)ctrl` and needing the `PV(i+2)` result / pending flush decision.

**FIFO depth:** The `sm2pv` FIFO stores the `P` tiles produced ahead of use. With `qkPreload=2`, `P0` and `P1` are already resident before `PV0` starts; with `kFaCvFifoSize=8`, later tiles can also stay in flight until backward credits (`allocate/free`) apply pressure.

#### Steady state (`tile_id = 0, 1, 2, …`) — collapsed logical view

```
Core │  time →
─────┼──────────────────────────────────────────────────────────────────
Cube │  QK₂ PV₀ │ QK₃ PV₁ │ QK₄ PV₂ │ QK₅ PV₃ │ …
Vec  │  P₂  GU₀ │ P₃  GU₁ │ P₄  GU₂ │ P₅  GU₃ │ …
       ↑        ↑
       │        └── GUₜ uses exp_max from Pₜ, PV from Cube PVₜ (tpop pv2gu)
       └── P runs qkPreload=2 ahead of PV/GU
```

This matches the intended schedule:

> Cube: `QK₀ QK₁ QK₂ PV₀ QK₃ PV₁ QK₄ PV₂ …`  
> Vec:  `P₀ P₁ P₂ GU₀ P₃ GU₁ P₄ GU₂ …` (when no skip)

**Lag table** (steady iteration `tile_id = t`):

| Stage | Tile index | First runs at | Consumer tpop target |
|-------|------------|----------------|----------------------|
| QK | `t + 2` | Steady `tile_id = t` (or preload) | AIV `P_{t+2}` tpop `qk2sm` |
| P | `t + 2` | Same steady iteration as QK | AIC `PV_t` tpop `sm2pv` on **`P_t`**, not `P_{t+2}` |
| PV | `t` | Same steady iteration | AIV `GU_t` tpop `pv2gu` |
| GU | `t` | End of same steady iteration | Uses `exp_max` from **`P_t`**, UB PV from **`PV_t` tpush** |

So when Cube starts `PV₀`, Vector has already finished `P₀` in preload. When Vector runs `GU₀`, Cube has just finished `PV₀` in the same steady iteration (`pv2gu` tpush → GU tpop).

#### Drain (last `qkPreload` tiles)

When `num_tiles = N`, steady runs for `tile_id = 0 … N−3`, drain for `tile_id = N−2 … N−1`:

```
Core │  time →
─────┼──────────────────────
Cube │  PV_{N-2}  PV_{N-1}
Vec  │  GU_{N-2}  GU_{N-1}
```

No new QK/P — only PV/GU finish the pipeline tail.

### 5.4 Sub-tile expansion (`kTileFactor = Tile_S1 / Cube_S1 = 2`)

With default `Tile_S1=256`, `Cube_S1=128`, each **logical tile** is two cube/vec slices. One steady iteration `tile_id = t` becomes:

```
sub=0:  Cube QK_{t+2, sub0}  →  Vec P_{t+2, slice0}  →  Cube PV_{t, sub0}  [AccMode::Init]
sub=1:  Cube QK_{t+2, sub1}  →  Vec P_{t+2, slice1}  →  Cube PV_{t, sub1}  [AccMode::Acc]
        Vec GU_t             (once, after both sub_tiles)
```

Example steady `tile_id = 0` with `qkPreload = 2`:

```
Cube: QK₂.₀  PV₀.₀  QK₂.₁  PV₀.₁
Vec:  P₂.₀  P₂.₁  GU₀
```

QK matmul is always **`AccMode::Init`** per tile (each QK tile is a fresh `K^T Q` block). PV uses **Init on sub_tile 0, Acc on sub_tile 1** to accumulate the two `Cube_S1` strips into one logical `Tile_S1` PV result in L0C (`pvAccCurrTile`).

### 5.5 PV L0C → Vector handoff (`TMOV`, init/acc, tile 0 special case)

At the **last sub_tile** of `compute_pv`, Cube moves L0C fp32 accumulator to Vector UB (unless `skip_rescale` skip path elides it):

| `tile_id` | L0C accumulator | `AccMode` | Push to Vector? | Destination |
|-----------|-----------------|-----------|-----------------|-------------|
| 0 | `pvAccCurrTile` | Init→Acc over sub_tiles | **Yes** | `runningOTile` directly |
| ≥ 1 | `pvAccCurrTile` | Init→Acc over sub_tiles | **Yes** | `pvVecTile[tile_id % 2]` |
| any (skip) | `pvAccPendTile` | Acc when skip→skip | **No** (or pend flush on transition) | deferred |

Code path (`skip_rescale=0`):

```cpp
// After last sub_tile matmul completes:
if (tile_id == 0) {
    wait_intra_block(PIPE_FIX, RUNNING_O_AVALIABLE);
    TMOV(runningOTile, pvAccTile);           // seed running O — no prior O to rescale
} else {
    TMOV(pvVecTile[pv_ub_buf_idx], pvAccTile); // ping-pong buffer for GU
}
pvUbBufSync.record();
pv2guSync.record();
```

**PV₀ specifics:**

1. **Matmul:** `P₀ @ V₀` into L0C, Init+Acc across two sub_tiles (if `kTileFactor=2`).
2. **Fixpipe / TMOV:** L0C → **`runningOTile`** in Vector UB (not `pvVecTile[0]`).
3. **GU₀:** `compute_gu` runs sync waits but **`tile_id > 0` guard skips `pto_macro_fa_gu`** — no `O * exp_max + PV` because tile 0 has no previous running output. First rescale+merge starts at **GU₁** using `exp_max` from `l1_exp_max_ififo[1]` (written by `P₁`).

**PV₁ onwards:**

1. Cube `TMOV` → `pvVecTile[t % 2]`.
2. Vector `GU_t`: `runningOTile = runningOTile * exp_max[t] + pvVecTile` (full CVCV).

Handoff uses `AccToVecMode::DualModeSplitM` (split-M fixpipe copy from Cube L0C to Vec UB). With `FIFO_MODE=1`, QK also uses Cube→Vec `TMOV` into `qkVecTile`; P uses Vec `TINSERT` into L1 `pMatTile` for the PV matmul — the PV stage does **not** re-read P from GM on the hot path.

### 5.6 Sync / FIFO dependency diagram (`qkPreload = 2`)

```mermaid
sequenceDiagram
    participant C as Cube
    participant V as Vector

    Note over C,V: Preload
    C->>C: QK0
    C-->>V: qk2smSync
    V->>V: P0
    V-->>C: sm2pvSync (armed)
    C->>C: QK1
    C-->>V: qk2smSync
    V->>V: P1

    Note over C,V: Steady tile_id=0
    C->>C: QK2
    V->>V: P2
    C->>C: PV0 (wait sm2pvSync for P0)
    C->>V: TMOV L0C → runningOTile
    C-->>V: pv2guSync
    V->>V: GU0 (sync only, no rescale macro)

    Note over C,V: Steady tile_id=1
    C->>C: QK3
    V->>V: P3
    C->>C: PV1 (wait P1)
    C->>C: if skip, accumulate pending only
    C-->>V: pv2guSync / pvUbBufSync bookkeeping
    V->>V: GU slot early-returns when curr_skip=true
```

**Critical ordering for PV₀:** `sm2pvSync.wait()` at `PV₀` sub_tile 0 blocks until **`P₀` completes** (preload), not until `P₂` in the same steady iteration. The preload depth `qkPreload=2` guarantees `P_t` is done before `PV_t` starts.

### 5.7 Steady-state with `skip_rescale = 1` (CVC vs CVCV)

Same schedule slots; **GU may become a no-op** and **PV may omit TMOV**:

| GU tile | Condition | Vector action |
|---------|-----------|-----------------|
| `GU_t` | `curr_skip` | Early return — **CVC** (no rescale, no PV read) |
| `GU_t` | `!curr_skip`, `prev_skip` | Full GU + merge `pv_pend` (`skip_cond`) |
| `GU_t` | normal | Standard `O * exp_max + PV` |

Cube side for the same tile:

| PV tile | `curr_skip` | L0C dest | TMOV to Vec? |
|---------|-------------|----------|--------------|
| skip | yes | `pvAccPendTile` | No (accumulate deferred) |
| skip→rescale | no after yes | `pvAccCurrTile` + flush pend | Yes, both pend and curr on transition |
| normal | no | `pvAccCurrTile` | Yes (as §5.5) |

With skip, the Vec trace is better read as `P₂, GU-sync, P₃, GU-early-return, ...`: skipped GU slots still consume sync/credit events, but they do not run the vector update macro.

### 5.8 Mermaid: skip_rescale control flow

```mermaid
flowchart TD
    QK[Cube: compute_qk] --> P[Vec: compute_p]
    P --> |"delta_max vs threshold"| SS[(SS skip_status slot tile_id%8)]
    P --> |P tile fp16| PV[Cube: compute_pv]
    SS --> PV
    PV --> |pvVecTile / pvPendTile| GU[Vec: compute_gu]
    SS --> GU
    GU --> |curr_skip| SKIP[Early return CVC]
    GU --> |!curr_skip| RESCALE[O rescale + add PV CVCV]
```

---

## 6. Comparison: GPU FA4 Dynamic Control

The Zhihu article referenced ([知乎 FA4 分析](https://zhuanlan.zhihu.com/p/201158236236286416)) aligns with the public FA4 narrative: **asymmetric Blackwell scaling** (tensor cores 2× faster than exp/SFU/memory) forces algorithm/kernel co-design. Below is a structured comparison with this A5 port.

### 6.1 GPU FA4: warp specialization

On NVIDIA Blackwell (SM100), FA4 uses **warp-specialized CTAs** ([DeepWiki SM100](https://deepwiki.com/Dao-AILab/flash-attention/4.4-sm100-warp-specialization), [Modal reverse-engineering](https://modal.com/blog/reverse-engineer-flash-attention-4)):

| Warp group | Role |
|------------|------|
| Load warps | TMA fetch Q/K/V |
| Softmax warps (×2) | Online softmax, write P to TMEM |
| MMA warp | Async `tcgen05.mma` P@V |
| **Correction warps** | Conditional O rescale (off critical path) |
| Epilogue warp | TMA store O |

**Key GPU mechanisms:**

1. **TMEM handoffs** — softmax → MMA → correction communicate through tensor memory, not GM.
2. **Dedicated correction warpgroup** — conditional rescale decoupled from softmax and MMA issue.
3. **Warp-level OR reduction** — any thread needs rescale ⇒ whole warp rescales (no fine-grained divergence).
4. **Software exp on FMA** — reduces SFU/MUFU contention; softmax warpgroups explicitly anti-alias exp phases.

### 6.2 A5 FA4 port: functional mapping

| GPU FA4 | A5 FA4 DN kernel |
|---------|------------------|
| Warp specialization (roles) | **Physical core specialization** (Cube vs Vec) |
| TMEM P/O staging | L1 Mat tiles + L0C acc + UB Vec tiles + optional GM FIFO (`FIFO_MODE=1`) |
| Correction warpgroup | **`compute_gu`** (+ `skip_cond` merge logic) |
| Conditional rescale threshold τ=8 | `threshold = 8.0f / scale` in `compute_p` |
| Warp OR decision | **Both Vec subblocks must set skip=1** |
| Skip-status via registers/TMEM | **SS buffer slots indexed by `tile_id % 8`** |

### 6.3 Design trade-offs

| Aspect | GPU FA4 | A5 FA4 |
|--------|---------|--------|
| Control latency | Low (in-CTA shared mem / TMEM) | Higher (cross-core SS buf + FFTS) |
| Divergence handling | Warp-uniform branches | Subblock AND + cube-side state machine |
| Skip rescale benefit | ~10× fewer rescale ops (FA4 paper) | Same algorithm; cube can skip GU sync work on skip tiles |
| Fusion depth | Single megakernel CTA | Split binary (`__DAV_CUBE__` / `__DAV_VEC__`) fused by flags |

**Takeaway:** Both platforms implement the **same numerical idea** (conditional rescale with deferred merge + final normalize), but GPU FA4 uses **in-CTA warp roles** while A5 uses **inter-core FIFO + tile-indexed SS control** because Cube and Vector are distinct processors.

---

## 7. Tile-Level Dynamic Sparse Patterns (Beyond FA4 Rescale)

FA4 conditional rescale is one instance of a broader pattern:

> **Vector/SIMT computes a per-tile predicate → predicate controls Cube/TensorCore work on the next stage.**

A critical second axis is **control coupling** — how many tiles ahead the skip decision can be produced, and what communication path carries it to the Cube:

| Coupling regime | Timing of decision | Communication path | Stall risk |
|---|---|---|---|
| **Tight** | Same tile QK pass (predicate ready within preload window) | SS-buffer / FFTS flag (intra-die, ~cycle-latency) | High — reduce latency eats directly into preload margin |
| **Decoupled** | Separate pre-pass, decision buffered before kernel starts | Index table in global/L2 memory | None — bandwidth-bound not latency-bound |
| **Coarse dispatch** | Once per layer, before GEMM dispatch | All-to-all network (DeepEP) or host launch | Comm-bound, not tile-level |

This coupling regime determines which predicates can be fused into a streaming tile kernel vs. which must be separated into a pre-pass.

---

### 7.1 BLASST — Block Attention Sparsity via Softmax Thresholding

**Reference:** [BLASST (arXiv:2512.12087)](https://arxiv.org/html/2512.12087) · [NVIDIA TRT-LLM Skip Softmax](https://developer.nvidia.com/blog/accelerating-long-context-inference-with-skip-softmax-in-nvidia-tensorrt-llm/) · [TRT-LLM Sparse Attention blog](https://nvidia.github.io/TensorRT-LLM/latest/blogs/tech_blog/blog17_Sparse_Attention_in_TensorRT-LLM.html)

- **Predicate:** local block max vs running global max — `exp(m_local − m_global) < λ`. Uses the same FlashAttention online statistics; **zero extra pre-pass**.
- **If skip:** no exp, no V load, **no P@V MMA** — stronger than FA4 rescale skip which only elides GU multiply.
- **Control coupling: Tight.** Predicate produced by Vector `TROWMAX` on tile N's own QK scores, within the same QK→P→PV pipeline. On A5, the CVCV preload depth (`qkPreload=4`, FIFO depth=8) provides exactly 4 tiles of lookahead as margin. **Any increase in reduce latency eats directly into that margin and will stall the Cube.**
- **Communication path:** SS-buffer / FFTS flag — intra-die, cycle-level latency.
- **Predicate constraint:** Must remain a simple scalar compare (`TROWMAX` → threshold). Cannot use learned indexers in tight-coupling mode.

**Contrast with A5 `skip_rescale`:** FA4 rescale skip still runs PV; it only elides the O rescale multiply. BLASST skips the entire cube MMA.

---

### 7.2 BLaST — Block-Sparse Weight GEMM (Static / Offline)

**Reference:** [BLaST (arXiv:2507.03117)](https://arxiv.org/html/2507.03117) · [GitHub spcl/blast](https://github.com/spcl/blast)

- Sparsity structure is fixed at compile/load time (BCSC format, weight matrix).
- Launch grid derived from nonzero blocks — **bottom-up 2D parallelism**.
- Each warp/core owns one output tile; tensor cores only touch existing blocks.
- **Control coupling: None (offline/static).** No runtime predicate computation. No communication path needed in the hot path. The "decision" is the grid shape itself, resolved before kernel launch.

**Key distinction from BLASST:** BLaST requires no runtime vector→cube communication; BLASST must produce a fresh predicate for every tile at runtime via the SS-buffer.

---

### 7.3 DeepSeek V4 Mega-MoE — Two Distinct Dynamic Control Mechanisms

**References:** [DeepSeek V4 tech report (HF PDF)](https://huggingface.co/deepseek-ai/DeepSeek-V4-Pro/blob/main/DeepSeek_V4.pdf) · [DSA paper (arXiv:2512.02556)](https://arxiv.org/abs/2512.02556) · [vLLM V4 blog](https://vllm.ai/blog/deepseek-v4) · [DeepEP (GitHub)](https://github.com/deepseek-ai/DeepEP)

DeepSeek V4-Pro (1.6T total / 49B active, 1M context) uses two structurally different dynamic block-level control mechanisms — one for attention, one for FFN:

#### 7.3.1 DSA (DeepSeek Sparse Attention) — Decoupled Indexer Pre-pass

- Every `m` tokens are compressed into one KV entry (CSA / c4a compression). At 1M context → ~250K compressed KV entries.
- A **Lightning Indexer** (learned MLP) scores each query against all compressed KV blocks and emits a **top-k selected block list** — this runs as a **separate pre-pass kernel**, not fused with the MMA kernel.
- During attention, only the top-k selected KV blocks are loaded and computed; all others are skipped dynamically.
- **Control coupling: Decoupled.** The block selection list is produced and buffered entirely before the attention MMA fires. The Cube never waits for a per-tile predicate mid-flight. Communication cost is bandwidth-bound (reading the index table from L2/HBM), not latency-critical.
- **Structurally similar to BLASST but different coupling:** both use "score → skip non-selected KV block MMA". Key difference: DSA uses a learned indexer (accuracy-optimized, heavier compute) instead of a pure softmax statistic (latency-optimized, scalar compare). The decoupled pre-pass is *required precisely because* the Lightning Indexer is too expensive for tight-coupled mode.

#### 7.3.2 MoE Routing — Coarse-Grained Token Dispatch

- Router softmax → top-k expert indices per token → only selected expert GEMMs execute.
- V4 uses auxiliary-loss-free load balancing with Sqrt(Softplus) affinity scoring; early layers use hash-routed MoE replacing dense FFN.
- **Control coupling: Coarse dispatch.** Router runs once per layer; tokens dispatched via DeepEP all-to-all to selected experts. Hard sequential barrier but not a within-kernel tile-level dependency. Latency dominated by cross-node communication, not router computation.
- Expert GEMMs are dense once dispatched — no per-tile predicate. Sparsity operates at the token→expert assignment level.

#### 7.3.3 Does V4 MoE need additional block-level dynamic skip at runtime?

Within a single device: **No new block-level skip mechanism beyond top-k routing.** Expert selection is resolved before GEMM dispatch; once a token is assigned, the GEMM runs fully.

The DSA Lightning Indexer *is* a block-level runtime skip — but it lives in the **attention path**, not MoE. The two mechanisms are orthogonal:
- Attention: DSA block-level skip via decoupled pre-pass
- FFN: MoE top-k expert dispatch via coarse per-layer barrier

**Future TBD:** If a future architecture needs both learned indexer accuracy *and* per-tile dynamic correction (speculative sparse attention), that combination breaks both existing regimes and would require a new low-latency feedback path not present in current A5 hardware.

---

### 7.4 Other Related Algorithms (TBD)

| Algorithm | Sparsity source | Coupling regime | Notes |
|---|---|---|---|
| Sliding Window Attention (SWA) | Static local window + selected global tokens | Structural + small dynamic global set | Partial MMA + predicated load; static part maps to BLaST-style, dynamic global set to BLASST-style |
| NSA (Native Sparse Attention) | Learned block selection via token compression | Decoupled pre-pass (similar to DSA) | Different compression strategy; same pre-pass kernel pattern |
| MLA + DSA (V4 combined) | Compressed KV → sparse-select | Layered: compress then sparse-select (two pre-passes) | Pipeline ordering on A5 TBD |
| Speculative Sparse Attention | Approximate index + per-tile correction | Mixed tight + decoupled — new HW feedback path needed | Not feasible on current A5 CVCV pipeline |
| Conditional expert skip (beyond top-k) | Activation norm < threshold | Tight SIMT→Cube at FFN level | Maps to FA4 skip_rescale pattern at GEMM layer |

---

### 7.5 Pattern Summary Table

| Workload | Predicate source | Dynamic? | **Control coupling** | **Comm mechanism** | Cube control | Granularity | Stall risk |
|---|---|---|---|---|---|---|---|
| FA4 rescale skip | `emax` delta (softmax stats) | Runtime | **Tight** | SS-buffer / FFTS flag | Skip GU rescale multiply only | Per S1 tile | Moderate (GU not on Cube crit-path) |
| BLASST | Block-max vs global-max (TROWMAX) | Runtime | **Tight** | SS-buffer / FFTS flag | Skip P@V MMA entirely | Per KV block | **High** — reduce latency directly eats preload margin |
| BLaST | BCSC nonzero map | Offline | **None** | Grid shape at launch | Skip weight block MMA | Static per layer | None |
| DS-V4 DSA | Lightning Indexer top-k (learned MLP) | Runtime | **Decoupled** | Index table in L2/HBM | Skip KV block MMA | Per query × KV block group | None (bandwidth-bound pre-pass) |
| MoE top-k (standard) | Router softmax top-k | Runtime | **Coarse dispatch** | All-to-all (DeepEP) / host | Expert GEMM dispatch | Per token/layer | Comm-bound, not tile-level |
| DS-V4 MoE | Router + aux-free LB, Sqrt(Softplus) | Runtime | **Coarse dispatch** | All-to-all (DeepEP) | Expert GEMM dispatch | Per token/layer | Comm-bound |
| Causal FA | `s1_index > s0_index` | Structural | **None** | Grid / loop index | Skip QK/PV tile | Structural | None |

**Design rule:** tight-coupling predicates must be the cheapest possible vector op (scalar threshold compare). Any predicate too expensive for tight coupling **must** be restructured as a decoupled pre-pass — as DSA's Lightning Indexer exemplifies.


## 8. Configuration Checklist

| Knob | Location | Notes |
|------|----------|-------|
| `SKIP_RESCALE=ON` | CMake | Sets `skip_rescale=1`; **requires `FIFO_MODE=1`** |
| `FIFO_MODE=1` | CMake | ALL_UB path; skip-status + pend PV path validated here |
| `kFaQkPreload` | `fa_performance_kernel.h` | Must be ≤ `pMatTNBuffers`; drives pipeline lag vs skip FIFO |
| `kFaCvFifoSize` | header | Skip-status ring depth (= 8) |
| `threshold = 8/scale` | softmax macro | FA4 τ=8 in scaled space |
| `MARK_STAMP` | compile | Stage timestamps for pipeline visualization scripts |

Debug / visualization:

- `scripts/pipeline_log_analysis.py` — ISA trace → stage timeline, tile dependencies
- `scripts/pipeline_schedule_gen.py` — schedule SVG generation

---

## 9. References

### FA4 (algorithm + GPU kernel)

1. Tri Dao et al., **FlashAttention-4: Algorithm and Kernel Pipelining Co-Design for Asymmetric Hardware Scaling**, 2026. [arXiv:2603.05451](https://arxiv.org/html/2603.05451)
2. Tri Dao blog: [FlashAttention-4](https://tridao.me/blog/2026/flash4/)
3. Lambda AI summary: [FA4 on Blackwell](https://lambda.ai/blog/flashattention-4-gives-the-nvidia-blackwell-platform-its-most-optimized-attention-kernel-yet)
4. Modal reverse-engineering: [We reverse-engineered Flash Attention 4](https://modal.com/blog/reverse-engineer-flash-attention-4)
5. DeepWiki: [SM100 Warp Specialization](https://deepwiki.com/Dao-AILab/flash-attention/4.4-sm100-warp-specialization)
6. 中文社区分析（与上述内容同源）: [知乎 FA4 文章](https://zhuanlan.zhihu.com/p/201158236236286416)

### Dynamic block sparsity in attention

7. **BLASST** — BLocked Attention Sparsity via Softmax Thresholding. [arXiv:2512.12087](https://arxiv.org/html/2512.12087)
8. NVIDIA TensorRT-LLM: [Skip Softmax / Sparse Attention](https://nvidia.github.io/TensorRT-LLM/latest/blogs/tech_blog/blog17_Sparse_Attention_in_TensorRT-LLM.html)
9. NVIDIA DevBlog: [Accelerating Long-Context Inference with Skip Softmax](https://developer.nvidia.com/blog/accelerating-long-context-inference-with-skip-softmax-in-nvidia-tensorrt-llm/)

### Block-sparse GEMM / transformers

10. **BLaST** — Block and Sparse Transformers. [arXiv:2507.03117](https://arxiv.org/html/2507.03117), [GitHub spcl/blast](https://github.com/spcl/blast)

### DeepSeek V4 architecture

13. DeepSeek-AI, **DeepSeek-V4 Technical Report**, April 2026. [Hugging Face PDF](https://huggingface.co/deepseek-ai/DeepSeek-V4-Pro/blob/main/DeepSeek_V4.pdf)
14. **DeepSeek Sparse Attention (DSA)**. [arXiv:2512.02556](https://arxiv.org/abs/2512.02556)
15. vLLM team: [DeepSeek V4 in vLLM — Efficient Long-context Attention](https://vllm.ai/blog/deepseek-v4)
16. **DeepEP** — expert-parallelism communication library. [GitHub deepseek-ai/DeepEP](https://github.com/deepseek-ai/DeepEP)

### MoE routing and fusion

17. **FlashMoE** — Fast Distributed MoE in a Single Kernel. [arXiv:2506.04667](https://arxiv.org/html/2506.04667), [project page](https://flash-moe.github.io/)
18. Triton MoE dispatch design notes: [moe_dispatch.md](https://github.com/bassrehab/triton-kernels/blob/main/docs/moe_dispatch.md)

### Ascend / CANN context

19. Huawei CANN PTO ISA kernels in this directory (`fa_performance_dn_kernel.cpp`, macros under `pto_macro_fa_dn_*.hpp`)
20. `TSyncCVID.hpp` — cross-core CV comm slot mapping for multi-die A5 launches

---

## 10. Glossary

| Term | Definition |
|------|------------|
| `tile_id` | Index of S1 tile along sequence (size `Tile_S1`, default 256) |
| `sub_tile_id` | Subdivision within tile for Cube_S1=128 matmul atoms |
| `emax` / `exp_max` | `exp(m_previous − m_new)` rescale factor for GU |
| `skip_status` | Per-tile flag in SS buffer: 1 = skip rescale, 0 = rescale |
| `pvAccPendTile` | Deferred PV accumulator across consecutive skip tiles |
| `CVCV` | Full QK→P→PV→GU pipeline for a tile |
| `CVC` | Skip GU for tile (`curr_skip`), cube may still accumulate PV to pending |
| FFTS | Flag-based fine-grained sync between CV stages on Ascend |
