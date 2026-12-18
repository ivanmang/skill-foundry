# A5 (NPU_ARCH 3101) Instruction Families Reference

Comprehensive table of all vector instruction families available on the A5 architecture
(Ascend910_9599, NPU_ARCH 3101). Each entry includes the CCE intrinsic name, hardware
sub-unit, dual-issue capability, and typical use cases.

> **Compiler header**: `__clang_cce_vector_intrinsics.h` (under CANN `tools/bisheng_compiler/lib/clang/`)
> **Architecture**: A5 (NPU_ARCH 3101, `__DAV_M310__` in compiler guards)
> **Pipeline reference**: → [a5-vector-pipeline.md](../architecture/a5-vector-pipeline.md)
> **PTO-ISA instruction implementations**: `include/pto/npu/a5/` in the pto-isa repo

---

## ⚠️ A6 (DavidV121, NPU_ARCH 9201) Differences — Read This First

The tables below are the **A5** reference. **A6** reorganizes the EXU model. Key changes:

| Sub-Unit | A5 EXQ (below) | **A6 EXU** | A6 Notes |
|----------|----------------|------------|----------|
| **ADD_CONV** | EXQ0 ⇄ EXQ1 | EXQ0 ⇄ EXQ1 (same) | Latencies mostly ↓1 (int add 4→3). **Reduce v2 (VCPADDv2/VCGADDv2/VCGMAXv2/VCGMINv2) MOVED HERE** from SLIDE → much faster (lat ~4-6 vs A5 ~9-15). |
| **MUL** | EXQ0 ⇄ EXQ1 | EXQ0 ⇄ EXQ1 (same) | Same latencies. **NEW FMA family**: VFMA, VFMS, VFNMA, VFNMS, VMSUB, VNMADD, VNMSUB (all lat 6, thpt 1). |
| **MOV** | EXQ0 ⇄ EXQ1 | EXQ0 ⇄ EXQ1 (same) | **VSHL/VSHR MOVED HERE from MUL** (lat unchanged 3). **VABS_FP/VNEG_FP/VRELU MOVED HERE from LUT** (lat 2→3). |
| **LUT** | EXQ0 ⇄ EXQ1 | **ELIMINATED** | LUT FU removed; its instructions merged into MOV. |
| **LNEXP** | EXQ0 ⇄ EXQ1 | **LNQ / EXU2** (separate) | **Moved to dedicated EXU2**. Latencies ↓2-6 (e.g. VDIV f16 19→15), **throughput halved** (thpt 8→4 for f16). |
| **SLIDE** | EXQ0 only | **LNQ / EXU2** (separate) | **Moved to dedicated EXU2** (no longer "EXQ0-only"). Latencies ↓0-8 for cascade (VCADDv2 f16 21→13). v2 variants replace non-v2. |
| **SFU** | Separate | Separate (light) | Only DHISTv2/CHISTv2 (lat 12, thpt 4). |

**New in A6**: v2 family (VINTLVv2, VDINTLVv2, VCADDv2, VCMAXv2, VCMINv2, VCPADDv2, VCGADDv2,
VCGMAXv2, VCGMINv2, VSELRv2, VPACKv2) replaces non-v2 A5 variants. FMA family (7 instrs) added.
**Dropped in A6**: all W* (wide) instructions, non-v2 interleave/slide/reduce (VINTLV, VSLIDE,
VCADD non-v2, VCPADD non-v2, etc.).

→ Full A6 routing/latency table: [a6-vector-pipeline.md](../architecture/a6-vector-pipeline.md) §5
→ Side-by-side diff: [a5-vs-a6.md](../architecture/a5-vs-a6.md) §5–§6
→ A6 case-writing rule updates: [a6-case-writing-notes.md](a6-case-writing-notes.md)

---

## Quick Reference: Sub-Unit → Dual-Issue Map (A5)

| Sub-Unit | EXQ | Dual-Issue? | Instructions |
|----------|-----|:-----------:|-------------|
| **ADD** (ADD_CONV) | EXQ0 ⇄ EXQ1 | Yes (2/cyc) | vadd, vsub, vmax, vmin, vabs, vneg, vand, vor, vxor, vnot, vshl, vshr, vcmp, vsel, vcvt, plt, pset, por, pxor, pand |
| **MUL** | EXQ0 ⇄ EXQ1 | Yes (2/cyc) | vmul, vmadd, vmla, vmuls, vmulscvt |
| **MOV** | EXQ0 ⇄ EXQ1 | Yes (2/cyc) | vmov, **vdups** (scalar), vbr, vci |
| **LUT** | EXQ0 ⇄ EXQ1 | Yes (2/cyc) | vlut |
| **LNEXP** | EXQ0 ⇄ EXQ1 | Yes (2/cyc) | vexp, vlog, vdiv, vrecip, vsqrt, vrsqrt, vexpdif |
| **SLIDE** | **EXQ0 only** | **No** | vcmax, vcmin, vcadd, vcgmax, vcgadd, vcgmin, vintlv, vdintlv, vpack, **vdup(vec, POS_*)** |
| **SFU** | Separate unit | N/A | vnchwconv, vbs32, vms4 |
| **LSU** | LDQ / SHQ | N/A | vld, vlds, vsldb, vst, vsts, vldas, vldus, vstus, vstas, vstui, vsta |
| **GSU** | SHQ | N/A | vgather2, vgatherb, vscatter |

---

## 1. Arithmetic Instructions

| Intrinsic | Low-Level | Sub-Unit | Thpt | Lat | Dtypes | Description |
|-----------|-----------|----------|:----:|:---:|--------|-------------|
| `vadd` | RV_VADD | ADD | 1 | 6 | f32, f16, bf16, s32, s16, s8 | Vector add |
| `vsub` | RV_VSUB | ADD | 1 | 6 | f32, f16, bf16, s32, s16, s8 | Vector subtract |
| `vmul` | RV_VMUL | MUL | 1 | 7 | f32, f16, bf16, s32, s16 | Vector multiply |
| `vmadd` | RV_VMADD | MUL | 1 | 7 | f32, f16, bf16 | Fused multiply-add: `Vd = Vn * Vd + Vm` (dst is both multiplicand and output) |
| `vmla` | RV_VMLA | MUL | 1 | 7 | f32, f16, bf16 | Multiply-accumulate |
| `vmax` | RV_VMAX | ADD | 1 | 5 | f32, f16, bf16, s32, s16, s8 | Element-wise max |
| `vmin` | RV_VMIN | ADD | 1 | 5 | f32, f16, bf16, s32, s16, s8 | Element-wise min |
| `vabs` | RV_VABS | ADD | 1 | 4 | f32, f16, bf16 | Absolute value |
| `vneg` | RV_VNEG | ADD | 1 | 5 | f32, f16, bf16 | Negate |

### Scalar-Vector Arithmetic

| Intrinsic | Sub-Unit | Thpt | Lat | Description |
|-----------|----------|:----:|:---:|-------------|
| `vadds` | ADD | 1 | 6 | `dst[i] = src[i] + scalar` |
| `vsubs` | ADD | 1 | 6 | `dst[i] = src[i] - scalar` |
| `vmuls` | MUL | 1 | 7 | `dst[i] = src[i] * scalar` |

→ Real usage: `TQuant.hpp` — `vmuls` for scaling, `vadds` for offset adjustment.

---

## 2. Bitwise and Shift Instructions

| Intrinsic | Low-Level | Sub-Unit | Thpt | Lat | Description |
|-----------|-----------|----------|:----:|:---:|-------------|
| `vand` | RV_VAND | ADD | 1 | 5 | Bitwise AND |
| `vor` | RV_VOR | ADD | 1 | 5 | Bitwise OR |
| `vxor` | RV_VXOR | ADD | 1 | 5 | Bitwise XOR |
| `vnot` | RV_VNOT | ADD | 1 | 5 | Bitwise NOT |
| `vshls` | RV_VSHLS | ADD | 1 | 5 | Shift left by scalar immediate |
| `vshrs` | RV_VSHRS | ADD | 1 | 5 | Shift right by scalar immediate |

→ Real usage: `TQuant.hpp` — `vshrs` to extract IEEE 754 exponent field (`>>23`), `vand` for masking.

---

## 3. Compare and Select Instructions

| Intrinsic | Low-Level | Sub-Unit | Thpt | Lat | Output | Description |
|-----------|-----------|----------|:----:|:---:|--------|-------------|
| `vcmps_lt` | RV_VCMPS_LT | ADD | 1 | 5 | pred | `pred[i] = (src[i] < imm)` |
| `vcmps_le` | RV_VCMPS_LE | ADD | 1 | 5 | pred | `pred[i] = (src[i] <= imm)` |
| `vcmps_gt` | RV_VCMPS_GT | ADD | 1 | 5 | pred | `pred[i] = (src[i] > imm)` |
| `vcmps_ge` | RV_VCMPS_GE | ADD | 1 | 5 | pred | `pred[i] = (src[i] >= imm)` |
| `vcmps_eq` | RV_VCMPS_EQ | ADD | 1 | 5 | pred | `pred[i] = (src[i] == imm)` |
| `vcmps_ne` | RV_VCMPS_NE | ADD | 1 | 5 | pred | `pred[i] = (src[i] != imm)` |
| `vsel` | RV_VSEL | ADD | 1 | 5 | vector | `dst[i] = pred[i] ? src0[i] : src1[i]` |

→ Real usage: `TQuant.hpp` — `vcmps_ne` for NaN detection, `vsel` for special-case handling.

---

## 4. Transcendental Instructions (LNEXP)

**All have throughput=4 for FP32 (throughput=8 for FP16).** High latency, but can dual-issue.

| Intrinsic | Low-Level | Sub-Unit | Thpt (FP32) | Lat (FP32) | Thpt (FP16) | Lat (FP16) | Description |
|-----------|-----------|----------|:----:|:---:|:----:|:---:|-------------|
| `vexp` | RV_VEXP | LNEXP | **4** | **13** | **8** | — | Element-wise exp(x) |
| `vln` | RV_VLN | LNEXP | **4** | 17 | **8** | — | Element-wise ln(x) |
| `vdiv` | RV_VDIV | LNEXP | **4** | 16 | **8** | — | Element-wise division |
| `vrecip` | — | LNEXP | **4** | 16 | **8** | — | Reciprocal (via VDUPS(1.0) + VDIV) |
| `vsqrt` | RV_VSQRT | LNEXP | **4** | 16 | **8** | — | Square root |
| `vrsqrt` | RV_VRSQRT | LNEXP | **4** | ~16 | **8** | — | Reciprocal square root |
| `vexpdif` | RV_VEXPDIF | LNEXP | **4** | **15** (FP32 in) / **16** (FP16 in) | — | — | Fused `exp(a - b)`. FP16 input auto-converts to FP32 internally (processes 64 elements/VL) |

→ **All LNEXP instructions have thpt=4 for FP32, thpt=8 for FP16** on each EXQ. All can dual-issue
   across EXQ0/EXQ1. With dual-issue, effective FP32 LNEXP throughput = 1 op every 2 cycles.
→ **vexp FP32 latency = 13 cycles. vexpdif FP32 latency = 15 cycles.** vexpdif is 2 cycles higher
   latency because it performs the fused subtract internally before the exp. vexpdif with FP16 input
   has latency = 16 (auto-converts to FP32, consumes 64 elements per VL, not 128).
→ **vexp and vexpdif have identical throughput (thpt=4).** The choice between them is purely about
   instruction count: `vexpdif` saves one `vsub` per element by fusing subtract+exp, at the cost
   of 2 extra cycles of latency (15 vs 13), which is easily hidden by unrolling.
→ **FP16 LNEXP: thpt=8 per EXQ.** For FP16 vexp/vdiv, the throughput is 8 (not 4), meaning the
   LNEXP sub-unit is occupied for 8 cycles per instruction on each EXQ. With dual-issue, effective
   FP16 throughput = 1 op every 4 cycles.
→ **For DN softmax**: LNEXP is the dominant bottleneck (256 cycles for 128 FP32 rows with dual-issue),
   exceeding the store port bottleneck (128 cycles). `vmuls + vexpdif` saves 128 ADD instructions
   vs `vmuls + vsub + vexp` with identical LNEXP cost.
→ See [DN fusion case study](../performance/case-studies/fa-mxfp8-dn-softmax-fusion.md).

---

## 5. Type Conversion Instructions

| Intrinsic | Low-Level | Sub-Unit | Thpt | Lat | Description |
|-----------|-----------|----------|:----:|:---:|-------------|
| `vcvt` | RV_VCVT | ADD | 1 | 6 | Type conversion with channeling (`PART_P0`/`PART_P1`/`PART_EVEN`/`PART_ODD`) |
| `vcvt` (f2f) | RV_VCVT_F2F | ADD | 1 | 6 | Float-to-float (e.g., FP32→FP8_E4M3). Dual-issues part=0/part=1 |
| `vmulscvt` | — | MUL+ADD | 1 | ~13 | Fused multiply + convert (multiply on MUL, convert on ADD) |

**Channeling for width-changing conversions:**
- **Narrowing** (B32→B16, B32→B8): output packs into part of dst via `PART_P0`..`PART_P3`
- **Widening** (B16→B32, B8→B16): input must be pre-channeled via `vdintlv` or DINTLV load

→ See [intlv-dintlv-patterns.md](intlv-dintlv-patterns.md) §1a for conversion channeling.
→ Real usage: `TCvt.hpp` — all A5 type conversion paths.

---

## 6. Reduction Instructions (SLIDE)

**All EXQ0 only — no dual-issue with each other.**

| Intrinsic | Low-Level | Sub-Unit | Thpt | Lat | Output | Description |
|-----------|-----------|----------|:----:|:---:|--------|-------------|
| `vcmax` | RV_VCMAX | SLIDE | ~1 | 15 | 1 element | VL max → 1 scalar |
| `vcmin` | RV_VCMIN | SLIDE | ~1 | 15 | 1 element | VL min → 1 scalar |
| `vcadd` | RV_VCADD | SLIDE | ~1 | 21 | 1 element | VL sum → 1 scalar |
| `vcgmax` | RV_VCGMAX | SLIDE | ~1 | 15 | 8 elements | Per-block (32B) max |
| `vcgadd` | — | SLIDE | ~1 | ~15 | 8 elements | Per-block (32B) sum |
| `vcgmin` | — | SLIDE | ~1 | ~15 | 8 elements | Per-block (32B) min |

Output is always at the lower part of the VL; rest is zeroed.

### Squeeze / Expand (SLIDE)

| Intrinsic | Low-Level | Sub-Unit | Thpt | Lat | Output | Description |
|-----------|-----------|----------|:----:|:---:|--------|-------------|
| `vsqz` | RV_VSQZ | SLIDE | **5** | **15** | vector + SQZN | Compress active lanes to front, zero rest. Writes byte count to SQZN SPR. Optional `STORE_REG` hint queues SQZN for `vstur`/`vstus`. |
| `vusqz` | RV_VUSQZ | SLIDE | **5** | **15** | vector | Prefix count: `dst[i] = Σ(mask[0..i-1])`. Inverse scatter index of squeeze. |

Both are EXQ0 only (SLIDE sub-unit). Cannot dual-issue with vcmax/vcadd/vintlv.

→ See [squeeze-patterns.md](squeeze-patterns.md) for the VSQZ → VSTUS stream compaction pipeline.

→ See [reduce-patterns.md](reduce-patterns.md) for detailed reduce strategies.

---

## 7. Shuffle Instructions (SLIDE)

**All EXQ0 only — no dual-issue with each other.**

| Intrinsic | Low-Level | Sub-Unit | Thpt | Lat | Description |
|-----------|-----------|----------|:----:|:---:|-------------|
| `vintlv` | RV_VINTLV | SLIDE | ~1 | ~10 | Interleave: `[a0,b0,a1,b1,...]` |
| `vdintlv` | RV_VDINTLV | SLIDE | ~1 | ~10 | Deinterleave: separate even/odd |
| `vpack` | RV_VPACK | SLIDE | ~1 | ~10 | Pack elements (type narrowing shuffle) |

→ See [intlv-dintlv-patterns.md](intlv-dintlv-patterns.md) for usage patterns.

---

## 8. Load Instructions (LSU)

All loads go through the **LDQ** (depth 24). Up to 2 loads/cycle from LDQ.
**Loads have NO predicates** (except `vsldb`).

| Intrinsic | Dist Mode | Unit | Thpt | Lat | Outputs | Alignment | Description |
|-----------|-----------|------|:----:|:---:|:-------:|:---------:|-------------|
| `vld` | NORM | LSU | 2/cyc | 9-10 | 1 VL | 32B | Standard contiguous load |
| `vlds` | NORM | LSU | 2/cyc | 9-10 | 1 VL | 32B | Load with dist mode |
| `vlds` | BRC_BX | LSU | 1/cyc | 9-10 | 1 VL | 1 elem | Broadcast 1 element to VL |
| `vlds` | US_BX | LSU | 1/cyc | 9-10 | 1 VL | 32B | Upsample: each element ×2 |
| `vlds` | DS_BX | LSU | 1/cyc | 9-10 | 1 VL | 32B | Downsample: every 2nd element |
| `vlds` | DINTLV_BX | LSU | 1/cyc | 9-10 | 2 VLs | 32B | Deinterleave even/odd on load |
| `vlds` | BDINTLV | LSU | 1/cyc | 9-10 | 2 VLs | 32B | Block deinterleave (32B blocks) |
| `vlds` | UNPK_BX | LSU | 1/cyc | 9-10 | 1 VL | 32B | Load half VL, repeat twice |
| `vlds` | BLK / BEC_BLK | LSU | 1/cyc | 9-10 | 1 VL | 32B | Load 1 block (32B), broadcast ×8 |
| `vlds` | E2B_BX | LSU | 1/cyc | 9-10 | 1 VL | 32B | Element-to-block broadcast |
| `vlds` | SPLT2CHN_BX | LSU | 1/cyc | 9-10 | 1 VL | 32B | Split 1 block into 2 interleaved channels |
| `vlds` | SPLT4CHN_B8 | LSU | 1/cyc | 9-10 | 1 VL | 32B | Split into 4 interleaved channels |
| `vlds` | UNPK4_B8 | LSU | 1/cyc | 9-10 | 1 VL | 32B | Load 64B, repeat 3× |
| `vsldb` | (strided) | LSU | 1/cyc | higher | 1 VL | 32B | **Only predicated load** — block stride |
| `vldas` | (unaligned) | LSU | — | ~9 | align reg | any | Prime alignment register |
| `vldus` | (unaligned) | LSU | — | ~9 | 1 VL | any | Load through alignment register |

→ See [load-dist-modes.md](load-dist-modes.md) for complete dist mode reference.
→ See [strided-unaligned-access.md](strided-unaligned-access.md) for vsldb and vldas/vldus patterns.

---

## 9. Store Instructions (LSU)

Stores go through the **SHQ** (depth 58) → STU. Max 1 store/cycle.
**Stores DO have predicates** — inactive lanes are not written.

| Intrinsic | Dist Mode | Unit | Thpt | Lat | Alignment | Description |
|-----------|-----------|------|:----:|:---:|:---------:|-------------|
| `vsts` | NORM_BX | LSU | 1/cyc | 9 | 32B | Standard contiguous store |
| `vsts` | PK_BX | LSU | 1/cyc | 9 | 32B | Pack 2:1 (e.g., B32→B16) |
| `vsts` | PK4_B32 | LSU | 1/cyc | 9 | 32B | Pack 4:1 (B32→B8) |
| `vsts` | INTLV_BX | LSU | 1/cyc | 9 | 32B | Interleave during store |
| `vsts` | MRG2CHN_BX | LSU | 1/cyc | 9 | 32B | Merge 2 channels |
| `vsts` | MRG4CHN_B8 | LSU | 1/cyc | 9 | 32B | Merge 4 channels |
| `vsts` | ONEPT_BX | LSU | 1/cyc | 9 | elem | Store 1 element only |
| `vstus` | (unaligned) | LSU | 1/cyc | 9 | any | Streaming store (alignment register) |
| `vstas` | (unaligned) | LSU | 1/cyc | 9 | any | Flush alignment register |
| `vstui` | (accumulate) | LSU | 1/cyc | 9 | 32B | Accumulate store (internal buffer) |
| `vsta` | (flush accum) | LSU | 1/cyc | 9 | 32B | Flush accumulate buffer |
| `vsstb` | (block-strided) | LSU | 1/cyc | 9 | 32B blocks | Block-strided store: writes 8 × 32B blocks with configurable block stride. Used for ND→NZ conversion. Predicated per-block. |

→ See [store-dist-modes.md](store-dist-modes.md) for complete dist mode reference.
→ See [strided-unaligned-access.md](strided-unaligned-access.md) for vstus/vstas patterns.
→ See [nd-to-nz-patterns.md](nd-to-nz-patterns.md) for vsstb usage in ND→NZ with NZ+1 bank conflict avoidance.

---

## 10. Gather/Scatter Instructions (GSU)

| Intrinsic | Unit | Thpt | Lat | Description |
|-----------|------|:----:|:---:|-------------|
| `vgather2` | GSU | ~1/27 | 18-50 | Index-based gather (64 elements, B32/B16) |
| `vgatherb` | GSU | ~1/27 | 18-50 | Block-based gather |
| `vgather2_bc` | GSU | ~1/27 | 18-50 | Gather with broadcast |
| `vscatter` | GSU | ~1/27 | 18-50 | Index-based scatter (write) |

Latency is **bank-conflict dependent** — scattered indices across bank groups = faster.

→ See [a5-vector-pipeline.md](../architecture/a5-vector-pipeline.md) §5 for GSU bank conflict model.
→ Real usage: `TMov.hpp` — gather for ND→ZZ layout transformation.

---

## 11. Predicate Instructions

| Intrinsic | Low-Level | Sub-Unit | Thpt | Lat | Description |
|-----------|-----------|----------|:----:|:---:|-------------|
| `CreatePredicate<T>(count)` | RV_PLT | ADD | 1 | 5 | Set first `count` lanes active, decrement counter |
| `pset_bX(pattern)` | RV_PSET | ADD | 1 | 5 | Set pattern: `PAT_ALL`, `PAT_VL32`, etc. |
| `por` | RV_POR | ADD | 1 | 6 | Predicate OR |
| `pxor` | RV_PXOR | ADD | 1 | 5 | Predicate XOR |
| `pand` | RV_PAND | ADD | 1 | 5 | Predicate AND |
| `punpack` | — | ADD | 1 | 5 | Unpack predicate to wider type |

→ `pxor(preg_upper, preg_ALL, preg_lower)` — common pattern for upper-half mask.

---

## 12. Move and Broadcast Instructions

| Intrinsic | Low-Level | Sub-Unit | Thpt | Lat | Description |
|-----------|-----------|----------|:----:|:---:|-------------|
| `vmov` | RV_VMOV | MOV | 1 | 5 | Register-to-register move |
| `vdups` | RV_VDUPS | MOV | 1 | 3 | Broadcast scalar to all lanes (dual-issue) |
| `vdup(vec, POS_*)` | — | **SLIDE** | 1 | **10** | Broadcast element from specific VREG position (EXQ0 only, NO dual-issue) |
| `vbr` | — | MOV | 1 | 5 | Broadcast 32-bit immediate to all lanes |
| `vci` | — | MOV | 1 | 5 | Create index vector: `dst[i] = start + i * step` |

> **CRITICAL**: `vdup(vec, POS_LOWEST/HIGHEST)` is **SLIDE** (thpt=1, lat=10, EXQ0 only, NO dual-issue).
> `vdups(scalar)` is **MOV** (thpt=1, lat=3, dual-issue 2/cyc). Different sub-units, different costs.
→ `vbr` is preferred over `vdups` for compile-time constants (avoids scalar register).
→ `vci` is critical for gather index construction — see ZZ algorithm.

---

## 13. SFU Instructions (Separate Unit)

SFU runs **independently** from EXU. Its cycles are tracked by `sfu_busy_cycle`.

| Intrinsic | Sub-Unit | Thpt | Lat | Description |
|-----------|----------|:----:|:---:|-------------|
| `vnchwconv` | SFU | ~16 | ~21 | NCHW format conversion |
| `vbs32` | SFU | 16 | 18 | 32-bit bit shuffle |
| `vms4` | SFU | ~8 | 10 | Data rearrangement |

→ SFU instructions share the dispatch path but do NOT affect EXU throughput.
→ Kernel total time = `max(simd_busy, sfu_busy) + overhead`.

---

## 14. Memory Barrier and Synchronization

| Intrinsic | Description |
|-----------|-------------|
| `mem_bar(VST_VLD)` | Barrier: all preceding VST completes before next VLD |
| `mem_bar(VLD_VST)` | Barrier: all preceding VLD completes before next VST |
| `set_flag(PIPE_X, PIPE_Y, EVENT_ID)` | Signal event between pipes |
| `wait_flag(PIPE_X, PIPE_Y, EVENT_ID)` | Wait for event between pipes |

→ `mem_bar(VST_VLD)` is required after `vstas` before reading the stored data.
→ `set_flag`/`wait_flag` are for cross-pipe synchronization (MTE2→VEC, VEC→MTE3).

---

## 15. Instruction Selection Cheat Sheet

| Task | Best Instruction | Why |
|------|-----------------|-----|
| Element-wise binary op | `vadd`/`vmul`/`vsub` | Dual-issue, throughput=1 |
| Element-wise unary | `vabs`/`vneg`/`vexp`/`vdiv` | LNEXP thpt=4 FP32 (thpt=8 FP16), dual-issue across EXQs |
| Per-row reduce (ND) | `vcmax`/`vcadd`/`vcmin` | 1 instruction per VL → 1 result |
| Per-group reduce | `vcgmax`/`vcgadd` | 1 instruction per VL → 8 results |
| Per-column reduce (DN) | `vadd`/`vmax` across rows | Dual-issue, low latency |
| Type conversion (widen) | DINTLV load → `vcvt` | Avoids SLIDE `vdintlv` |
| Type conversion (narrow) | `vcvt` → PK store | Avoids SLIDE `vintlv` |
| Broadcast scalar | `vbr` (constant) or `vdups` (runtime) | MOV sub-unit, throughput=1 |
| Non-aligned write | `vstus` loop + `vstas` flush | Handles sub-32B boundaries |
| Non-aligned read | `vldas` + `vldus` | Handles sub-32B boundaries |
| Strided block load | `vsldb` (expensive) | Only predicated load — prefer alternatives |
| ND→NZ layout | `TMOV` or hand-fused `vlds + vsstb` | Use NZ+1 (`block_stride = rows+1`) to avoid bank conflicts |
| Stream compaction | `vsqz` + `vstus`/`vstur` | Squeeze active elements by predicate, store exact byte count via SQZN |
| Prefix count (expand) | `vusqz` | Compute scatter indices from predicate |
| Softmax exp(x-max) ND | `vexpdif` | Fused subtract-and-exp (SLIDE-bottlenecked, LNEXP cost hidden) |
| Softmax exp(x-max) DN | `vmuls+vexpdif` or `vmuls+vsub+vexp` | Both have same LNEXP cost (thpt=4); vexpdif saves 1 vsub/row |

---

## Related Documents

→ [a5-vector-pipeline.md](../architecture/a5-vector-pipeline.md) — Pipeline stages, EXQ allocation, throughput/latency details
→ [a5-core.md](../architecture/a5-core.md) — Full AI Core architecture, memory hierarchy
→ [performance/prediction.md](../performance/prediction.md) — Bottleneck analysis, roofline model
→ [load-dist-modes.md](load-dist-modes.md) — Complete VLD dist mode reference
→ [store-dist-modes.md](store-dist-modes.md) — Complete VST dist mode reference
→ [reduce-patterns.md](reduce-patterns.md) — Reduce instruction strategies
→ [intlv-dintlv-patterns.md](intlv-dintlv-patterns.md) — Interleave/deinterleave patterns
→ [strided-unaligned-access.md](strided-unaligned-access.md) — Strided and unaligned access patterns
→ [vf-kernel-guide.md](vf-kernel-guide.md) — End-to-end VF kernel writing guide
