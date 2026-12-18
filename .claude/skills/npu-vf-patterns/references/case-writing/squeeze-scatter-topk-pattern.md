# Squeeze-Scatter TopK Pattern (VSQZ NO_STORED + VSCATTER)

A general stream-compaction pattern that writes the matching indices of a predicate
into a **bounded, per-row output buffer**, using `vsqz` (no store hint) chained with
`vscatter` and a running per-lane output-offset vector.

> **Prerequisites**:
> - [Squeeze Patterns](squeeze-patterns.md) — VSQZ semantics, STORE vs NO_STORED
> - [Compare & Select Patterns](compare-select-patterns.md) — vcmps_eq/lt
> - [Index Generation Patterns](index-generation-patterns.md) — vci INC_ORDER
> - [Broadcast & Duplicate Patterns](broadcast-duplicate-patterns.md) — vdup POS_LOWEST
> - [Reduce Patterns](reduce-patterns.md) — vcadd
> - [Architecture: A5 Core](../architecture/a5-core.md) — GSU (scatter) sub-unit

---

## 1. When to Use

The classic VSQZ → VSTUR/VSTUS pipeline (see [Squeeze Patterns](squeeze-patterns.md))
performs **unbounded sequential** stream compaction: outputs are written contiguously
and the destination buffer grows by exactly the number of matched elements.

This new pattern is preferred when:

| Requirement | Reason |
|-------------|--------|
| Output must fit in a **fixed K-sized slot** per row (topk, beam-search) | VSTUR can over-run if matches exceed K |
| Multiple rows share one running output counter | Easier to manage a vector offset than per-row SPR_AR bookkeeping |
| You need **explicit bound checking** against K | Per-lane vcmps_lt is natural with vector offsets |
| You want **branch-free** termination when K is reached | Predicate disables overflow lanes, no scalar early-exit needed |

Concretely used in `TGather_b16_eq` for the `TopK` family of cases (e.g. `case5_s16_topk`
which selects up to K=32 matching indices per row).

---

## 2. The Pattern

### Inputs
- `src[row][col]` — input data of type T (b8/b16/b32)
- `k_scalar[row]`  — per-row scalar value to match against
- `dst[row][K]`    — bounded output array (K matches per row)
- `dst` and `idx` are b32 (uint32_t / int32_t)

### Goal (golden)
```python
for i in range(rows):
    k = 0
    for j in range(cols):
        idx = i * cols + j           # global flat index
        if src[i, j] == k_scalar[i] and k < K:
            dst[i, k] = idx
            k += 1
```

### Vector kernel (one row, one VL of b16 → b32 unpacked)

```cpp
__VEC_SCOPE__ {
    vector_bool preg_b32_all = pset_b32(PAT_ALL);

    // Constants
    vector_u32 v_one;
    vbr(v_one, (uint32_t)1);              // [1, 1, ..., 1]

    vector_s32 v_step_vl;
    vbr(v_step_vl, 0x40);                 // 64 (elements per b32 VL)

    // Running global flat-index counter (continuous across blocks AND rows)
    vector_s32 v_in_idx;
    vci(v_in_idx, (int32_t)offset, INC_ORDER);   // [offset, offset+1, ..., offset+63]

    for (uint16_t i = 0; i < rows; ++i) {
        uint32_t k_u32 = (uint32_t)k_scalar[i];

        // Per-row reset: lane k starts at output position k. After we advance every
        // lane by N each block, the t-th matched lane writes to dst_row[base + t].
        vector_s32 v_out_pos;
        vci(v_out_pos, 0, INC_ORDER);

        // sreg is consumed (decremented) by CreatePredicate via PLT_B*'s POST_UPDATE.
        // No manual remaining-count bookkeeping inside the loop.
        uint32_t sreg = cols;

        for (uint16_t j = 0; j < repeats; ++j) {
            vector_bool p_valid = CreatePredicate<uint32_t>(sreg);   // auto-decrements sreg by 64

            vector_u16 score;
            vlds(score, src + i * stride, j * 64, UNPK_B16);

            vector_bool p_eq;
            vcmps_eq(p_eq, (vector_u32)score, k_u32, p_valid);

            vector_u32 v_sqz_idx, v_sqz_one;
            vsqz(v_sqz_idx, (vector_u32 &)v_in_idx, p_eq, MODE_NO_STORED);
            vsqz(v_sqz_one, v_one, p_eq, MODE_NO_STORED);

            vector_bool p_sqz;
            vcmps_eq(p_sqz, v_sqz_one, (uint32_t)1, preg_b32_all);   // first-N-lanes mask

            vector_bool p_bnd;
            vcmps_lt(p_bnd, (vector_u32 &)v_out_pos, (uint32_t)K, p_sqz);  // clamp to K

            vscatter(v_sqz_idx, dst + i * K, (vector_u32 &)v_out_pos, p_bnd);

            vector_u32 v_n, v_n_brc;
            vcadd(v_n, v_sqz_one, preg_b32_all, MODE_ZEROING);                 // lane 0 = N
            vdup(v_n_brc, v_n, preg_b32_all, POS_LOWEST, MODE_ZEROING);        // all = N

            vadd(v_out_pos, v_out_pos, (vector_s32 &)v_n_brc, preg_b32_all, MODE_ZEROING);
            vadd(v_in_idx,  v_in_idx,  v_step_vl,             preg_b32_all, MODE_ZEROING);
        }
    }
}
```

---

## 3. Correctness Proof

Let p_eq have N ones at positions $l_0 < l_1 < \dots < l_{N-1}$ within a VL, and let
$I_t = \text{v\_in\_idx}[l_t]$ be the matched flat indices in ascending input order.

After the two `vsqz(..., MODE_NO_STORED)` calls:
$$
\text{v\_sqz\_idx} = [I_0, I_1, \dots, I_{N-1}, 0, 0, \dots]
$$
$$
\text{v\_sqz\_one} = [1, 1, \dots, 1, 0, 0, \dots] \quad (\text{first } N \text{ lanes}=1)
$$

Then $p_{\text{sqz}} = (\text{v\_sqz\_one} == 1)$ is exactly the first-$N$-lanes mask.

Let `base = v_out_pos[0]` upon entering the iteration. Since `v_out_pos` was set via
`vci(INC_ORDER)` and only ever advanced by a broadcast of the previous match count:
$$
\text{v\_out\_pos}[k] = \text{base} + k \quad \forall k \in [0, 64)
$$

With $p_{\text{bnd}} = p_{\text{sqz}} \wedge (\text{v\_out\_pos} < K)$, `vscatter` writes:
$$
\text{dst\_row}[\text{base} + t] = I_t \quad \forall t \in [0,\ \min(N,\ K - \text{base}))
$$

The `vcadd(v_sqz_one)` sums first-$N$ ones to lane 0, giving $N$. `vdup POS_LOWEST`
broadcasts $N$, and `vadd` shifts every lane by $N$, so the new `v_out_pos[k] = (base+N) + k`.

By induction over VL blocks within a row, after the row's $J$ blocks complete:
$$
\text{dst\_row}[k] = (k\text{-th matching global flat index})
\quad \forall k \in [0,\ \min(M, K))
$$
where $M$ is the row's total match count. This matches the golden semantics exactly. ∎

---

## 4. New Instruction Reference

These intrinsics combine in this pattern; details below.

### `vsqz(..., MODE_NO_STORED)`

Squeeze without queuing SQZN. Use this **whenever the squeezed register feeds another
vector op (not a streaming store)** — for example here both squeezes feed `vcmps_eq`,
`vscatter`, and `vcadd`, not a `vstur`/`vstus`.

```cpp
vsqz(v_dst, v_src, p_eq, MODE_NO_STORED);
```

**Critical difference from MODE_STORED**: no SQZN value is queued, so no later
`vstur`/`vstus` reads from this squeeze. You can have **arbitrarily many**
`MODE_NO_STORED` squeezes in a row with no ordering hazard.

| Mode | Queues SQZN? | Consumed by | Use case |
|------|:---:|---|---|
| `MODE_STORED` | yes | a following `vstur` / `vstus` | Stream compaction with sequential unaligned store |
| `MODE_NO_STORED` | no | (none — value lives only in register) | Feed-forward to `vcmp`, `vscatter`, `vcadd`, etc. |

### `vcadd(dst, src, mask, MODE_ZEROING)` — Count via Sum

When `src` is the squeezed-ones vector `[1, 1, ..., 1, 0, 0, ...]`, `vcadd` produces
$N$ (the popcount of the predicate) in **lane 0** with zero everywhere else (in
ZEROING mode). This is the cheapest way to extract popcount of a vector predicate
when you already have the squeezed-ones vector lying around.

- **Sub-unit**: SLIDE (EXQ0 only), so does not dual-issue with `vsqz`
- **Throughput**: same as VSQZ (~5 cycles), latency ~15 cycles

### `vdup(dst, src, mask, POS_LOWEST, MODE_ZEROING)` — Broadcast Lane 0

Replicates `src[0]` across all lanes of `dst`. After `vcadd`, lane 0 holds $N$;
`vdup POS_LOWEST` produces `[N, N, ..., N]` so a subsequent `vadd` advances every
lane of the output-offset vector by the same amount.

### `vscatter(data, base, idx, mask)` — Indexed Store

For each active lane $k$, executes `base[idx[k]] = data[k]`. Indices are in
**element units** (`base` is typed pointer). Used here to write matched indices to
arbitrary positions in the destination row, controlled by the running
`v_out_pos` vector and the bound-check predicate.

- **Sub-unit**: GSU (gather/scatter unit), routed via SHQ. See [a5-core.md](../architecture/a5-core.md#L157)
- Same lane-width rules as VGATHER2 (b8 needs b16 indices; b16 ↔ b16 idx; b32 ↔ b32 idx)

---

## 5. Pros, Cons, and Tradeoff Analysis

### 5.1 Comparison table

| Aspect | VSQZ STORED + VSTUR (legacy) | VSQZ NO_STORED + VSCATTER (this pattern) |
|--------|------------------------------|------------------------------------------|
| Output growth | Implicit, via SQZN-driven VSTUR post-increment | Explicit, via `v_out_pos` vector |
| K-bounding (overflow safety) | External — caller must guarantee $M_i \leq K$ | Built in via `vcmps_lt(v_out_pos < K)` |
| Per-row reset cost | `sprclr SPR_AR; sprsts SPR_AR, ptr` (scalar fence) | One `vci(v_out_pos, 0, INC_ORDER)` |
| Scalar pipe usage | High — every row touches SPR_AR | Zero — pure VEC + SLIDE + GSU |
| VSQZ-VSTUR ordering hazard | Yes (must pair STORED → store) | None (NO_STORED is local to register) |
| Static instr / VL block | ~5 (vlds, vcmp, vsqz, vstur, vadd) | ~10 (incl. two vsqz, vcadd, vdup, vscatter) |
| Critical-path pipes | LSU↔VEC | LSU + VEC + **SLIDE** (vcadd→vdup→vadd) + **GSU** (vscatter) |
| Output alignment | Unaligned store + `vstas` flush | Element-aligned (vscatter writes element-units) |
| Tail predicate | Same `CreatePredicate` auto-decrement | Same `CreatePredicate` auto-decrement |
| Numerical stability | Bit-exact (no float ops on payload) | Bit-exact (no float ops on payload) |
| Generality across {b8, b16, b32} | Locked to b32 indices, b16 scalar pointer in SPR_AR | Same kernel shape works for all widths by swapping load mode |
| Generality across {EQ, GT, LT, NE…} | Trivial swap | Trivial swap |

### 5.2 Is it more generic?

**Yes, substantially.** Three axes of genericity:

1. **Type width.** The legacy impl bakes the b32-index/SPR_AR-pointer assumption into
   the row-reset code. The vscatter variant only depends on the predicate type and
   the scatter element width, so going from b16-source to b8- or b32-source is a
   pure type swap (`UNPK_B16` → `UNPK_B8` / `NORM`).
2. **Comparator.** Swapping `vcmps_eq` → `vcmps_gt`/`vcmps_lt`/`vcmps_ne` immediately
   gives topk-by-threshold flavors with no other changes.
3. **Bound semantics.** Because `v_out_pos < K` is a vector predicate, you can
   replace the constant `K` with a per-row tile-loaded vector to support
   **variable-K-per-row** topk — something the legacy SPR_AR pattern cannot do
   without an extra scalar branch.

### 5.3 Is it more efficient?

**Not in raw cycles per block — it's slightly slower** (≈2× the static op count and
one extra SLIDE-pipe round-trip on the critical path). But:

- **Per-row overhead is lower.** Eliminating the `sprclr`/`sprsts` pair per row
  saves a scalar fence that often serializes against unrelated address arithmetic.
- **Better issue mix.** Spreading work across LSU + VEC + SLIDE + GSU means more
  hiding opportunities behind unrelated kernel work (e.g. a fused load on LSU or
  scalar address math). The legacy impl bottlenecks the SPR file.
- **No SQZN queue pressure.** `MODE_STORED` reserves an SQZN slot that the
  following VSTUR must drain; this creates a hard ordering edge across iterations.
  `MODE_NO_STORED` is purely register-to-register, so the compiler/scheduler is
  free to reorder iterations.

**Net**: per-VL latency is slightly worse, per-row throughput tends to be similar
or slightly better depending on schedule. For very dense matches (high $N$ per
block) the legacy impl wins; for sparse matches (the common topk case) the two
are within noise.

### 5.4 Is it more numerically stable?

**Identical.** Neither impl performs any FP arithmetic on the payload — both only
do bit-pattern equality between b16 source elements and the b16 scalar key. The
golden in `gen_data.py` is also bit-pattern based for EQ mode (which is why it
matches even for NaN-valued k_scalar). There is no rounding, no denorm flushing,
no order-dependent accumulation in either version.

### 5.5 Is it easier for the hardware?

**Mixed — depends on what "easier" means.**

- **Easier on the SPR file.** No SPR_AR reservation, no clear/restore protocol
  around row boundaries. The SPR file is a precious scalar resource shared with
  AGU/address arithmetic, so freeing it is generally a win.
- **Easier on the LSU.** Vscatter goes through GSU/SHQ rather than LSU+POST_UPDATE.
  If your surrounding kernel is LSU-bound (typical for IO-bound passes), moving
  the writeback off the LSU helps.
- **Harder on the SLIDE pipe.** `vcadd` and `vdup POS_LOWEST` both go to
  SLIDE/EXQ0; you cannot dual-issue them and they form a hard latency chain with
  the following `vadd`. If your kernel already uses SLIDE heavily, this is a
  contention hotspot.
- **Harder on the GSU.** Vscatter is a GSU op with a per-lane address-resolution
  step. Throughput is lower than a contiguous VSTUR. For dense, sequential
  outputs the legacy impl is genuinely cheaper.

### 5.6 When NOT to use this pattern

- **Unbounded compaction** (output is allowed to grow to match count) — VSQZ +
  VSTUR is simpler, has fewer ops, and produces contiguous output.
- **Dense matches** (most lanes hit) — vscatter is wasted; VSTUR is faster.
- **Low-K corner case** (e.g. K=1) — a scalar early-exit on the first match is
  cheaper than maintaining a full vector offset.
- **SLIDE-pipe-bound kernels** — the vcadd/vdup chain on the critical path may
  make this the new bottleneck.

---

## 6. Generalization

The pattern applies whenever you need to write **the first up-to-K elements that
satisfy a predicate** into a fixed-size output slot, per group/row. Replace the
EQ with any other compare (`vcmps_gt`, `vcmps_lt`, etc.) to support TopK-by-threshold
flavors. The b16 → b32 unpacked-load step is replaced by:

- **b32 input**: `vlds(... NORM)`, `elementsPerRepeat = 64`
- **b8 input**: `vlds(... UNPK_B8)` (note 16-bit indices instead of 32-bit, and
  use `vector_u16` for the index path)

The shape of `v_out_pos`, the per-lane offset advance via vcadd+vdup, and the
bound-check pattern remain unchanged.

---

## 7. Pitfalls and Tips

1. **`v_in_idx` is global, not per-row.** It increments by 64 per VL block across
   row boundaries. This matches golden's `idx = i * cols + j` (a flat-row-major
   counter) only when **cols is a multiple of 64** so blocks don't span rows. If
   cols is not a multiple of 64, reset `v_in_idx` at the start of each row via
   `vci(v_in_idx, (int32_t)(i * cols + offset), INC_ORDER)`.

2. **Always reset `v_out_pos` per row.** Forgetting this causes row $i$'s outputs to
   land at positions starting at row $i-1$'s tail — silent corruption.

3. **The bound check predicate sees ALL 64 lanes.** Use `p_sqz` as the input
   predicate to `vcmps_lt` so it only checks the first $N$ lanes; otherwise lanes
   $\geq N$ may pass the bound check (their `v_out_pos` is base+lane, which is
   still < K early on) and a stale scatter could fire if `v_sqz_idx[lane>=N]`
   is not zero-fill (it is, per VSQZ spec — but rely on `p_sqz` explicitly).

4. **`vcadd` is SLIDE/EXQ0.** It cannot dual-issue with the two `vsqz` ops. Plan
   interleaving with ADD-class ops (`vadd`, `vmul`) to hide the pipeline cost.

5. **vscatter does not protect against collisions.** If two active lanes write to
   the same `idx[k]`, the result is undefined. In this pattern, `v_out_pos` is
   strictly increasing per lane and across blocks, so no collision occurs.

6. **Do NOT manually track `remainingCols`.** `CreatePredicate<T>(sreg)` is implemented
   on top of `plt_b*` with `POST_UPDATE`, which **decrements `sreg` by VL/sizeof(T)**
   on every call (see [common.hpp](../../pto-isa/include/pto/npu/a5/common.hpp) and
   [ub-predicate-debugging.md](../debugging/ub-predicate-debugging.md#L87)). The
   correct idiom is:
   ```cpp
   uint32_t sreg = srcValidCol;          // initialize once
   for (j = 0; j < repeatTimes; ++j) {
       vector_bool p = CreatePredicate<uint32_t>(sreg);   // sreg auto-decrements
       ...                                                // no `sreg -= count;`
   }
   ```
   Writing `CreatePredicate<T>(srcValidCol)` directly (without a local variable)
   is also wrong: `srcValidCol` is an `unsigned` parameter, the reference binding
   will still mutate it, but reusing the same call with the same expression gives
   the impression of idempotency. **Always introduce a local sreg.**

---

## 8. Production Use

- [TGather.hpp `TGather_b16_eq`](../../pto-isa/include/pto/npu/a5/TGather.hpp) — TopK by EQ for b16 inputs (case5_s16_topk).
- The same pattern can be applied to `TGather_b16_gt`, `TGather_half_eq` etc. by
  swapping the predicate-generation step.

---

## Related Documents

→ [Squeeze Patterns](squeeze-patterns.md) — fundamentals of VSQZ
→ [Compare & Select Patterns](compare-select-patterns.md) — predicate creation
→ [Broadcast & Duplicate Patterns](broadcast-duplicate-patterns.md) — vdup POS_LOWEST
→ [Index Generation Patterns](index-generation-patterns.md) — vci INC_ORDER
→ [Reduce Patterns](reduce-patterns.md) — vcadd as popcount-of-predicate
→ [Architecture: A5 Core](../architecture/a5-core.md) — GSU/SHQ for scatter
