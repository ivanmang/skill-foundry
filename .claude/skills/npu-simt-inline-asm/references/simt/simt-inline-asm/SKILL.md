---
name: simt-inline-asm
description: >-
  Write Ascend dav-c310 / A5 SIMT inline assembly inside __simt_vf__ kernels
  (asm volatile, R constraints, hard GPRs, LDS.b128/STS.b128, wait/stall,
  predicates @Pn, FSETP/SEL/IADD). Use when editing SIMT VF kernels, forcing
  explicit UB load/store opcodes, fusing SEL into predicated IADD, debugging
  hang/wrong results, or when the user mentions SIMT inline asm, LDS.b128,
  STS.b128, FSETP, @P2, or wait/stall.
---

# Ascend SIMT inline asm (`__simt_vf__`)

Target: `__simt_vf__` on A5 / dav-c310 (ccec). Prefer wrapping sequences in
`#define` macros; gate variants with compile-time switches (`-DFOO=N` / CMake
`option`).

Working references:

| Pattern | Path |
|---------|------|
| LDS.b128 / STS.b128 UB copy | `simt_benchmarks/simt_tests/simt_lds128/simt_lds128_kernel.cpp` (`SIMT_LDS128_USE_INLINE_ASM`) |
| Fused FSETP + @P IADD | `pto-isa/dv300_exp/iadd_preg/iadd_preg_kernel.cpp` |
| Production rank fuse | `pto-isa/include/pto/npu/a5/TMrgSort_simtvf_asm.hpp` |
| MRF macro / wait style | `fa4_fp16_256/.../pto_macro_fa_dn_gu_simt_mrf.hpp` |

## Workflow (write new asm)

1. Start from equivalent C in the same `__simt_vf__` body; build and dump `.S`.
2. Copy opcode spelling, `ws`/`rs`, `wait`, `stall` from that dump (do not invent).
3. Replace the C with `asm volatile`; keep C behind `#if` for A/B.
4. Dump again; confirm opcodes, scoreboard wait, free predicates.
5. Run camodel / gtest. Hang → predicate clash. Wrong data → wait/`ws` mismatch or bad hard reg.

## Template

```cpp
asm volatile(
    "INSN ... %0, %1 ... wait:0b....... stall:N\n\t"
    : /* outputs */ "+R"(rw), "=&R"(tmp)
    : /* inputs  */ "R"(a), "R"(b)
    : /* optional */ "memory");
```

| Rule | Detail |
|------|--------|
| Constraint | `"R"` = SIMT GPR. `"+R"` read-write, `"=&R"` early-clobber temp |
| Operand order | **Outputs first** (`%0`, …), then inputs |
| Always | Include `wait:` and `stall:` on every insn |
| Clobber | `"memory"` when the asm loads/stores UB (or any memory the compiler must not reorder across) |
| Hard names | `P2`, `RZ`, `R20`, `#1` in the string are fine; C values use `%n` |

## What can bind to `"R"`

ccec only accepts scalar SIMT GPR types for `"R"` (e.g. `float`, `uint32_t`,
pointers like `__ubuf__ T*`).

**Does not bind:** `__uint128_t` (and similar wide/vector-looking types) →
`Unsupported vector registor types for inline`.

When the payload cannot use `"R"`:

- Keep **addresses** as `"R"` operands: `[%0]`, `[%1]`.
- Put the **data** in a hard SIMT GPR in the asm text (e.g. `R20`), matching
  the register class ccec used in the C lowering dump.
- Do not invent a C `__uint128_t tmp` with `"=R"(tmp)`.

## UB memory: LDS / STS

### Theory bandwidth (B/cycle)

Peak UB load/store bandwidth by opcode width (same for LDS and STS):

| Opcode width | A5 theory bw | A6 theory bw |
|--------------|-------------:|-------------:|
| `LDS`/`STS`.b32 | 128 B/cycle | 128 B/cycle |
| `LDS`/`STS`.b64 | 64 B/cycle | 128 B/cycle |
| `LDS`/`STS`.b128 | 64 B/cycle | 128 B/cycle |

On A5, prefer `.b32` when chasing peak UB bw; `.b64` / `.b128` cap at 64 B/cycle.
On A6 all three widths share a 128 B/cycle ceiling (A6 may still lower `.b128` to
paired `.b64` — check the dump). Measured `bw` from camodel = moved bytes / `real`
cycles; compare against this table, not against GM/MTE peaks.

### Explicit LDS / STS asm

Explicit 128-bit UB copy (force opcode vs relying on `dst[i] = src[i]`):

```cpp
#define SIMT_LDS_STS_B128(DST_PTR, SRC_PTR)                                            \
    do {                                                                               \
        asm volatile(                                                                  \
            "LDS.b128 R20, [%0] ws:0 rs:0 wait:0b0000000 stall:2\n\t"                   \
            "STS.b128 R20, [%1] rs:0 wait:0b0000001 stall:2\n\t"                        \
            :                                                                          \
            : "R"(SRC_PTR), "R"(DST_PTR)                                               \
            : "memory");                                                               \
    } while (0)

// call with pointer expressions (compiler may fold +i into addr regs):
SIMT_LDS_STS_B128(dst + i, src + i);
```

Notes:

- `LDS.b128` / `STS.b128` move 16 B/lane; C `dst[i]=src[i]` on `__uint128_t*`
  usually lowers to the same opcodes — asm makes them explicit for bandwidth /
  scheduling experiments.
- `ws:N` on LDS is the scoreboard id written; STS (or any consumer) must
  `wait` that bit (`wait:0b0000001` for `ws:0`).
- `rs:` region stride — copy from the C dump; do not guess.
- Narrower widths: same pattern with `LDS.b32` / `LDS.b64` / matching `STS`
  if that is what the dump shows.
- Prefer a compile switch so both paths stay in one file:

```cpp
#if defined(FOO_USE_INLINE_ASM) && FOO_USE_INLINE_ASM
        SIMT_LDS_STS_B128(dst + i, src + i);
#else
        dst[i] = src[i];
#endif
```

## Instruction suffixes: `wait`, `stall`, `ws`, `rs`

Every SIMT insn ends with control fields. Typical shape:

```text
LDS.b32  R9, [R9]  ws:0 rs:7  wait:0b0000000 stall:2
FSETP... P2, ..., R9, R7, ...  wait:0b0000001 stall:2
IADD     R6, R16, RZ           wait:0b0000000 stall:1 @P2
```

| Field | Role | Duration |
|-------|------|----------|
| `wait:0b.......` | Wait for scoreboard bit(s) before this insn executes | Variable (until async ops complete) |
| `stall:N` | Fixed issue gap: after this insn issues, wait **N** cycles before the next may issue | Fixed N cycles |
| `ws:N` | **Write scoreboard** id posted by an async producer (usually `LDS`) | N/A — names the bit |
| `rs:N` | **Region stride** encoding for UB addressing | N/A — copy from dump |

`wait` and `stall` are independent: `stall` always burns N cycles after issue; `wait` only blocks until the named scoreboard bits clear.

### `wait:0b.......` — scoreboard wait mask

Bit *i* set ⇒ this instruction must not execute until scoreboard bit *i* is clear
(the outstanding async write that claimed that bit has finished).

- `wait:0b0000000` — no extra scoreboard wait.
- `wait:0b0000001` — wait bit 0 (matches a prior `ws:0`).
- `wait:0b0001111` — wait bits 0..3 (e.g. four unrolled `LDS` with `ws:0..3`).

Use `wait` on **consumers** of async results (the insn that reads the loaded GPR),
not necessarily on the `LDS` itself.

### `stall:N` — fixed issue delay

After the current instruction is issued, the warp must wait **N** cycles before
issuing the next one. This encodes pipeline latency / dual-issue spacing; it does
**not** wait for memory.

Typical values from ccec dumps (copy, do not invent): FSETP `2`, SEL `1`,
IADD often `5`, LDS/STS `2`, some MOV/IADD `7`. Hand-written asm should match the
C dump for the same opcode sequence.

### `ws:N` — write scoreboard (producer)

On `LDS` (and similar async ops), `ws:N` means: when this load completes, signal
scoreboard **bit N**. Pairing rule:

| Producer | Consumer `wait` |
|----------|-----------------|
| `LDS ... ws:0` | `wait:0b0000001` |
| `LDS ... ws:1` | `wait:0b0000010` |
| `ws:0` and `ws:1` both in flight | `wait:0b0000011` (OR the bits) |

Wrong / missing `wait` relative to `ws` → stale GPR data (wrong result) or fragile
hangs. `stall` cannot replace a needed `wait`.

### `rs:N` — region stride

UB address-generation / region-stride field on `LDS` / `STS` (and some loads).
Values vary with layout (`rs:0`, `rs:1`, `rs:7`, … in dumps). **Not** a scoreboard
id and **not** related to `wait`. Always copy `rs:` from the ccec `.S` dump; do
not guess.

### Worked example (`iadd_preg` loop body)

From `pto-isa/dv300_exp/iadd_preg/iadd_preg_m2.S` (simplified):

```text
LDS.b32  R9, [R9]           ws:0 rs:7  wait:0b0000000 stall:2
IADD     R16, R6, #1                   wait:0b0000000 stall:1
FSETP.GT.fp32.AND  P2, PT, R9, R7, PT  wait:0b0000001 stall:2
IADD     R6, R16, RZ                   wait:0b0000000 stall:1 @P2
```

What each field does here:

1. **`LDS ... ws:0 rs:7 stall:2`**
   - Starts async UB load into `R9`.
   - `ws:0` — completion will clear scoreboard bit 0.
   - `rs:7` — addressing stride from the dump (ignore for scheduling).
   - `stall:2` — fixed 2-cycle gap before the next issue (`IADD R16`).
   - Does **not** mean `R9` is ready after 2 cycles.
2. **`IADD R16 ... wait:0 / stall:1`**
   - Independent of `R9`; fills the LDS latency slot.
3. **`FSETP ... wait:0b0000001 stall:2`**
   - `wait:0b0000001` — must see bit 0 clear (`ws:0` LDS done) before comparing `R9`.
   - If the load still needs many cycles, FSETP stalls for that whole time
     (variable), then applies its own `stall:2` after it issues.
4. **`IADD ... @P2 stall:1`**
   - Uses the predicate; `wait:0` because it does not consume the LDS destination
     directly (it uses `R16` / `R6`).

Timeline sketch:

```text
cycle:  0        2              ?              ?+2
        LDS ----stall:2----> IADD R16
        |______ async fill of R9 (ws:0) ______|
                                            FSETP (blocked on wait bit0 until LDS done)
                                                 --stall:2--> IADD @P2
```

### Practical scheduling cheatsheet

| Situation | What to do |
|-----------|------------|
| Single LDS, `ws:0` | Consumer `wait:0b0000001` |
| Unroll uses `ws:0..3` | `wait:0b0001111` (or dump and OR the bits) |
| Unknown / fragile schedule | `NOP wait:0b... stall:0` with `"+R"(x)` before consumer |
| Stall values | Copy from ccec C dump |
| `rs:` on LDS/STS | Copy from dump; never invent |

Do **not** assume one wait mask across `#pragma unroll` vs non-unroll; re-dump.

Batched loads: one wide wait (or NOP sync) after the load batch, then consumers
with `wait:0` — avoid putting a fat mask on every compare.

## Predicates (not NVIDIA SASS)

Ascend uses a **suffix**: `INSN ... wait:... stall:N @P2`.

```text
NVIDIA:   @P2 IADD R6, R6, #1
Ascend:   IADD R6, R6, #1 wait:0b0000000 stall:5 @P2
```

- `PT` = always true (FSETP dest/combine args).
- Loop control usually owns **P0** (`ISETP` + `BRANCH ..., P0`).
- Inline compare → use **P1/P2/…**, never P0 (clobber → hang).
- Predicates are **not** GCC clobbers (`: "P1"` fails). Hardcode `P2` / `@P2`.
- Dump `.S` before picking a free `Pn` (BRANCH / prior FSETP may already use it).

ccec will **not** turn `if (x > v) ++r` into predicated IADD; it emits
`FSETP + SEL + IADD`. Fuse with inline asm when that is the goal.

## Compare → count patterns

**ccec default (3 ops):**

```text
FSETP.GT.fp32.AND  P2, PT, x, vf, PT
SEL                inc, one, RZ, P2      // inc = P2 ? 1 : 0
IADD               rank, rank, inc
```

**Fused (2 ops):**

```cpp
#define FSETP_IADD_PREG(RANK, X, VF)                                              \
    do {                                                                          \
        uint32_t _one = 1u;                                                       \
        asm volatile(                                                             \
            "FSETP.GT.fp32.AND P5, PT, %1, %2, PT wait:0b0001111 stall:2\n\t"      \
            "IADD %0, %0, %3 wait:0b0000000 stall:5 @P5\n\t"                       \
            : "+R"(RANK)                                                          \
            : "R"(X), "R"(VF), "R"(_one));                                        \
    } while (0)
```

**Speculative IADD + @P commit (3 ops, no SEL):**

```cpp
// tmp = rank+1; if (x > vf) rank = tmp;
asm volatile(
    "IADD %1, %0, #1 wait:0b0000000 stall:1\n\t"
    "FSETP.GT.fp32.AND P5, PT, %2, %3, PT wait:0b0000001 stall:2\n\t"
    "IADD %0, %1, RZ wait:0b0000000 stall:1 @P5\n\t"
    : "+R"(rank), "=&R"(tmp)
    : "R"(x), "R"(vf));
```

`FSETP.GT a, b` ⇒ `a > b`. Prefer **register** addend with `@Pn` in production
kernels (`#1 @P5` failed in TSort32; `#1 @P2` OK in iadd_preg microbench —
verify both). Gate modes with `-DFOO_IADD_MODE=0|1|2` like TMrgSort / iadd_preg.

MOV / NOP helpers (FA4):

```cpp
asm volatile("MOV " #REG ", %0 wait:0b0000001 stall:1\n\t" : : "R"(VAL));
asm volatile("NOP wait:0b0000001 stall:0\n\t" : "+R"(V) : : "memory");
```

## Verify

1. Build the kernel `.so`.
2. Disassemble: `dump_aicore_asm.sh build/lib/lib<kernel>.so` → `*.S` (tests often ship a local copy).
3. Grep expected opcodes (`LDS.b128`, `STS.b128`, `FSETP`, `IADD` / no compare-`SEL`).
4. Check `ws:` vs consumer `wait:`; BRANCH `Pn` ≠ FSETP dest.
5. Camodel / gtest. Hang → predicate. Wrong values → wait/scoreboard or hard-reg collision.

## Pitfalls checklist

- [ ] `"R"` only on types ccec accepts (not `__uint128_t` payload)
- [ ] Wide data in hard GPR; pointers in `"R"`; `"memory"` clobber on UB store
- [ ] `wait` covers producer `ws` (re-dump after unroll changes)
- [ ] Not using P0 for compare when the loop branches on P0
- [ ] Outputs before inputs; `asm volatile`
- [ ] Immediate: `IADD %0, %0, #1` (need `#`)
- [ ] Keep C fallback behind `#if` until asm path is proven
- [ ] After edit: dump `.S` + functional test

## References

- LDS/STS asm + cmake switch: `simt_benchmarks/simt_tests/simt_lds128/`
- Fused / speculative IADD: `pto-isa/dv300_exp/iadd_preg/`
- Rank fuse in product code: `TMrgSort_simtvf_asm.hpp`, `TSort32_simtvf_rank_fuse.hpp`
- SEL vs predicable IADD notes: `pto-isa/dv300_exp/tsort32_perf_compare_a5.md` §5(a) / Appendix D
