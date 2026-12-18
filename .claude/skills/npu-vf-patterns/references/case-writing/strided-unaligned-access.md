# Strided and Unaligned Load/Store Patterns on A5

Techniques for accessing data that doesn't conform to the default 32B-aligned, contiguous
VL-sized load/store model. These patterns are essential for ND↔NZ layout transformations,
partial-row operations, and non-power-of-2 tile shapes.

> **Compiler header**: `__clang_cce_vector_intrinsics.h` (under CANN `tools/bisheng_compiler/lib/clang/`)
> **Architecture**: A5 (NPU_ARCH 3101, Ascend910_9599)
> **Key reference**: → [tquant-mxfp8.md](../pto-isa/instructions/tquant-mxfp8.md) §4-5 for real-world patterns

---

## 1. Strided Load: VSLDB (Vector Strided Load Block)

`vsldb` is the **only predicated load** on A5. It loads blocks (32B units) with a
block-based stride, selecting which blocks to include via a predicate mask.

### Signature

```cpp
void vsldb(vector_T &dst, __ubuf__ T *base, int32_t offset, vector_bool mask);
void vsldb(vector_T &dst, __ubuf__ T *&base, int32_t offset, vector_bool mask, POST_UPDATE);
```

- `base`: UB source address
- `offset`: stride in **elements** between blocks (block stride = offset × sizeof(T))
- `mask`: predicate selecting which block positions to load
- `POST_UPDATE`: auto-increments `base` after load

### Semantics

VSLDB reads blocks (each 32B) from UB at strided positions, packing selected blocks
contiguously into the destination register. The stride is block-to-block, measured in
elements:

```
For B32 (8 elements per block, 8 blocks per VL):
  Block 0: base[0..7]           (first 32B)
  Block 1: base[offset..offset+7]    (stride = offset elements)
  Block 2: base[2*offset..2*offset+7]
  ...

Only blocks where mask[blk_idx] = 1 are loaded.
```

### When to Use VSLDB

1. **NZ → ND reverse transformation**: Reading fractal-layout (NZ) data back into row-major
   order. NZ stores 16-row fractals in column-major order; VSLDB with appropriate stride
   reads non-contiguous rows.

2. **Strided access across rows**: When you need elements from every Nth row of a matrix
   stored in UB, VSLDB avoids N separate `vld` calls.

3. **Selective block load**: The predicate mask enables loading only specific blocks from
   a strided pattern — useful for partial tiles.

### Performance Considerations

VSLDB is **expensive** compared to regular loads:
- Uses the LSU but with additional address generation overhead per block
- The block-stride addressing mode has higher latency than contiguous loads
- ECC alignment penalties may apply if block boundaries don't align with ECC granularity

**Alternatives that are often faster**:

| Scenario | Alternative | Why Faster |
|----------|-------------|-----------|
| Need a few elements from non-32B address | Unaligned load (`vldas`/`vldus`) | Simpler addressing |
| Can rearrange data layout | Regular `vld` + predicated compute | Avoids strided addressing |
| Small number of needed blocks | Multiple regular `vld` calls | Regular loads are highly pipelined |

→ No real usage of `vsldb` in the pto-isa repo (all ND→NZ transforms use TMOV or gather instead).
→ VSLDB is available for NPU_ARCH 3101 (confirmed in compiler header `#if` guards).

---

## 2. Strided Store: ND → NZ Data Transformation

Strided stores are primarily used for **ND → NZ layout transformation** — converting
row-major data into the 16-row fractal blocks required by the Cube Unit.

### NZ Layout Recap

NZ layout reshapes `[M, N]` → `[ceil(M/16), ceil(N/32), 16, 32]`:

```
ND (row-major):                NZ (fractal):
┌──────────────────┐           ┌─────┬─────┬─────┐
│ row 0: 0..N-1    │           │ B0  │ B1  │ ... │  ← ceil(N/32) blocks
│ row 1: N..2N-1   │           │16×32│16×32│     │     per 16-row group
│ ...              │    →      ├─────┼─────┼─────┤
│ row 15: ...      │           │ B0' │ B1' │ ... │  ← next 16-row group
│ row 16: ...      │           └─────┴─────┴─────┘
└──────────────────┘
```

### TMOV: The Standard ND → NZ Approach

For most cases, use the PTO-level `TMOV` instruction which handles the full transformation:

```cpp
TMOV(fp8TileNZ, fp8Tile);          // 2-arg: ND → NZ for data
TMOV(e8ZzTile, e8Tile, tmpTile);   // 3-arg: ND → ZZ for exponents (needs scratch)
```

TMOV uses internal hardware (NCHWCONV on SFU, or gather + store patterns) to perform
the reorder efficiently.

→ See [tquant-mxfp8.md](../pto-isa/instructions/tquant-mxfp8.md) §5 for layout conversion details.
→ See [tquant-mxfp8.md](../pto-isa/instructions/tquant-mxfp8.md) §6 for the ZZ gather algorithm (BLK + E2B).

---

## 3. Unaligned Store: vstus / vstas

The streaming store pair handles writes to **non-32B-aligned UB addresses** and
**sub-VL-sized data**. The data passes through a 256B **alignment register** (`vector_align`)
that accumulates partial writes before flushing to UB.

### Signatures

```cpp
// Accumulate: write data to alignment register, flush any complete 32B blocks to UB
void vstus(vector_align &alignData, uint32_t count, vector_T src, __ubuf__ T *base);
void vstus(vector_align &alignData, uint32_t count, vector_T src, __ubuf__ T *&base, POST_UPDATE);

// Flush: write remaining data in alignment register to UB
void vstas(vector_align data, __ubuf__ T *base, int32_t offset);
void vstas(vector_align data, __ubuf__ T *&base, int32_t offset, POST_UPDATE);
```

- `alignData`: the 256B alignment register (state persists across calls)
- `count`: number of elements to write (in element units, not bytes)
- `src`: source vector register
- `base`: UB destination address
- `offset`: for `vstas`, the continuation offset (elements from base where flush starts)

### How It Works

```
┌──────────────────────────────────────────────────────────┐
│                 Alignment Register (256B)                  │
│  ┌──────────┬──────────┬──────────┬───────────────────┐  │
│  │ Valid    │ Valid    │ Partial  │     Empty          │  │
│  │ Block 0 │ Block 1  │ Block    │                    │  │
│  │ (32B)   │ (32B)    │ (<32B)   │                    │  │
│  └──────────┴──────────┴──────────┴───────────────────┘  │
│       ↓           ↓                                       │
│  Flushed to UB  Flushed to UB   Held until vstas         │
└──────────────────────────────────────────────────────────┘
```

1. **`vstus`** writes `count` elements from `src` into the alignment register.
   Any complete 32B blocks are immediately flushed to UB at the base address.
   The partial remainder stays in the register.

2. **`vstas`** flushes whatever remains in the alignment register to UB at
   `base + offset`. The offset must point to the **continuation address** —
   immediately after everything `vstus` already wrote.

### Pattern: Accumulate-Then-Flush

```cpp
vector_align ureg;
for (uint16_t i = 0; i < loop_count; ++i) {
    // Load or compute data into vreg ...
    vstus(ureg, elements_per_iter, vreg, dstPtr + i * stride);
}
vstas(ureg, dstPtr + total_offset, 0);  // flush remainder
mem_bar(VST_VLD);                       // barrier before any VLD reads this data
```

### vstus/vstas Continuation Address Rule

The `vstas` address must be: `base + (total elements already flushed by vstus)`.

| Total streamed | Complete 32B blocks flushed | Pending in register | vstas offset |
|:-:|:-:|:-:|:-:|
| 16B (B16) | 0 | 16B | **Invalid** if < 32B total! |
| 32B | 1 (32B) | 0B | offset = total_elements |
| 48B | 1 (32B) | 16B | offset = total_elements |
| 64B | 2 (64B) | 0B | offset = total_elements |
| 80B | 2 (64B) | 16B | offset = total_elements |

### Critical Pitfall: Total < 32B

**Do NOT use `vstus`+`vstas` when total streamed bytes < 32B.** The alignment register
cannot flush a sub-block-sized remainder — the simulator will assert:

```
vstai.error: addr_tail < Ust.valid_data_size, addr_tail: 0x0, valid_data_size: 0x10
```

Use a direct `vsts` with a partial predicate or `ONEPT_BX` dist mode instead.

→ Real usage: `TQuant.hpp` — Branch A vs Branch B logic for `loop_num == 1` (direct store)
   vs `loop_num >= 2` (streaming vstus/vstas).
→ See [tquant-mxfp8.md](../pto-isa/instructions/tquant-mxfp8.md) §4b.5 pitfall #1.

### Real Usage: Accumulating Group Reduce Results

In the TQuant `AbsReduceMax_f32_opt_largesizes` path, each `vcgmax` produces 8 B32
elements (= 32B = exactly 1 block). The inner loop accumulates 8 iterations × 32B = 256B,
then `vstas` flushes:

```cpp
for (uint16_t j = 0; j < 8; ++j) {
    // ... DINTLV load, vmax, vcgmax ...
    vstus(ureg_max, 8, vreg_gp_max, maxPtr + 64 * i + 8 * j);
}
vstas(ureg_max, maxPtr + 64 * i, 0);
```

→ Real usage: `TQuant.hpp` — large-size fp32 and bf16 AbsReduceMax paths.
→ Real usage: `TInsert.hpp` — per-row streaming stores for non-aligned insertions.
→ Real usage: `TFillPad.hpp` — streaming zero-fill for padding regions.
→ Real usage: `TMov.hpp` — offset table construction for ZZ layout.

### Even vs Odd loop_num

For even `loop_num`, `vstas` is a **no-op** (everything was already flushed in complete
blocks) — but the address must still be correct. For odd `loop_num >= 3`, `vstas`
flushes the actual 16B remainder. Using an incorrect address will assert regardless.

---

## 4. Unaligned Load: vldas / vldus

The streaming load pair reads data from **non-32B-aligned UB addresses**. It mirrors
the `vstus`/`vstas` pattern but for reads.

### Signatures

```cpp
// Set up alignment register from UB base address
void vldas(vector_align &dst, __ubuf__ T *base);

// Load one VL through the alignment register
void vldus(vector_T &dst, vector_align &alignData, __ubuf__ T *base);
void vldus(vector_T &dst, vector_align &alignData, __ubuf__ T *&base,
           uint32_t inc, POST_UPDATE);
```

- `vldas` initializes the alignment register from a (potentially unaligned) UB address.
  This primes the register with the data around the target address.
- `vldus` reads a full VL worth of data through the alignment register, handling the
  misalignment transparently.

### Pattern: Unaligned Load

```cpp
vector_align ureg;
vldas(ureg, srcPtr);                // prime alignment register
vldus(vreg, ureg, srcPtr);          // load 1 VL through alignment register
// vreg now contains the VL starting from srcPtr, regardless of alignment
```

With `POST_UPDATE` for sequential unaligned reads:

```cpp
vector_align ureg;
vldas(ureg, srcPtr);
for (uint16_t j = 0; j < repeat; ++j) {
    vldus(vreg, ureg, srcPtr, elementsPerRepeat, POST_UPDATE);
    // process vreg ...
}
```

### Real Usage: TExtract (Copy from Non-Aligned UB Region)

```cpp
for (uint16_t j = 0; j < repeatTimes; ++j) {
    preg = CreatePredicate<RegT>(sreg);
    vldas(ureg, psrc + j * elementsPerRepeat);
    vldus(vreg, ureg, psrc + j * elementsPerRepeat);
    vsts(vreg, dstAddr, dstRowOff + j * elementsPerRepeat, distValue, preg);
}
```

→ Real usage: `TExtract.hpp` — extracting sub-tiles from non-aligned UB positions.
→ Real usage: `TRowExpand.hpp` — loading from non-aligned row starts for broadcast.
→ Real usage: `TRowExpandBinOp.hpp` — same pattern for binary operations on expanded rows.

### When to Use Unaligned Load vs Regular Load + Predicate

| Scenario | Approach | Notes |
|----------|----------|-------|
| Source address is 32B-aligned | Regular `vld`/`vlds` | Always preferred |
| Source is non-32B-aligned, need full VL | `vldas` + `vldus` | Handles misalignment transparently |
| Source is aligned, but need subset of elements | Regular `vld` + predicate | Predicate zeros unwanted lanes |
| Reading scattered elements | `vgather2` | When elements aren't contiguous |

---

## 5. Efficiency Comparison

| Access Pattern | Latency | Throughput | EXQ Impact | Use Case |
|:--------------|:-------:|:----------:|:----------:|----------|
| Regular `vld` NORM | 9-10 cyc | 2/cycle | None (LSU) | Default for aligned data |
| `vlds` DINTLV_BX | 9-10 cyc | 1/cycle (dual-dst) | None (LSU) | Even/odd split on load |
| `vsldb` | Higher | 1/cycle | None (LSU) | Strided block access (expensive) |
| `vldas` + `vldus` | ~18 cyc pair | 1/cycle | None (LSU) | Non-aligned reads |
| `vstus` + `vstas` | ~9 cyc each | 1/cycle | None (LSU) | Non-aligned writes |
| `vgather2` | 18-50 cyc | ~1/27 cyc | None (GSU) | Arbitrary index pattern |

### Key Rules

1. **Always prefer aligned access**: Design UB layouts so that addresses are 32B-aligned
   whenever possible. This avoids ECC RMW penalties (3-5 extra cycles per unaligned store)
   and eliminates the need for `vstus`/`vstas` or `vldas`/`vldus`.

2. **Use `vstus`/`vstas` for streaming sub-VL writes**: When you must write < 256B per
   iteration (e.g., 8 elements from `vcgmax`), accumulate in the alignment register and
   flush once. This batches small writes into efficient 32B-aligned UB writes.

3. **Use `vldas`/`vldus` only for truly unaligned reads**: If you can load from an aligned
   address and use a predicate to mask unwanted elements, that's cheaper than the unaligned
   load pair.

4. **Avoid `vsldb` when possible**: It's the most expensive load pattern. Consider whether
   a regular load + register manipulation (e.g., `vdintlv` or `vsel`) can achieve the same
   result with less overhead.

5. **`mem_bar(VST_VLD)` after `vstas`**: Always place a memory barrier between `vstas`
   and any subsequent `vld` that reads the same UB region. The barrier ensures the store
   is visible before the load.

---

## Related Documents

→ [tquant-mxfp8.md](../pto-isa/instructions/tquant-mxfp8.md) — ND→NZ/ZZ transforms, vstus/vstas pitfalls
→ [load-dist-modes.md](load-dist-modes.md) — All VLD dist modes (including alignment requirements)
→ [store-dist-modes.md](store-dist-modes.md) — All VST dist modes (including ECC penalties)
→ [a5-vector-pipeline.md](../architecture/a5-vector-pipeline.md) — LSU throughput/latency, bank conflicts
→ [reduce-patterns.md](reduce-patterns.md) — vstus/vstas used for accumulating reduce results
