# A5 Vector Intrinsics IR Reference

> Application Note for Ascend A5 (NPU_ARCH 3101) Vector Unit Architecture & Intrinsics
> Source: `__clang_cce_vector_intrinsics.h` + `dav_c310` MicroAPI impl in CANN 9.0.0-alpha.1
> **This document covers A5-specific ISA only.** Operations not supported on A5 are excluded.

---

## Part I: Architecture Overview

### 1.1 Microarchitecture

The A5 Vector Unit implements a **SIMD architecture** with modern high-performance features:

| Feature | Description |
|---------|-------------|
| **Execution Model** | Multi-issue, Out-of-Order (OOO) |
| **Register Renaming** | Hardware register renaming for WAR/WAW hazard elimination |
| **Vector Length (VL)** | Fixed 256 bytes per vector register |
| **DataBlock (VL Lane)** | 32 bytes — the atomic unit for group reduction |
| **Issue Width** | Multiple vector operations per cycle |
| **Pipeline** | Deep pipeline with forwarding |

### 1.2 Register File

#### Vector Registers (vreg)

The 256B vector register is organized as **8 DataBlocks** of 32 bytes each:

```
vreg<64×f32> layout:
┌─────────────────────────────────────────────────────────────────────┐
│ DataBlock 0 │ DataBlock 1 │ DataBlock 2 │ ... │ DataBlock 6 │ DataBlock 7 │
│  [0..7]     │  [8..15]    │  [16..23]   │     │  [48..55]   │  [56..63]   │
│   32B       │    32B      │    32B      │     │    32B      │    32B      │
└─────────────────────────────────────────────────────────────────────┘
```

| Register Type | Width | Elements | Elements/DataBlock |
|---------------|-------|----------|-------------------|
| `vreg<256×i8>` | 256B | 256 | 32 |
| `vreg<128×i16>` | 256B | 128 | 16 |
| `vreg<128×f16>` | 256B | 128 | 16 |
| `vreg<128×bf16>` | 256B | 128 | 16 |
| `vreg<64×i32>` | 256B | 64 | 8 |
| `vreg<64×f32>` | 256B | 64 | 8 |
| `vreg<32×i64>` | 256B | 32 | 4 |
| `vreg<256×f8>` | 256B | 256 | 32 |
| `vreg<256×f4x2>` | 256B | 256 | 32 |

#### Predicate Registers (preg)

The predicate register is **always 256 bits** (32 bytes). Bit allocation per element depends on data type:

| Vector Type | Predicate Type | Bits/Element | Description |
|-------------|----------------|--------------|-------------|
| `vreg<256×i8>` | `preg<256×i1>` | 1 | 1 bit per byte element |
| `vreg<128×i16>` | `preg<128×i2>` | 2 | 2 bits per 16-bit element (LSB = mask) |
| `vreg<128×f16>` | `preg<128×i2>` | 2 | 2 bits per 16-bit element |
| `vreg<64×i32>` | `preg<64×i4>` | 4 | 4 bits per 32-bit element (LSB = mask) |
| `vreg<64×f32>` | `preg<64×i4>` | 4 | 4 bits per 32-bit element |
| `vreg<32×i64>` | `preg<32×i8>` | 8 | 8 bits per 64-bit element (LSB = mask) |

**Note:** Only the **LSB** of each predicate element is used as the active mask. Extra bits are architectural padding for byte-lane alignment.


#### Address Registers (areg) - Detailed

The `areg` is a 32-bit address register used for UB load/store addressing:

| Property | Description |
|----------|-------------|
| **Size** | 32 bits (UB address space) |
| **Auto-update** | Hardware auto-updates by loop index × stride at loop start |
| **Isolation** | Cannot be shared between different ld/st instruction classes |

**Isolation Groups:**
- Group A: `vlda` / `vsta` (aligned)
- Group B: `vldu` / `vstu` (unaligned) 
- Group C: Other ld/st instructions

Each group maintains its own areg namespace — an areg configured for `vlda` cannot be reused for `vldu`.

**Auto-update mechanism:**
```cpp
// At loop iteration i:
areg_value = base_addr + i * stride
```

#### Alignment Registers (ld_align / st_align) - 32B each

Alignment registers store intermediate data during unaligned load/store operations:

```cpp
ld_align<8xfp32>    // Load alignment buffer: 8 × 4B = 32 Bytes
st_align<8xfp32>    // Store alignment buffer: 8 × 4B = 32 Bytes
```

| Register | Size | Purpose |
|----------|------|---------|
| `ld_align` | 32B (8×fp32) | Holds partial data from previous unaligned load |
| `st_align` | 32B (8×fp32) | Buffers partial data for unaligned store flush |

**Unaligned Load Sequence:**
```cpp
vldas(ld_align, base);           // Prime: load first partial block into ld_align
vldu(dst, ld_align, base + 32);  // Load: combine ld_align with next block → dst
```

**Unaligned Store Sequence:**
```cpp
vstus(src, st_align, base);      // Store: write aligned portion, buffer remainder in st_align
vstas(st_align, base + len);     // Flush: write remaining data from st_align
```

### 1.3 Memory Model

#### Memory Hierarchy

```
┌─────────────────────────────────────────────┐
│                 Global Memory (GM)           │
│              (Off-chip HBM/DDR)              │
└─────────────────────┬───────────────────────┘
                      │ DMA (MTE)
┌─────────────────────▼───────────────────────┐
│              Unified Buffer (UB)             │
│         (On-chip SRAM, 256KB (A5))       │
│              Also called "vecTile"           │
└─────────────────────┬───────────────────────┘
                      │ Load/Store (VEC pipe)
┌─────────────────────▼───────────────────────┐
│           Vector Register File (VRF)         │
│        vreg (256B each) + preg (32B each)    │
└─────────────────────────────────────────────┘
```

#### Data Flow

1. **GM → UB**: DMA transfer via MTE (Memory Transfer Engine)
2. **UB → vreg**: Vector Load instructions (`vld`, `vlds`, etc.)
3. **vreg → vreg**: Compute instructions (`vadd`, `vmul`, etc.)
4. **vreg → UB**: Vector Store instructions (`vst`, `vsts`, etc.)
5. **UB → GM**: DMA transfer via MTE

#### Load/Store Access Patterns

| Pattern | Instructions | Description |
|---------|--------------|-------------|
| **Contiguous** | `vld`, `vst` with `NORM` | Sequential 256B access |
| **Strided** | `vlds`, `vsts` | Scalar offset, repeated |
| **Block-Strided** | `vsldb`, `vsstb` | 2D tile access pattern |
| **Unaligned** | `vldu`, `vstu` | Non-aligned address handling |
| **Broadcast** | `vld` with `BRC_*` | Single element → all lanes |
| **Pack/Unpack** | `vld`/`vst` with `PK_*`/`UNPK_*` | Narrowing/widening |
| **Interleave** | `vld`/`vst` with `INTLV_*`/`DINTLV_*` | AoS ↔ SoA conversion |
| **Gather/Scatter** | `vgather`, `vscatter` | Indirect indexed access |
| **Squeeze/Expand** | `vsqz`, `vusqz` | Compress/expand by mask |

### 1.4 Execution Model & Synchronization

#### Dependency Handling

| Dependency Type | Handling |
|-----------------|----------|
| **Register-Register (RAW)** | Hardware managed via OOO + renaming |
| **Register-Register (WAR/WAW)** | Hardware managed via renaming |
| **Load-after-Store (UB address)** | **User must insert barrier** |
| **Store-after-Load (UB address)** | **User must insert barrier** |
| **Store-after-Store (UB address)** | **User must insert barrier** |

#### Memory Barriers

When UB addresses **overlap or alias**, user must insert explicit memory barriers:

```cpp
mem_bar(VV_ALL);      // All vector-vector dependencies
mem_bar(VST_VLD);     // Vector store before vector load
mem_bar(VLD_VST);     // Vector load before vector store
```

**Critical:** The hardware does **not** track UB address aliasing. Without proper barriers, loads may see stale data or stores may be reordered incorrectly.

### 1.5 Predication Model

Every vector compute and load/store instruction supports **predicated execution**:

```
dst = op(src0, src1, preg, mode)
```

| Mode | Behavior |
|------|----------|
| `ZEROING` | `dst[i] = preg[i] ? op(src0[i], src1[i]) : 0` |
| `MERGING` | `dst[i] = preg[i] ? op(src0[i], src1[i]) : dst[i]` |

**Note (Verified on A5 hardware):**
- `ZEROING`: Native hardware support ✅
- `MERGING`: **Software-emulated** — incurs overhead, avoid in hot loops
- `MERGING_SRC0`: Preferred predication mode on A5 — `dst[i] = preg[i] ? op(src0[i], src1[i]) : src0[i]`

> ⚠️ Earlier versions of this doc stated MERGING was native and MERGING_SRC0 was unavailable. Hardware verification (2026-03) confirmed the opposite.

---

## Part II: Notation Convention

### Type Notation

| Notation | Meaning |
|----------|---------|
| `vreg<N×T>` | Vector register with N elements of type T |
| `preg<N×iK>` | Predicate register with N elements, K bits each |
| `UB[addr]` | Unified Buffer memory at address |
| `scalar<T>` | Scalar value of type T |

### Element Types

| Type | Description |
|------|-------------|
| `i8`, `u8` | Signed/unsigned 8-bit integer |
| `i16`, `u16` | Signed/unsigned 16-bit integer |
| `i32`, `u32` | Signed/unsigned 32-bit integer |
| `i64`, `u64` | Signed/unsigned 64-bit integer |
| `f16` | IEEE 754 half precision (16-bit) |
| `bf16` | Brain floating point (16-bit) |
| `f32` | IEEE 754 single precision (32-bit) |
| `f8e4m3` | FP8 with 4-bit exponent, 3-bit mantissa |
| `f8e5m2` | FP8 with 5-bit exponent, 2-bit mantissa |
| `f8e8m0` | FP8 scale factor (8-bit exponent only) |
| `f4e2m1` | FP4 with 2-bit exponent, 1-bit mantissa |
| `f4e1m2` | FP4 with 1-bit exponent, 2-bit mantissa |

### Math Notation

```
∀i ∈ [0, N) where preg[i]:    // For all active lanes
  dst[i] = expr                // Operation
inactive: dst[i] = fallback    // Mode-dependent fallback
```

### DataBlock Notation (for Group Reduction)

```
∀g ∈ [0, 8):                   // For each of 8 DataBlocks (32B groups)
  ∀i ∈ [0, K):                 // K elements per DataBlock
    ...
```

---

## Part III: Instruction Set Reference (A5 Only)

## 1. Predicate Operations

### 1.1 Predicate Generation

#### pge (Predicate Generate)

```
pge_b8(len: u32) → preg<256×i1>
  ∀i ∈ [0, 256): dst[i] = (i < len)

pge_b16(len: u32) → preg<128×i2>
  ∀i ∈ [0, 128): dst[i] = (i < len)

pge_b32(len: u32) → preg<64×i4>
  ∀i ∈ [0, 64): dst[i] = (i < len)
```

**Usage:** Generate mask for first N active lanes (tail masking).

#### pset (Predicate Set Pattern)

```
pset_b8(pat: Pat) → preg<256×i1>
pset_b16(pat: Pat) → preg<128×i2>
pset_b32(pat: Pat) → preg<64×i4>

Patterns:
  ALL    → dst[i] = 1                    // All active
  ALLF   → dst[i] = 0                    // All inactive
  VL1-VL128 → dst[i] = (i < VL_value)    // First N active
  H      → dst[i] = (i >= N/2)           // High half
  Q      → dst[i] = (i >= 3*N/4)         // Upper quarter
```

### 1.2 Predicate Load/Store

```
pld(base: UB*, offset: areg, dist: Dist) → preg<256×i1>
plds(base: UB*, offset: i32, dist: Dist) → preg<256×i1>
pst(src: preg<256×i1>, base: UB*, offset: areg, dist: Dist)
psts(src: preg<256×i1>, base: UB*, offset: i32, dist: Dist)
```

### 1.3 Predicate Manipulation

```
pnot(src: preg<N×iK>, mask: preg<N×iK>) → preg<N×iK>
  ∀i ∈ [0, N) where mask[i]:
    dst[i] = ~src[i]

pand(src0: preg<N×iK>, src1: preg<N×iK>, mask: preg<N×iK>) → preg<N×iK>
  ∀i ∈ [0, N) where mask[i]:
    dst[i] = src0[i] & src1[i]

por(src0: preg<N×iK>, src1: preg<N×iK>, mask: preg<N×iK>) → preg<N×iK>
  ∀i ∈ [0, N) where mask[i]:
    dst[i] = src0[i] | src1[i]

pxor(src0: preg<N×iK>, src1: preg<N×iK>, mask: preg<N×iK>) → preg<N×iK>
  ∀i ∈ [0, N) where mask[i]:
    dst[i] = src0[i] ^ src1[i]

pmov(src: preg<N×iK>, mask: preg<N×iK>) → preg<N×iK>
  ∀i ∈ [0, N) where mask[i]:
    dst[i] = src[i]

psel(src0: preg<N×iK>, src1: preg<N×iK>, sel: preg<N×iK>) → preg<N×iK>
  ∀i ∈ [0, N):
    dst[i] = sel[i] ? src0[i] : src1[i]

ppack(src: preg<N×iK>, part: Pos) → preg<N×iK>
punpack(src: preg<N×iK>, part: Pos) → preg<N×iK>
pintlv(src0: preg<N×iK>, src1: preg<N×iK>) → preg<N×iK>
pdintlv(src0: preg<N×iK>, src1: preg<N×iK>) → preg<N×iK>
pslide(src0: preg<N×iK>, src1: preg<N×iK>, amt: i16) → preg<N×iK>
```

---

## 2. Vector Load Operations

### 2.1 Contiguous Load (vld)

```
vld(base: UB*, offset: areg, dist: Dist) → vreg<N×T>
  ∀i ∈ [0, N):
    dst[i] = UB[base + offset.compute(i)]
```

**A5 Supported Types:**

| Type | Vector | Elements |
|------|--------|----------|
| `i8`/`u8` | `vreg<256×i8>` | 256 |
| `i16`/`u16` | `vreg<128×i16>` | 128 |
| `f16` | `vreg<128×f16>` | 128 |
| `bf16` | `vreg<128×bf16>` | 128 |
| `i32`/`u32` | `vreg<64×i32>` | 64 |
| `f32` | `vreg<64×f32>` | 64 |
| `i64`/`u64` | `vreg<32×i64>` | 32 |
| `f8e4m3`/`f8e5m2`/`f8e8m0` | `vreg<256×f8>` | 256 |
| `f4e2m1x2`/`f4e1m2x2` | `vreg<256×f4x2>` | 256 |

### 2.2 Load Distribution Modes (A5)

#### NORM (Normal Contiguous)

```
vld(..., NORM) → vreg<N×T>
  ∀i ∈ [0, N):
    dst[i] = UB[base + i * sizeof(T)]
```

#### BRC (Broadcast)

```
vld(..., BRC_B8) → vreg<256×i8>
  ∀i ∈ [0, 256):
    dst[i] = UB[base]  // Single byte → all 256 lanes

vld(..., BRC_B16) → vreg<128×i16>
  ∀i ∈ [0, 128):
    dst[i] = UB[base : base+1]  // Single 16-bit → all 128 lanes

vld(..., BRC_B32) → vreg<64×i32>
  ∀i ∈ [0, 64):
    dst[i] = UB[base : base+3]  // Single 32-bit → all 64 lanes
```

#### US (Upsample)

```
vld(..., US_B8) → vreg<256×i8>
  // Load 128B, duplicate each byte to 2 lanes
  ∀i ∈ [0, 128):
    dst[2i] = dst[2i+1] = UB[base + i]

vld(..., US_B16) → vreg<128×i16>
  // Load 64 elements, duplicate each to 2 lanes
  ∀i ∈ [0, 64):
    dst[2i] = dst[2i+1] = UB[base + i*2 : +2]
```

#### DS (Downsample)

```
vld(..., DS_B8) → vreg<256×i8>
  // Take every 2nd byte from 512B range
  ∀i ∈ [0, 256):
    dst[i] = UB[base + 2*i]

vld(..., DS_B16) → vreg<128×i16>
  // Take every 2nd 16-bit element
  ∀i ∈ [0, 128):
    dst[i] = UB[base + 4*i : +2]
```

#### DINTLV (Deinterleave) — Dual Load

```
vld(dst0, dst1, ..., DINTLV_B8) → (vreg<256×i8>, vreg<256×i8>)
  // Load 512B, separate even/odd bytes (AoS → SoA)
  ∀i ∈ [0, 256):
    dst0[i] = UB[base + 2*i]      // Even bytes
    dst1[i] = UB[base + 2*i + 1]  // Odd bytes

vld(dst0, dst1, ..., DINTLV_B16) → (vreg<128×i16>, vreg<128×i16>)
  ∀i ∈ [0, 128):
    dst0[i] = UB[base + 4*i : +2]     // Even 16-bit
    dst1[i] = UB[base + 4*i+2 : +2]   // Odd 16-bit

vld(dst0, dst1, ..., DINTLV_B32) → (vreg<64×i32>, vreg<64×i32>)
  ∀i ∈ [0, 64):
    dst0[i] = UB[base + 8*i : +4]     // Even 32-bit
    dst1[i] = UB[base + 8*i+4 : +4]   // Odd 32-bit
```

#### UNPK (Unpack / Zero-Extend)

```
vld(..., UNPK_B8) → vreg<128×i16>
  ∀i ∈ [0, 128):
    dst[i] = zero_extend_16(UB[base + i])
  // 8-bit → 16-bit

vld(..., UNPK_B16) → vreg<64×i32>
  ∀i ∈ [0, 64):
    dst[i] = zero_extend_32(UB[base + 2*i : +2])
  // 16-bit → 32-bit

vld(..., UNPK_B32) → vreg<32×i64>
  ∀i ∈ [0, 32):
    dst[i] = zero_extend_64(UB[base + 4*i : +4])
  // 32-bit → 64-bit
```

#### SPLT (Channel Split) — A5 Specific

```
vld(..., SPLT4CHN_B8) → vreg<256×i8>
  // Split 4-channel interleaved (e.g., RGBA → R plane)

vld(..., SPLT2CHN_B8) → vreg<256×i8>
  // Split 2-channel interleaved

vld(..., SPLT2CHN_B16) → vreg<128×i16>
  // Split 2-channel 16-bit interleaved
```

### 2.3 Other Load Variants

```
vlds(base: UB*, offset: i32, dist: Dist) → vreg<N×T>
  // Strided load with scalar offset

vsldb(base: UB*, offset: i32, blockStride: u32, mask: preg, mode: Mode) → vreg<N×T>
  // Block-strided load for 2D access

vldu(alignData: align, base: UB*) → vreg<N×T>
  // Unaligned load (requires prior vldas)

vgather2(base: UB*, index: vreg<N×u32>, mask: preg<N×iK>) → vreg<N×T>
  ∀i ∈ [0, N) where mask[i]:
    dst[i] = UB[base + index[i] * sizeof(T)]
```

---

## 3. Vector Store Operations

### 3.1 Contiguous Store (vst)

```
vst(src: vreg<N×T>, base: UB*, offset: areg, dist: DistVST, mask: preg<N×iK>)
  ∀i ∈ [0, N) where mask[i]:
    UB[base + offset.compute(i)] = src[i]
```

### 3.2 Store Distribution Modes (A5)

#### NORM (Normal Contiguous)

```
vst(..., NORM_B8, mask) for vreg<256×i8>
  ∀i ∈ [0, 256) where mask[i]:
    UB[base + i] = src[i]

vst(..., NORM_B16, mask) for vreg<128×i16>
  ∀i ∈ [0, 128) where mask[i]:
    UB[base + 2*i : +2] = src[i]

vst(..., NORM_B32, mask) for vreg<64×i32>
  ∀i ∈ [0, 64) where mask[i]:
    UB[base + 4*i : +4] = src[i]
```

#### PK (Pack / Narrow)

```
vst(..., PK_B16, mask) for vreg<64×i32>
  ∀i ∈ [0, 64) where mask[i]:
    UB[base + 2*i : +2] = truncate_16(src[i])
  // 32-bit → 16-bit narrowing

vst(..., PK_B32, mask) for vreg<32×i64>
  ∀i ∈ [0, 32) where mask[i]:
    UB[base + 4*i : +4] = truncate_32(src[i])
  // 64-bit → 32-bit narrowing
```

#### INTLV (Interleave) — Dual Store

```
vst(src0, src1, ..., INTLV_B8, mask) for (vreg<256×i8>, vreg<256×i8>)
  // SoA → AoS conversion
  ∀i ∈ [0, 256) where mask[i]:
    UB[base + 2*i] = src0[i]
    UB[base + 2*i + 1] = src1[i]

vst(src0, src1, ..., INTLV_B16, mask) for (vreg<128×i16>, vreg<128×i16>)
  ∀i ∈ [0, 128) where mask[i]:
    UB[base + 4*i : +2] = src0[i]
    UB[base + 4*i+2 : +2] = src1[i]

vst(src0, src1, ..., INTLV_B32, mask) for (vreg<64×i32>, vreg<64×i32>)
  ∀i ∈ [0, 64) where mask[i]:
    UB[base + 8*i : +4] = src0[i]
    UB[base + 8*i+4 : +4] = src1[i]
```

#### MRG (Channel Merge) — A5 Specific

```
vst(..., MRG4CHN_B8, mask)
  // Merge 4 planes into interleaved (e.g., R,G,B,A → RGBA)

vst(..., MRG2CHN_B8, mask)
  // Merge 2 planes into interleaved

vst(..., MRG2CHN_B16, mask)
  // Merge 2 16-bit planes
```

### 3.3 Other Store Variants

```
vsts(src: vreg<N×T>, base: UB*, offset: i32, dist: DistVST, mask: preg)
  // Strided store

vsstb(src: vreg<N×T>, base: UB*, offset: i32, blockStride: u32, mask: preg, mode: Mode)
  // Block-strided store

vscatter(src: vreg<N×T>, base: UB*, index: vreg<N×u32>, mask: preg<N×iK>)
  ∀i ∈ [0, N) where mask[i]:
    UB[base + index[i] * sizeof(T)] = src[i]
```

---

## 4. Binary Arithmetic Operations

### 4.1 Add / Sub

```
vadd(src0: vreg<N×T>, src1: vreg<N×T>, mask: preg<N×iK>, mode: Mode) → vreg<N×T>
  ∀i ∈ [0, N) where mask[i]:
    dst[i] = src0[i] + src1[i]
  inactive: 
    ZEROING → dst[i] = 0
    MERGING → dst[i] = dst[i]

vsub(src0: vreg<N×T>, src1: vreg<N×T>, mask: preg<N×iK>, mode: Mode) → vreg<N×T>
  ∀i ∈ [0, N) where mask[i]:
    dst[i] = src0[i] - src1[i]
```

**A5 Supported Types:** i8, u8, i16, u16, i32, u32, f16, f32, bf16, i64, u64

### 4.2 Multiply

```
vmul(src0: vreg<N×T>, src1: vreg<N×T>, mask: preg<N×iK>, mode: Mode) → vreg<N×T>
  ∀i ∈ [0, N) where mask[i]:
    dst[i] = src0[i] * src1[i]
```

**A5 Supported Types:** i16, u16, i32, u32, f16, f32, bf16

**⚠️ NOT supported on A5:** `vmul` for i8/u8

### 4.3 Divide (FP only)

```
vdiv(src0: vreg<N×T>, src1: vreg<N×T>, mask: preg<N×iK>, mode: Mode) → vreg<N×T>
  ∀i ∈ [0, N) where mask[i]:
    dst[i] = src0[i] / src1[i]
```

**A5 Supported Types:** f16, f32

**⚠️ NOT supported on A5:** Integer division

### 4.4 Min / Max

```
vmax(src0: vreg<N×T>, src1: vreg<N×T>, mask: preg<N×iK>, mode: Mode) → vreg<N×T>
  ∀i ∈ [0, N) where mask[i]:
    dst[i] = max(src0[i], src1[i])

vmin(src0: vreg<N×T>, src1: vreg<N×T>, mask: preg<N×iK>, mode: Mode) → vreg<N×T>
  ∀i ∈ [0, N) where mask[i]:
    dst[i] = min(src0[i], src1[i])
```

**A5 Supported Types:** i8, u8, i16, u16, i32, u32, f16, f32, bf16

### 4.5 Bitwise Operations

```
vand(src0: vreg<N×T>, src1: vreg<N×T>, mask: preg<N×iK>, mode: Mode) → vreg<N×T>
  ∀i ∈ [0, N) where mask[i]:
    dst[i] = src0[i] & src1[i]

vor(src0: vreg<N×T>, src1: vreg<N×T>, mask: preg<N×iK>, mode: Mode) → vreg<N×T>
  ∀i ∈ [0, N) where mask[i]:
    dst[i] = src0[i] | src1[i]

vxor(src0: vreg<N×T>, src1: vreg<N×T>, mask: preg<N×iK>, mode: Mode) → vreg<N×T>
  ∀i ∈ [0, N) where mask[i]:
    dst[i] = src0[i] ^ src1[i]
```

### 4.6 Shift Operations

```
vshl(src0: vreg<N×T>, src1: vreg<N×T>, mask: preg<N×iK>, mode: Mode) → vreg<N×T>
  ∀i ∈ [0, N) where mask[i]:
    dst[i] = src0[i] << src1[i]

vshr(src0: vreg<N×T>, src1: vreg<N×T>, mask: preg<N×iK>, mode: Mode) → vreg<N×T>
  ∀i ∈ [0, N) where mask[i]:
    dst[i] = src0[i] >> src1[i]  // Arithmetic for signed, logical for unsigned

vshls(src: vreg<N×T>, shift: i32, mask: preg<N×iK>, mode: Mode) → vreg<N×T>
vshrs(src: vreg<N×T>, shift: i32, mask: preg<N×iK>, mode: Mode) → vreg<N×T>
  // Scalar immediate shift
```

### 4.7 Add/Sub with Carry

```
vaddc(src0: vreg<N×T>, src1: vreg<N×T>, mask: preg<N×iK>) → (vreg<N×T>, preg<N×iK>)
  ∀i ∈ [0, N) where mask[i]:
    (dst[i], carry[i]) = src0[i] + src1[i]  // With carry out

vaddcs(src0: vreg<N×T>, src1: vreg<N×T>, carryIn: preg<N×iK>, mask: preg<N×iK>) 
    → (vreg<N×T>, preg<N×iK>)
  ∀i ∈ [0, N) where mask[i]:
    (dst[i], carryOut[i]) = src0[i] + src1[i] + carryIn[i]

vsubc(src0: vreg<N×T>, src1: vreg<N×T>, mask: preg<N×iK>) → (vreg<N×T>, preg<N×iK>)
vsubcs(src0: vreg<N×T>, src1: vreg<N×T>, borrowIn: preg<N×iK>, mask: preg<N×iK>) 
    → (vreg<N×T>, preg<N×iK>)
```

---

## 5. Scalar-Vector Operations

```
vadds(src: vreg<N×T>, scalar: T, mask: preg<N×iK>, mode: Mode) → vreg<N×T>
  ∀i ∈ [0, N) where mask[i]:
    dst[i] = src[i] + scalar

vsubs(src: vreg<N×T>, scalar: T, mask: preg<N×iK>, mode: Mode) → vreg<N×T>
vmuls(src: vreg<N×T>, scalar: T, mask: preg<N×iK>, mode: Mode) → vreg<N×T>
vmaxs(src: vreg<N×T>, scalar: T, mask: preg<N×iK>, mode: Mode) → vreg<N×T>
vmins(src: vreg<N×T>, scalar: T, mask: preg<N×iK>, mode: Mode) → vreg<N×T>
vands(src: vreg<N×T>, scalar: T, mask: preg<N×iK>, mode: Mode) → vreg<N×T>
vors(src: vreg<N×T>, scalar: T, mask: preg<N×iK>, mode: Mode) → vreg<N×T>
vxors(src: vreg<N×T>, scalar: T, mask: preg<N×iK>, mode: Mode) → vreg<N×T>
```

---

## 6. Unary Operations

```
vabs(src: vreg<N×T>, mask: preg<N×iK>, mode: Mode) → vreg<N×T>
  ∀i ∈ [0, N) where mask[i]:
    dst[i] = |src[i]|

vneg(src: vreg<N×T>, mask: preg<N×iK>, mode: Mode) → vreg<N×T>
  ∀i ∈ [0, N) where mask[i]:
    dst[i] = -src[i]

vnot(src: vreg<N×T>, mask: preg<N×iK>, mode: Mode) → vreg<N×T>
  ∀i ∈ [0, N) where mask[i]:
    dst[i] = ~src[i]

vbcnt(src: vreg<N×T>, mask: preg<N×iK>, mode: Mode) → vreg<N×T>
  ∀i ∈ [0, N) where mask[i]:
    dst[i] = popcount(src[i])

vcls(src: vreg<N×T>, mask: preg<N×iK>, mode: Mode) → vreg<N×T>
  ∀i ∈ [0, N) where mask[i]:
    dst[i] = count_leading_sign_bits(src[i])
```

---

## 7. Transcendental Functions

```
vrec(src: vreg<N×T>, mask: preg<N×iK>, mode: Mode) → vreg<N×T>
  ∀i ∈ [0, N) where mask[i]:
    dst[i] = 1.0 / src[i]

vsqrt(src: vreg<N×T>, mask: preg<N×iK>, mode: Mode) → vreg<N×T>
  ∀i ∈ [0, N) where mask[i]:
    dst[i] = √src[i]

vrsqrt(src: vreg<N×T>, mask: preg<N×iK>, mode: Mode) → vreg<N×T>
  ∀i ∈ [0, N) where mask[i]:
    dst[i] = 1.0 / √src[i]

vexp(src: vreg<N×T>, mask: preg<N×iK>, mode: Mode) → vreg<N×T>
  ∀i ∈ [0, N) where mask[i]:
    dst[i] = e^src[i]

vln(src: vreg<N×T>, mask: preg<N×iK>, mode: Mode) → vreg<N×T>
  ∀i ∈ [0, N) where mask[i]:
    dst[i] = ln(src[i])
```

**A5 Supported Types:** f16, f32

---

## 8. Compare / Select Operations

### 8.1 Compare to Predicate

```
vcmp(src0: vreg<N×T>, src1: vreg<N×T>, mask: preg<N×iK>, op: CmpOp) → preg<N×iK>
  ∀i ∈ [0, N) where mask[i]:
    dst[i] = (src0[i] CmpOp src1[i]) ? 1 : 0

vcmps(src: vreg<N×T>, scalar: T, mask: preg<N×iK>, op: CmpOp) → preg<N×iK>
  ∀i ∈ [0, N) where mask[i]:
    dst[i] = (src[i] CmpOp scalar) ? 1 : 0

CmpOp: EQ, NE, LT, LE, GT, GE
```

### 8.2 Select (Blend)

```
vsel(src0: vreg<N×T>, src1: vreg<N×T>, sel: preg<N×iK>) → vreg<N×T>
  ∀i ∈ [0, N):
    dst[i] = sel[i] ? src0[i] : src1[i]

vselr(src0: vreg<N×T>, src1: vreg<N×T>, sel: preg<N×iK>) → vreg<N×T>
  ∀i ∈ [0, N):
    dst[i] = sel[i] ? src1[i] : src0[i]  // Reversed
```

### 8.3 ReLU Variants

```
vrelu(src: vreg<N×T>, mask: preg<N×iK>, mode: Mode) → vreg<N×T>
  ∀i ∈ [0, N) where mask[i]:
    dst[i] = max(src[i], 0)

vlrelu(src: vreg<N×T>, alpha: T, mask: preg<N×iK>, mode: Mode) → vreg<N×T>
  ∀i ∈ [0, N) where mask[i]:
    dst[i] = src[i] >= 0 ? src[i] : alpha * src[i]

vprelu(src: vreg<N×T>, alpha: vreg<N×T>, mask: preg<N×iK>, mode: Mode) → vreg<N×T>
  ∀i ∈ [0, N) where mask[i]:
    dst[i] = src[i] >= 0 ? src[i] : alpha[i] * src[i]
```

---

## 9. Reduction Operations

### 9.1 Group Reduction (vcgadd/vcgmax/vcgmin) — Per-DataBlock

These instructions perform **reduction within each 32B DataBlock** independently. The result appears in element 0 of each DataBlock, with remaining elements padded/zeroed.

```
vcgadd(src: vreg<N×T>, mask: preg<N×iK>, mode: Mode) → vreg<N×T>
  // Per-DataBlock sum reduction
  // For vreg<64×f32>: 8 DataBlocks × 8 elements each
  // Result: 8 sums in positions [0, 8, 16, 24, 32, 40, 48, 56]
  
  Let K = elements_per_datablock  // 8 for f32, 16 for f16, 32 for i8
  ∀g ∈ [0, 8):  // 8 DataBlocks
    sum = 0
    ∀i ∈ [0, K) where mask[g*K + i]:
      sum += src[g*K + i]
    dst[g*K + 0] = sum        // Result in first element
    dst[g*K + 1..K-1] = 0     // Padding

Example for vreg<64×f32>:
  Input:  [a0..a7 | a8..a15 | a16..a23 | ... | a56..a63]
           DB0      DB1       DB2              DB7
  Output: [Σa0..a7, 0,0,0,0,0,0,0 | Σa8..a15, 0,... | ...]
           ↑ sum of DB0             ↑ sum of DB1

vcgmax(src: vreg<N×T>, mask: preg<N×iK>, mode: Mode) → vreg<N×T>
  // Per-DataBlock max reduction
  ∀g ∈ [0, 8):
    maxVal = -∞
    ∀i ∈ [0, K) where mask[g*K + i]:
      maxVal = max(maxVal, src[g*K + i])
    dst[g*K + 0] = maxVal
    dst[g*K + 1..K-1] = 0

vcgmin(src: vreg<N×T>, mask: preg<N×iK>, mode: Mode) → vreg<N×T>
  // Per-DataBlock min reduction
  ∀g ∈ [0, 8):
    minVal = +∞
    ∀i ∈ [0, K) where mask[g*K + i]:
      minVal = min(minVal, src[g*K + i])
    dst[g*K + 0] = minVal
    dst[g*K + 1..K-1] = 0
```

**A5 Supported Types (vcgadd/vcgmax/vcgmin):** i16, u16, i32, u32, f16, f32

**DataBlock Size by Type:**

| Type | Elements/DataBlock | DataBlocks/vreg | Output Layout |
|------|-------------------|-----------------|---------------|
| i8/u8 | 32 | 8 | dst[0,32,64,96,128,160,192,224] |
| i16/u16/f16 | 16 | 8 | dst[0,16,32,48,64,80,96,112] |
| i32/u32/f32 | 8 | 8 | dst[0,8,16,24,32,40,48,56] |
| i64/u64 | 4 | 8 | dst[0,4,8,12,16,20,24,28] |

### 9.2 Full Vector Reduction (vcadd/vcmax/vcmin)

```
vcadd(src: vreg<N×T>, mask: preg<N×iK>, mode: Mode) → vreg<N×T>
  // Full vector sum reduction (across all elements)
  sum = 0
  ∀i ∈ [0, N) where mask[i]:
    sum += src[i]
  dst[0] = sum
  dst[1..N-1] = 0

vcmax(src: vreg<N×T>, mask: preg<N×iK>, order: Order) → (vreg<N×T>, vreg<N×u32>)
  // Find max value and index across full vector
  (maxVal, maxIdx) = argmax(src[0..N-1] where mask)
  
vcmin(src: vreg<N×T>, mask: preg<N×iK>, order: Order) → (vreg<N×T>, vreg<N×u32>)
  // Find min value and index across full vector
  (minVal, minIdx) = argmin(src[0..N-1] where mask)
```

**A5 Supported Types (vcadd):** i16, u16, i32, u32, f16, f32, i64, u64
**A5 Supported Types (vcmax/vcmin):** i16, u16, i32, u32, f16, f32

### 9.3 Prefix Sum (vcpadd)

```
vcpadd(src: vreg<N×T>, mask: preg<N×iK>, mode: Mode) → vreg<N×T>
  // Inclusive prefix sum (scan)
  ∀i ∈ [0, N) where mask[i]:
    dst[i] = Σ(src[0..i])
  
  Example for vreg<64×f32>:
    dst[0] = src[0]
    dst[1] = src[0] + src[1]
    dst[2] = src[0] + src[1] + src[2]
    ...
    dst[63] = src[0] + ... + src[63]
```

**A5 Supported Types:** f16, f32

---

## 10. Type Conversion

### 10.1 Float-Float Conversion

```
vcvt(src: vreg<N×T_src>, mask: preg<N×iK>, rnd: ROUND) → vreg<M×T_dst>
vcvtff(src: vreg<N×T_src>, mask: preg<N×iK>, rnd: ROUND) → vreg<M×T_dst>
  ∀i ∈ [0, min(N,M)) where mask[i]:
    dst[i] = convert(src[i], T_src → T_dst, rnd)

A5 Conversions:
  f32 ↔ f16
  f32 ↔ bf16
  f16 ↔ bf16

**Width-Changing Conversion Parameters (from TCvt.hpp):**

When converting between different bit-widths, `vcvt` takes additional parameters:

```
vcvt(dst, src, mask, rnd, RS_ENABLE, PART_EVEN)   // Process even-indexed elements
vcvt(dst, src, mask, rnd, RS_ENABLE, PART_ODD)    // Process odd-indexed elements
```

| Parameter | Description |
|-----------|-------------|
| `RS_ENABLE` | Enable round-saturate mode for narrowing conversions |
| `PART_EVEN` | Select even elements from deinterleaved input |
| `PART_ODD` | Select odd elements from deinterleaved input |

**Typical narrowing pattern (e.g., f32 → f16):**
```
// Load 2 vectors via DINTLV (deinterleave into even/odd)
vlds(v_in0, v_in1, src, offset, DINTLV_B32);
vcvt(v_out_even, v_in0, preg, R(), RS_ENABLE, PART_EVEN);
vcvt(v_out_odd,  v_in1, preg, R(), RS_ENABLE, PART_ODD);
vor(v_result, v_out_even, v_out_odd, preg);  // merge
```
```

### 10.2 Float-Integer Conversion

```
vcvtfi(src: vreg<N×T_float>, mask: preg<N×iK>, rnd: ROUND) → vreg<M×T_int>
  ∀i where mask[i]:
    dst[i] = round_to_int(src[i], rnd)

vcvtif(src: vreg<N×T_int>, mask: preg<N×iK>, rnd: ROUND) → vreg<M×T_float>
  ∀i where mask[i]:
    dst[i] = int_to_float(src[i])

ROUND modes:
  R → Round to nearest (ties to even)
  A → Round away from zero
  F → Floor (toward -∞)
  C → Ceiling (toward +∞)
  Z → Truncate (toward 0)

A5 Conversions:
  f16 → i16, i32
  f32 → i16, i32
  i16 → f16
  i32 → f32
  bf16 → i32
```

### 10.3 Pack / Unpack

```
vpack(src0: vreg<N×T_wide>, src1: vreg<N×T_wide>, part: Pos) → vreg<2N×T_narrow>
  // Narrowing pack

vsunpack(src: vreg<N×T_narrow>, part: Pos) → vreg<N/2×T_wide>
  // Sign-extending unpack

vzunpack(src: vreg<N×T_narrow>, part: Pos) → vreg<N/2×T_wide>
  // Zero-extending unpack
```

---

## 11. Data Rearrangement

### 11.1 Duplicate / Broadcast

```
vdup(scalar: T, mask: preg<N×iK>, mode: Mode) → vreg<N×T>
  ∀i ∈ [0, N) where mask[i]:
    dst[i] = scalar

vdupi(imm: i32, mask: preg<N×iK>) → vreg<N×T>
  // Immediate broadcast
```

### 11.2 Move

```
vmov(src: vreg<N×T>, mask: preg<N×iK>, mode: Mode) → vreg<N×T>
  ∀i ∈ [0, N) where mask[i]:
    dst[i] = src[i]
```

### 11.3 Interleave / Deinterleave (Register-to-Register)

```
vintlv(src0: vreg<N×T>, src1: vreg<N×T>) → vreg<N×T>
  dst = {src0[0], src1[0], src0[1], src1[1], ...}

vdintlv(src0: vreg<N×T>, src1: vreg<N×T>) → vreg<N×T>
  dst[0..N/2-1] = {src0[0], src0[2], src0[4], ...}  // Even
  dst[N/2..N-1] = {src0[1], src0[3], src0[5], ...}  // Odd
```

### 11.4 Slide

```
vslide(src0: vreg<N×T>, src1: vreg<N×T>, amt: i16) → vreg<N×T>
  // Concatenate and extract window
  if amt >= 0:
    dst[i] = (i >= amt) ? src0[i - amt] : src1[N - amt + i]

vsld(src: vreg<N×T>, amt: i16) → vreg<N×T>
  // Single-source slide (shift with zero fill)
```

### 11.5 Squeeze / Unsqueeze (Compress / Expand)

```
vsqz(src: vreg<N×T>, mask: preg<N×iK>, store: StoreMode) → vreg<N×T>
  // Compress: pack active lanes to front
  j = 0
  ∀i ∈ [0, N) where mask[i]:
    dst[j++] = src[i]
  dst[j..N-1] = 0

vusqz(mask: preg<N×iK>) → vreg<N×T>
  // Expand: scatter front elements to active positions
```

### 11.6 Gather (In-Register Permute)

```
vgather(src: vreg<N×T>, index: vreg<N×u32>) → vreg<N×T>
  ∀i ∈ [0, N):
    dst[i] = src[index[i] % N]
```

---

## 12. Fused Operations

### 12.1 Add/Sub + ReLU

```
vaddrelu(src0: vreg<N×T>, src1: vreg<N×T>, mask: preg<N×iK>) → vreg<N×T>
  ∀i ∈ [0, N) where mask[i]:
    dst[i] = max(src0[i] + src1[i], 0)

vsubrelu(src0: vreg<N×T>, src1: vreg<N×T>, mask: preg<N×iK>) → vreg<N×T>
  ∀i ∈ [0, N) where mask[i]:
    dst[i] = max(src0[i] - src1[i], 0)
```

### 12.2 AXPY

```
vaxpy(src0: vreg<N×T>, src1: vreg<N×T>, alpha: T, mask: preg<N×iK>) → vreg<N×T>
  ∀i ∈ [0, N) where mask[i]:
    dst[i] = alpha * src0[i] + src1[i]
```

### 12.3 Fused Add/Sub + ReLU + Convert (A5 Specific)

```
vaddreluconv_f322f16(src0: vreg<64×f32>, src1: vreg<64×f32>, mask: preg<64×i4>) → vreg<128×f16>
  ∀i ∈ [0, 64) where mask[i]:
    dst[i] = f32_to_f16(max(src0[i] + src1[i], 0))

vaddreluconv_f162s8(src0: vreg<128×f16>, src1: vreg<128×f16>, mask: preg<128×i2>) → vreg<256×i8>
vaddreluconv_s162s8(src0: vreg<128×i16>, src1: vreg<128×i16>, mask: preg<128×i2>) → vreg<256×i8>
vsubreluconv_vdeqs162b8(...)  // A5-specific variant
vmulconv_f162s8(src0: vreg<128×f16>, src1: vreg<128×f16>, mask: preg<128×i2>) → vreg<256×i8>
```

---

## 13. Special Operations (A5 Specific)

### 13.1 Sort

```
vmrgsort4(src0: vreg<N×T>, src1: vreg<N×T>, src2: vreg<N×T>, src3: vreg<N×T>, mask: preg<N×iK>) → vreg<N×T>
  // Merge-sort 4 input vectors
```

### 13.2 Transpose

```
vtranspose(src: vreg<N×T>, pattern: u32) → vreg<N×T>
  // In-register transpose with configurable pattern
```

### 13.3 NOP / Barriers

```
vnop()       // Vector pipeline NOP
vnopxn()     // Extended NOP

mem_bar(type: MEM_TYPE)
  MEM_TYPE:
    VV_ALL   → All vector-vector
    VST_VLD  → Vector store before load
    VLD_VST  → Vector load before store
```

---

## Appendix A: A5 ISA Support Summary

### Operations NOT Supported on A5

| Operation | Reason |
|-----------|--------|
| `vmul` i8/u8 | No 8-bit multiply |
| `vdiv` integer | FP-only division |
| `vabsdif` | Not available |
| `vmula` u32 | Limited MAC support |
| `vmadd` bf16 | Not available |
| `vadd3` | Not available |

### DataBlock (32B VL Lane) Summary

| Type | Elements/vreg | Elements/DataBlock | DataBlocks |
|------|--------------|-------------------|------------|
| i8/u8 | 256 | 32 | 8 |
| i16/u16/f16/bf16 | 128 | 16 | 8 |
| i32/u32/f32 | 64 | 8 | 8 |
| i64/u64 | 32 | 4 | 8 |

### Group Reduction Output Pattern (vcgadd/vcgmax/vcgmin)

For `vreg<64×f32>` with vcgadd:

```
Input:  [ DB0: 8 elements | DB1: 8 elements | ... | DB7: 8 elements ]
Output: [ Σ(DB0), 0,0,0,0,0,0,0 | Σ(DB1), 0,0,0,0,0,0,0 | ... | Σ(DB7), 0,... ]
         ↑                       ↑                             ↑
         [0]                     [8]                           [56]
```

Active elements after reduction: `dst[0], dst[8], dst[16], dst[24], dst[32], dst[40], dst[48], dst[56]`

---

## Appendix B: Microbenchmark ST Priority (A5)

### Tier 1: Core Compute

| ISA | Math | Types |
|-----|------|-------|
| `vadd` | `dst[i] = src0[i] + src1[i]` | i8-i64, f16, f32, bf16 |
| `vsub` | `dst[i] = src0[i] - src1[i]` | i8-i64, f16, f32, bf16 |
| `vmul` | `dst[i] = src0[i] * src1[i]` | i16-i32, f16, f32, bf16 |
| `vdiv` | `dst[i] = src0[i] / src1[i]` | f16, f32 |
| `vcvtfi` | `dst[i] = float_to_int(src[i])` | f16→i16/i32, f32→i16/i32 |
| `vexp` | `dst[i] = e^src[i]` | f16, f32 |
| `vsqrt` | `dst[i] = √src[i]` | f16, f32 |

### Tier 2: Memory Patterns

| ISA | Pattern |
|-----|---------|
| `vld NORM` | Contiguous |
| `vld BRC_*` | Broadcast |
| `vld DINTLV_*` | Deinterleave (dual load) |
| `vld UNPK_*` | Unpack (widen) |
| `vst INTLV_*` | Interleave (dual store) |
| `vst PK_*` | Pack (narrow) |
| `vgather2` | Indexed load |
| `vscatter` | Indexed store |

### Tier 3: Reduction

| ISA | Pattern |
|-----|---------|
| `vcgadd` | Per-DataBlock sum (8 independent sums) |
| `vcgmax` | Per-DataBlock max |
| `vcgmin` | Per-DataBlock min |
| `vcadd` | Full vector sum |
| `vcmax` | Full vector argmax |
| `vcpadd` | Prefix sum (scan) |

### Tier 4: Data Movement

| ISA | Pattern |
|-----|---------|
| `vintlv` | Register interleave |
| `vdintlv` | Register deinterleave |
| `vpack` | Narrowing pack |
| `vsunpack` | Sign-extending unpack |
| `vslide` | Slide/shift |
| `vsqz` | Compress by mask |

---
---

## Appendix C: i64/u64 Support Summary (A5 / C310-VEC)

> **⚠️ IMPORTANT**
>
> Most i64/u64 operations are **software-emulated** using `__VF_*_B64` macros:
> 1. 64-bit values split into 32-bit halves
> 2. 32-bit operations with carry/borrow chains
> 3. Results combined back to 64-bit
>
> This incurs performance overhead vs native 32-bit operations.

### Native i64/u64 Operations

Only **Load/Store** and **vmull** have true hardware support:

| Operation | i64 | u64 | Notes |
|-----------|-----|-----|-------|
| `vld` / `vst` | ✅ | ✅ | Native 64-bit memory path |
| `vlds` / `vsts` | ✅ | ✅ | Strided access |
| `vgather2` / `vscatter` | ✅ | ✅ | Indexed access |
| `vmull` (32→64 widening) | ✅ | ✅ | Native widening multiply |

### Software-Emulated i64/u64 Operations

| Operation | Implementation Macro |
|-----------|---------------------|
| `vadd` / `vsub` | `__VF_BINARY_OP_B64` |
| `vmul` | `__VF_VMUL_B64` |
| `vmax` / `vmin` | `__VF_MIN_MAX_B64` |
| `vcmp` | `__VF_VCMP_B64` |
| `vcadd` / `vcmax` / `vcmin` | `__VF_VCADD_B64` / `__VF_VCMAX_MIN_B64` |
| `vshl` / `vshr` | `__VF_VSHIFT_B64` |
| `vdiv` / `vmod` | `__VF_VDIV_B64` / `__VF_VMOD_B64` |

### NOT Available for i64/u64

| Operation | Reason |
|-----------|--------|
| `vcgadd` / `vcgmax` / `vcgmin` | Per-DataBlock reduction - 32-bit max |
| `vcpadd` | Prefix sum - f16/f32 only |
| Transcendentals | FP only |

### vmull — Native Widening Multiply (32×32→64)

```cpp
void vmull(vector_s32 &dst_lo, vector_s32 &dst_hi,
           vector_s32 src0, vector_s32 src1,
           vector_bool mask);
```

Semantics:
```
∀i ∈ [0, 64) where mask[i]:
  result_64bit = (i64)src0[i] * (i64)src1[i]
  dst_lo[i] = result_64bit[31:0]
  dst_hi[i] = result_64bit[63:32]
```

---

## Appendix D: Operations Summary by Data Type

| Operation | i8/u8 | i16/u16 | i32/u32 | i64/u64 | f16 | bf16 | f32 |
|-----------|-------|---------|---------|---------|-----|------|-----|
| **Load/Store** |
| vld/vst | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| vgather2 | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| **Arithmetic** |
| vadd/vsub | ✅ | ✅ | ✅ | ⚠️ᵉ | ✅ | ✅ | ✅ |
| vmul | ❌ | ✅ | ✅ | ⚠️ᵉ | ✅ | ✅ | ✅ |
| vdiv | ❌ | ❌ | ❌ | ⚠️ᵉ | ✅ | - | ✅ |
| vmull | - | - | ✅ | - | - | - | - |
| **Compare** |
| vcmp | ✅ | ✅ | ✅ | ⚠️ᵉ | ✅ | ✅ | ✅ |
| vmax/vmin | ✅ | ✅ | ✅ | ⚠️ᵉ | ✅ | ✅ | ✅ |
| **Reduction** |
| vcadd | - | ✅ | ✅ | ⚠️ᵉ | ✅ | - | ✅ |
| vcgadd | - | ✅ | ✅ | ❌ | ✅ | - | ✅ |
| **Transcendental** |
| vexp/vln | - | - | - | - | ✅ | - | ✅ |

**Legend:** ✅ = Native | ⚠️ᵉ = SW Emulated | ❌ = Not available | `-` = N/A

---

*Document Version: 3.2*
*Updated: 2026-03-21*
*Source: CANN 9.0.0-alpha.1 `__clang_cce_vector_intrinsics.h`*
*Architecture: Ascend A5 (NPU_ARCH 3101 / c310-vec)*
