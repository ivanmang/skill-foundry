# POST_UPDATE and VF Fusion Tradeoffs

`POST_UPDATE` auto-increments pointers on loads and stores, eliminating manual offset
calculation. It is far more efficient than scalar address arithmetic in the loop body,
but it **prevents the PTO compiler from automatically fusing VFs**. Understanding this
tradeoff is critical for writing high-performance fused kernels.

> **Architecture**: A5 (NPU_ARCH 3101, Ascend910_9599)

---

## 1. POST_UPDATE Mechanics

### Signature Pattern

Every load and store instruction has a `POST_UPDATE` variant where the base pointer is
passed by reference and auto-incremented:

```cpp
// Without POST_UPDATE (explicit offset)
vlds(v_data, src_ptr, i * cols, NORM);            // src_ptr unchanged

// With POST_UPDATE (auto-increment)
vlds(v_data, src_ptr, cols, NORM, POST_UPDATE);   // src_ptr += cols after load
```

### Instructions Supporting POST_UPDATE

| Category | Instructions |
|----------|-------------|
| **Loads** | `vlds`, `vldi` (single + dual-dest), `vsldb` |
| **Stores** | `vsts`, `vsti`, `vsstb` |
| **Unaligned** | `vstus`, `vstui`, `vstas`, `vstai`, `vldus`, `vldui` |
| **Predicates** | `plt_b8/b16/b32` (decrements scalar counter) |
| **Pred Load/Store** | `plds`, `pldi`, `psts`, `psti` |
| **Special** | `sprsti`, `sprsts` |

### The Pointer Reset Pattern

Because `POST_UPDATE` modifies the pointer, you must save and restore it when the same
buffer is accessed in multiple passes:

```cpp
__ubuf__ float *src_ub = (__ubuf__ float *)(srcOff);
__ubuf__ float *src_backup = src_ub;  // SAVE before POST_UPDATE loop

// Phase 1: row-max reduction
for (...) {
    vlds(v_even, v_odd, src_ub, cols, DINTLV_B32, POST_UPDATE);
    // src_ub advances each iteration
    // ...
}

// Phase 2: exp + sum — need to re-read same data
src_ub = src_backup;  // RESET pointer
for (...) {
    vlds(v0, v1, src_ub, cols, DINTLV_B32, POST_UPDATE);
    // ...
}
```

→ Real usage: `exu_softmax_bench_kernel.cpp` — `src_bkup`, `max_bkup`, `sum_bkup` saved
  before phase 1, restored before phase 2.

---

## 2. Why POST_UPDATE Is More Efficient

### Without POST_UPDATE: Scalar Address Overhead

```cpp
for (uint16_t i = 0; i < rows; ++i) {
    for (uint16_t j = 0; j < colVLs; ++j) {
        vlds(v, src, i * rowStride + j * VL_elems, NORM);  // offset = scalar mul + add
        // ... compute ...
        vsts(v, dst, i * dstStride + j * VL_elems, NORM_B32, preg);
    }
}
```

Each iteration requires **scalar multiply + add** for the offset. The scalar unit (SU)
handles these, but it competes for issue ports with loop control and predicate operations.

### With POST_UPDATE: Zero Scalar Address Overhead

```cpp
for (uint16_t i = 0; i < rows; ++i) {
    vlds(v, src_ptr, VL_elems, NORM, POST_UPDATE);  // offset is the stride
    // ... compute ...
    vsts(v, dst_ptr, VL_elems, NORM_B32, preg, POST_UPDATE);
}
```

The stride is encoded in the instruction — **no scalar instructions needed** for address
calculation. The pointer auto-increments in the LSU pipeline.

### Measured Impact (from FA Softmax Fusion)

| Metric | Without POST_UPDATE (unfused tile macros) | With POST_UPDATE (fused) |
|--------|:-----------------------------------------:|:------------------------:|
| Scalar (SU) instructions | 4,730 | 568 |
| `idu_ports_stall.asu` cycles | 132 | 4 |
| Frontend stall (`fe_bound`) | 452 | 183 |

**88% reduction** in scalar instructions and **97% reduction** in scalar port contention.

---

## 3. The Fusion Tradeoff

### How PTO Compiler Fusion Works

The PTO compiler can automatically fuse multiple tile operations into a single VF when:
1. Operations have compatible data dependencies (producer→consumer chain)
2. Operations don't have side effects that require separate VF boundaries
3. The compiler can prove that register pressure stays within limits

When tile macros (TROWMAX, TEXP, TCVT, etc.) are separate, the compiler expands each
into its own VF, creating **5 VFs** for a full softmax. Each VF:
- Reads the entire tile from UB
- Computes
- Writes the entire tile back to UB

This means **5 full-tile passes** through UB for 5 operations.

### Why POST_UPDATE Prevents Auto-Fusion

When you use `POST_UPDATE` inside `__VEC_SCOPE__`:
- You take **manual control** of the instruction schedule
- The compiler cannot see across VF boundaries to determine fusion opportunities
- Each `__VEC_SCOPE__` becomes its own VF with explicit pointer management

But this is actually the **correct tradeoff** for complex fused kernels, because:
- You can fuse operations that the compiler cannot automatically fuse
- You control register allocation to keep intermediate results in registers
- You eliminate UB round-trips between operations
- You can schedule instructions across functional units for maximum IPC

### The Key Insight

| Approach | VF Count | UB Traffic | Scalar Overhead | Who Controls Fusion |
|----------|:--------:|:----------:|:---------------:|:-------------------:|
| Separate tile macros (no POST_UPDATE) | Many | High (N passes) | High | Compiler (limited) |
| Single `__VEC_SCOPE__` with POST_UPDATE | 1 | Low (1-2 passes) | Low | **You** (manual) |
| PTO auto-fused tile macros | Fewer | Medium | Medium | Compiler (when possible) |

For maximum performance, **write the fused kernel yourself** using `__VEC_SCOPE__` with
`POST_UPDATE`, keeping intermediate results in registers.

---

## 4. When to Use Each Approach

### Use Separate Tile Macros When:
- Prototyping or correctness-first development
- The operation is simple (single TADD/TMUL)
- Compiler fusion is sufficient (check VF count in logs)

### Use `__VEC_SCOPE__` with POST_UPDATE When:
- Writing a fused multi-op kernel (softmax, quantization, attention)
- Performance is critical and you need register-resident intermediates
- The compiler cannot auto-fuse your operation chain
- You need custom instruction interleaving across FUs

### Use Explicit Offsets (No POST_UPDATE) When:
- Random access patterns (not sequential)
- 2D iteration where inner and outer loop strides differ
- The data layout requires non-uniform access patterns

---

## 5. CRITICAL: Never Chain POST_UPDATE on the SAME Pointer in a Loop

> **One of the most damaging anti-patterns in fused vec code.** If you take only one
> lesson from this document, take this one.

### The Anti-Pattern (FORBIDDEN)

```cpp
__ubuf__ float *src_ptr = base;
__ubuf__ half  *dst_ptr = nz_base;

for (uint16_t r = 0; r < N; ++r) {
    vlds(v_x0, src_ptr, VL_elems, NORM, POST_UPDATE);   // src_ptr += VL_elems
    vlds(v_x1, src_ptr, VL_elems, NORM, POST_UPDATE);   // src_ptr += VL_elems (RAW on src_ptr!)
    vlds(v_x2, src_ptr, VL_elems, NORM, POST_UPDATE);   // RAW again
    vlds(v_x3, src_ptr, VL_elems, NORM, POST_UPDATE);   // RAW again
    // ... compute ...
    vsstb(v_pack0, dst_ptr, cfg, preg, POST_UPDATE);    // dst_ptr += stride
    vsstb(v_pack1, dst_ptr, cfg, preg, POST_UPDATE);    // RAW on dst_ptr!
    vsstb(v_pack2, dst_ptr, cfg, preg, POST_UPDATE);    // RAW
    vsstb(v_pack3, dst_ptr, cfg, preg, POST_UPDATE);    // RAW
}
```

### Why It Is Slow — the AGS RAW Chain

Every `POST_UPDATE` does **two** things at the Address Generation Stage (AGS):
1. **Read** the current value of the scalar pointer to compute the load/store address.
2. **Write back** `ptr += stride`.

When the *same* scalar pointer is consumed by N consecutive `vlds`/`vsstb` instructions
in a row, instruction *k* must wait for the AGS write-back of instruction *k − 1* before
it can compute its own address. This is a **scalar Read-After-Write hazard at the
AGS**, *not* on the vector pipe. The LSU may have free issue slots; the LNEXP/ADD/MUL
pipes may have free slots — none of it matters, because the scalar pointer is the
critical resource.

**Signature in PMU logs:**
- `c_cycle_idu_not_disp.vec_stall` rises (hundreds of cycles for a single fused VF).
- `idu_ports_stall.asu` (scalar Address Stalling Unit) rises.
- LSU busy% is *low* relative to expected throughput.
- The fused VF total ticks are stuck well above the LNEXP/LSU roofline.

This pattern poisoned the FA4-FP16 softmax iter 1 and iter 2 attempts — VF1 stuck at
716–729 cyc despite a ~256-cyc roofline — until the pointers were split.

### The Fix — One Independent Pointer Per Unrolled Lane

```cpp
// One pointer per unrolled row, each pre-offset by k × VL.
__ubuf__ float *src_p0 = base + 0 * VL_elems;
__ubuf__ float *src_p1 = base + 1 * VL_elems;
__ubuf__ float *src_p2 = base + 2 * VL_elems;
__ubuf__ float *src_p3 = base + 3 * VL_elems;

// And each advances by the FULL loop step (4 × VL_elems / iter), not 1 × VL.
for (...) {
    vlds(v_x0, src_p0, 4 * VL_elems, NORM, POST_UPDATE);
    vlds(v_x1, src_p1, 4 * VL_elems, NORM, POST_UPDATE);
    vlds(v_x2, src_p2, 4 * VL_elems, NORM, POST_UPDATE);
    vlds(v_x3, src_p3, 4 * VL_elems, NORM, POST_UPDATE);
    // ...
}
```

Now the AGS sees four **independent** scalar registers. The four `vlds` can issue
back-to-back without an inter-instruction scalar RAW chain. **Same** pattern applies
to the store side (`vsstb` etc.) — declare `dst_p0..dst_p3` and advance each by the
full iter stride.

### Rule of Thumb

| Unroll factor in the loop body | # independent pointers required |
|:--:|:--:|
| 1 (no unroll) | 1 |
| 2-row | 2 |
| 4-row | 4 |
| K-row | K |

**Each POST_UPDATE pointer should be touched exactly *once* per iter.** If you find
yourself writing two or more `POST_UPDATE`s on the same pointer in one iter, split
the pointer.

### A More Subtle Variant — Same Pointer, Different Stores

The exact same rule applies when *one of the chained instructions is a load and the
other is a store* on the same pointer — and to predicate-load/store pairs. The AGS
hazard is on the *scalar register*, not on the vector pipe family.

### Related Lessons

→ § 6 below for **static pregs** (companion lesson — never construct predicates inside
  the loop either).
→ § 7 below for **peeled-init** (so you do not waste an iter on `vbr` + dead `vadd`).
→ [vf-fusion-guide.md § Checklist Step A7 / Step 10](vf-fusion-guide.md) reflects this rule.
→ [load-dist-modes.md](load-dist-modes.md) — VL geometry per dist mode for sizing the
  per-pointer offset.

---

## 6. CRITICAL: Static Predicates — Build Them Once, Outside the Loop

`pset_b32(PAT_ALL)`, `pset_b16(PAT_ALL)`, and (where applicable) `plt_b*` should be
built **once** at the very top of `__VEC_SCOPE__` and then **referenced** inside
the loop. Constructing predicates inside the loop spends scalar/SLIDE cycles on
work that has a trivially loop-invariant result.

### Anti-pattern

```cpp
for (uint16_t r = 0; r < N; ++r) {
    vector_bool preg = pset_b32(PAT_ALL);   // wasted SLIDE cyc EVERY iter
    vlds(v, src, VL, NORM, POST_UPDATE);
    vadd(v_sum, v_sum, v, preg, MODE_ZEROING);
    ...
}
```

### Correct pattern

```cpp
__VEC_SCOPE__ {
    // Static pregs — built once, read-only thereafter.
    vector_bool preg_b32 = pset_b32(PAT_ALL);
    vector_bool preg_b16 = pset_b16(PAT_ALL);
    uint32_t sreg = (uint32_t)tile_M;
    vector_bool preg_part = plt_b16(sreg, POST_UPDATE);

    for (uint16_t r = 0; r < N; ++r) {
        vlds(v, src, VL, NORM, POST_UPDATE);
        vadd(v_sum, v_sum, v, preg_b32, MODE_ZEROING);
        ...
    }
}
```

`plt_b*` does require `POST_UPDATE`, but this is fine **because `sreg` is dead after
that single call** — there is no scalar RAW across iters.

---

## 7. CRITICAL: Peel Iter 0 Instead of vbr-Initialising Accumulators

`vbr(v, 0)` (vector-broadcast a scalar constant into a vreg) is a legitimate
instruction, but using it to **initialise a reduction accumulator** wastes both
the vbr cycle *and* the very first reduction step (`vmax(max, max, src)` with
`max = 0`, or `vadd(sum, sum, exp)` with `sum = 0`).

### Anti-pattern (the human-written baseline)

```cpp
vector_f32 max_a, max_b;
vbr(max_a, 0);                 // wasted cyc
vbr(max_b, 0);                 // wasted cyc

for (uint16_t i = 0; i < N; ++i) {
    vlds(s_a, p_a, stride, NORM, POST_UPDATE);
    vlds(s_b, p_b, stride, NORM, POST_UPDATE);
    vmax(max_a, max_a, s_a, preg);   // iter 0: max(0, s_a) — wasted compute
    vmax(max_b, max_b, s_b, preg);   // iter 0: same
}
```

For Phase 1 of the FA4-FP16 softmax with an 8-way unroll, this paid **16 cycles** of
overhead (8 vbr + 8 first-iter vmax against zero) and silently changed semantics for
any input with a negative entry (`max(0, x) ≠ x`).

### Correct pattern — peel iter 0

```cpp
vector_f32 max_a, max_b;

// Iter 0 PEELED — vlds writes the accumulator directly.  No vbr.
vlds(max_a, p_a, stride, NORM, POST_UPDATE);
vlds(max_b, p_b, stride, NORM, POST_UPDATE);

for (uint16_t i = 0; i < N - 1; ++i) {
    vlds(s_a, p_a, stride, NORM, POST_UPDATE);
    vlds(s_b, p_b, stride, NORM, POST_UPDATE);
    vmax(max_a, max_a, s_a, preg);
    vmax(max_b, max_b, s_b, preg);
}
```

Same idea for sum accumulators: peel iter 0, write the **first exp** directly into
`v_sum`, then enter the loop for iters 1..N-1 with `vadd(v_sum, v_sum, v_exp, ...)`.

This pattern is **always** strictly cheaper than the vbr-init pattern for a reduction
loop with N ≥ 2, and is correct over the full input domain.

### Edge case — when the reduction operator has no convenient identity

If you cannot peel cleanly (e.g. the first computation uses a result from a *different*
buffer not present in iter 0), fall back to vbr but with the *true* identity:
- For `vmax` of FP32 inputs that may be negative, use `-FLT_MAX`, not `0`.
- For `vmin`, use `+FLT_MAX`.
- For sums, `0` is safe.

Even then, prefer peeling whenever the loop body itself loads the operand you would
have initialised to identity.

---

## 8. CRITICAL: No `if` / Branch Inside Vec Code

Adding a scalar `if` inside `__VEC_SCOPE__` is **inefficient** for two distinct reasons:

1. **Scalar dispatch overhead.** Every iter pays for the compare + branch in the
   scalar unit, even if both arms have identical vec issue. This shows up as
   `fe_bound` and `idu_ports_stall.asu` cycles in the PMU log.
2. **Unpredictable spill / register allocation.** The compiler must reason about
   live-ranges across both arms of the branch, which often forces conservative
   register choices and inserts stack spills that would not otherwise be needed.

### Anti-pattern — round-robin via `if`

```cpp
for (uint16_t r = 0; r < N; ++r) {
    // ... vlds + vmuls + vexpdif into v_exp0/1 ...
    if ((r & 1u) == 0u) {
        vadd(v_sum0, v_sum0, v_exp0, preg, MODE_ZEROING);
        vadd(v_sum1, v_sum1, v_exp1, preg, MODE_ZEROING);
    } else {
        vadd(v_sum2, v_sum2, v_exp0, preg, MODE_ZEROING);
        vadd(v_sum3, v_sum3, v_exp1, preg, MODE_ZEROING);
    }
    // ...
}
```

### Correct fix — unroll the loop so every iter touches every stream

If you have 4 sum streams and want each iter to update **all four**, unroll the
inner loop until exactly that happens. For the FA4-FP16 softmax this means:

```cpp
for (uint16_t r4 = 0; r4 < N/4; ++r4) {
    // 4 vlds, 4 vmuls, 4 vexpdif into v_exp0..3
    // ...
    vadd(v_sum0, v_sum0, v_exp0, preg, MODE_ZEROING);
    vadd(v_sum1, v_sum1, v_exp1, preg, MODE_ZEROING);
    vadd(v_sum2, v_sum2, v_exp2, preg, MODE_ZEROING);
    vadd(v_sum3, v_sum3, v_exp3, preg, MODE_ZEROING);
    // ...
}
```

**Branchless vec code is a hard rule.** If you need data-dependent behaviour,
encode it in a predicate (`vector_bool`) and select with `vsel` / merge-mode
masking — not with scalar `if`.

### Note on unroll sweet-spot

Splitting accumulators is only useful if the loop unroll also matches. Number
of sum streams **= unroll factor**. Picking these independently (e.g. 4-way
split sum on a 2-row body, as the above anti-pattern does) is what forces the
`if` in the first place.

→ See § 9 for choosing the unroll factor empirically.

---

## 9. Finding the Unroll Sweet Spot — End-to-End, Not VF-Local

Higher unroll factors give better in-VF ILP but pay back in:
- **Register pressure** (more live `v_x`, `v_exp`, `v_pack` per iter → potential
  spills).
- **Code size** (binary growth → I-cache pressure on the AIC).
- **Prologue / epilogue cost** (tree-reduce after the loop scales with unroll).
- **Whole-program impact** — sometimes a faster VF makes a *slower* whole-program
  run because of inter-VF event-flag scheduling shifts. **Always measure E2E ticks,
  not just the VF window.**

### Sweep methodology

For each candidate unroll factor U ∈ {1, 2, 4, 8, 16}:
1. Build, run, capture:
   - **In-VF**: the fused VF total ticks (from `*.perf_pmu_per_vf.log`).
   - **E2E**: `kernel ticks` per core from `core0_summary_log` (cube + every vec
     core); take the **slowest** as the e2e number.
2. Pick the U that minimises **E2E**, breaking ties with the smaller VF.

### Worked example (FA4-FP16 softmax, Phase 2, 128×64 tile)

| U | VF1 ticks (in-VF) | cube E2E | vec0 E2E | vec1 E2E | Selected? |
|:-:|:--:|:--:|:--:|:--:|:--:|
| 2 (iter 1) | 729 | 9416 | 10215 | 10114 | baseline reference |
| 4 (iter 2, shared ptr) | 716 | 9616 | 10415 | 10314 | **no** — E2E regressed +200 |
| 4 (iter 3, indep ptrs + peel) | *TBD* | *TBD* | *TBD* | *TBD* | currently testing |
| 8 (iter 3-U8) | *TBD* | *TBD* | *TBD* | *TBD* | candidate if iter 3 wins |

The iter 2 result is the canonical example of why **VF-local wins are not E2E
wins**. The U=4 with shared pointer reduced VF1 by 13 cyc but regressed cube and
vec ticks by 200 each — net loss.

### Practical caps

- **VREG pressure**: A5 has 32 vregs in `__VEC_SCOPE__`. A 4-row Phase-2 body
  with `v_x0..3`, `v_exp0..3`, `v_sum0..3`, `v_h0..3`, `v_pack0..3`, `v_packa` =
  21 vregs. Add `max_*` carried from Phase 1 (already-spilled or alive) → 8-row
  may overflow.
- **PREG**: A5 has 8 pregs; 3 static pregs leave 5 free for any intermediate
  selection / compare result — plenty for any sane fusion.

---

## 10. POST_UPDATE with PLT (Dynamic Predicate)

`plt_bX` with `POST_UPDATE` auto-decrements the scalar counter:

```cpp
uint32_t count = totalElements;
MaskReg preg = plt_b32(count, POST_UPDATE);
// count is now (totalElements - 64) for B32
```

**The counter-copy pitfall**: Since `POST_UPDATE` writes back to `count`, you need a
separate copy if you use the original count again:

```cpp
uint32_t count = total;
uint32_t count_copy = count;  // SAVE

// First loop: count reaches 0
for (...) { MaskReg preg = CreatePredicate<T>(count); ... }

// Second loop: need original count
count = count_copy;  // RESTORE
for (...) { MaskReg preg = CreatePredicate<T>(count); ... }
```

However, as documented in [predicate-patterns.md](predicate-patterns.md), prefer **static
predicates** for the main loop body and use PLT only for tail handling.

---

## Related Documents

→ [predicate-patterns.md](predicate-patterns.md) — PLT POST_UPDATE and static predicate preference
→ [vf-fusion-guide.md](vf-fusion-guide.md) — How to write fused kernels using POST_UPDATE
→ [../performance/case-studies/fa-softmax-fusion.md](../performance/case-studies/fa-softmax-fusion.md) —
  Quantified impact: 88% SU reduction, 66% SIMD reduction with fusion + POST_UPDATE
→ [vf-kernel-guide.md](vf-kernel-guide.md) — VF kernel anatomy and debugging checklist
→ [vloop-steady-state-patterns.md](vloop-steady-state-patterns.md) — consolidated steady-state loop-efficiency (unroll/peel/tail/ASU/spill + VF/VLOOP split-fusion); §5–§9 of that doc expand this file's CRITICAL sections
