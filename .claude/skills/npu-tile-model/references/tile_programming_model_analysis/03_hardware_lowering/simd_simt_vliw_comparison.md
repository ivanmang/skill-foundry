# Hardware Lowering: SIMD, SIMT, VLIW Comparison

How tile operations map to different hardware execution models.

---

## 1. Three Execution Models

```
┌─────────────────────────────────────────────────────────────────────────┐
│                           SIMD (CPU/SVE)                                │
│  Single instruction, multiple data lanes, OOO core handles scheduling  │
│  ┌────┬────┬────┬────┬────┬────┬────┬────┐                             │
│  │ D0 │ D1 │ D2 │ D3 │ D4 │ D5 │ D6 │ D7 │  ← 8 lanes, 1 instruction   │
│  └────┴────┴────┴────┴────┴────┴────┴────┘                             │
└─────────────────────────────────────────────────────────────────────────┘

┌─────────────────────────────────────────────────────────────────────────┐
│                           SIMT (GPU)                                    │
│  32 threads (warp) execute same instruction, HW handles divergence     │
│  ┌────┬────┬────┬────┐ ... ┌────┬────┬────┬────┐                       │
│  │ T0 │ T1 │ T2 │ T3 │     │T28 │T29 │T30 │T31 │  ← 32 threads, 1 PC   │
│  └────┴────┴────┴────┘     └────┴────┴────┴────┘                       │
└─────────────────────────────────────────────────────────────────────────┘

┌─────────────────────────────────────────────────────────────────────────┐
│                           VLIW (TPC/Hexagon)                            │
│  Compiler bundles independent ops, HW executes bundle in parallel      │
│  ┌────────┬────────┬────────┬────────┐                                 │
│  │  LOAD  │  SPU   │  VPU   │ STORE  │  ← 4 slots, 1 cycle             │
│  └────────┴────────┴────────┴────────┘                                 │
└─────────────────────────────────────────────────────────────────────────┘
```

---

## 2. Tile → Hardware Mapping

### 2.1 Tile Load

```python
tile_A = TILE_LOAD(mem[i:i+M, j:j+N])
```

| Model | Lowering | Notes |
|-------|----------|-------|
| **SIMD (AVX-512)** | Loop of `vmovups` | 64B per load, unroll for tile |
| **SIMT (CUDA)** | `cp.async` / TMA | Warp-cooperative, async to SMEM |
| **VLIW (TPC)** | `LD_TNSR` | Tensor load to local memory |

### 2.2 Tile Compute (GEMM)

```python
tile_C = TILE_MMA(tile_A, tile_B, tile_C)
```

| Model | Lowering | Notes |
|-------|----------|-------|
| **SIMD (AMX)** | `TDPBF16PS` | 16×16 tile in AMX regs |
| **SIMT (Tensor Core)** | `mma.sync` | 16×8×16 fragments |
| **VLIW (Gaudi)** | Feed to MME | External cube unit |

### 2.3 Tile Store

```python
TILE_STORE(mem[i:i+M, j:j+N], tile_C)
```

| Model | Lowering | Notes |
|-------|----------|-------|
| **SIMD** | Loop of `vmovntps` | Non-temporal for large tiles |
| **SIMT** | `cp.async` / direct | Coalesced writes |
| **VLIW** | `ST_TNSR` | Tensor store from local mem |

---

## 3. Scheduling Differences

### 3.1 SIMD + OOO (x86/ARM)

**Hardware does scheduling:**
```
Compiler emits:         Hardware reorders:
  load A[0]               load A[0]  ─┐
  load B[0]               load A[1]   │ parallel
  mul A[0], B[0]          load B[0]   │ loads
  load A[1]               load B[1]  ─┘
  load B[1]               mul A[0], B[0] ─┐ parallel
  mul A[1], B[1]          mul A[1], B[1] ─┘ muls
```

**Compiler responsibility:**
- Register allocation
- Instruction selection
- Loop unrolling (expose ILP)
- **NOT:** Instruction ordering (OOO handles it)

### 3.2 SIMT (GPU)

**Warp scheduler does interleaving:**
```
Warp 0: load A[0:32]   → stall (memory latency)
Warp 1: load A[32:64]  → stall
Warp 2: load A[64:96]  → stall
...
Warp 0: compute        ← memory arrived
Warp 1: compute
```

**Compiler responsibility:**
- Register pressure (occupancy)
- Shared memory allocation
- Barrier placement
- **NOT:** Cross-warp scheduling (HW warp scheduler)

### 3.3 VLIW

**Compiler does ALL scheduling:**
```
Cycle 0: { LOAD A[0]; NOP; NOP; NOP }
Cycle 1: { LOAD A[1]; NOP; NOP; NOP }
Cycle 2: { LOAD B[0]; NOP; NOP; NOP }
Cycle 3: { LOAD B[1]; MUL A[0],B[0]; NOP; NOP }  ← A[0] ready
Cycle 4: { NOP; MUL A[1],B[1]; NOP; NOP }
```

**Compiler responsibility:**
- **EVERYTHING:** Instruction ordering, resource binding, latency hiding
- NOPs for unavailable data
- Explicit parallelism in bundles

---

## 4. Register Renaming (OOO vs Explicit)

### 4.1 OOO Renaming (x86/ARM)

```asm
; Architectural: only 16 registers
; Physical: 192+ registers (hidden)

mov rax, [mem1]    ; rax → P47 (physical)
mov rbx, [mem2]    ; rbx → P48
add rax, rbx       ; P49 = P47 + P48
mov rax, [mem3]    ; rax → P50 (new mapping!)
                   ; No WAW hazard - different physical regs
```

**Benefit:** Compiler can reuse architectural registers freely.

### 4.2 VLIW (No Renaming)

```asm
; All registers are physical - no renaming!

LD R0, [mem1]      ; Cycle 0
LD R1, [mem2]      ; Cycle 1
ADD R2, R0, R1     ; Cycle 5 (after LD latency)
LD R0, [mem3]      ; Cycle 5 - WAW with first LD!
                   ; Compiler must ensure R0 not needed
```

**Compiler must:**
- Track live ranges explicitly
- Avoid WAW hazards
- Spill when out of registers

---

## 5. DSA Units Mapping

### 5.1 Tensor/Cube Units

```
┌─────────────────────────────────────────┐
│           Systolic Array (MXU)          │
│  A tiles enter left, B tiles enter top  │
│  Results accumulate and exit bottom     │
│                                         │
│     B[0] B[1] B[2] B[3]                 │
│       ↓   ↓   ↓   ↓                     │
│  A[0]→[■]→[■]→[■]→[■]→                  │
│  A[1]→[■]→[■]→[■]→[■]→                  │
│  A[2]→[■]→[■]→[■]→[■]→                  │
│  A[3]→[■]→[■]→[■]→[■]→ C out            │
└─────────────────────────────────────────┘
```

**Push/Pop Interface:**
```python
# Software view
mxu.push_left(tile_A)   # Feed A into systolic array
mxu.push_top(tile_B)    # Feed B into systolic array
tile_C = mxu.pop()      # Get result after pipeline drain
```

**Compiler generates:**
```
PUSH_L1  A_addr, tile_shape
PUSH_L0  B_addr, tile_shape
WAIT     MXU_LATENCY
POP_ACC  C_addr
```

### 5.2 TMA (Tensor Memory Accelerator)

```python
# High-level
tile = TMA_LOAD(gmem_ptr, coords, tile_shape)

# Hardware does:
# 1. Address calculation (strided, tiled layouts)
# 2. Async copy to shared memory
# 3. Swizzling for bank-conflict-free access
```

### 5.3 Transpose Unit

```python
# Many DSAs have dedicated transpose hardware
tile_AT = TRANSPOSE(tile_A)

# Maps to:
# - GPU: Shared memory transpose via different access pattern
# - TPU: Dedicated transpose unit
# - TPC: TRANSPOSE instruction
```

---

## 6. Layout & Bank Conflicts

### 6.1 The Problem

```
SRAM banks (8 banks, 8-byte interleave):
┌──────┬──────┬──────┬──────┬──────┬──────┬──────┬──────┐
│Bank 0│Bank 1│Bank 2│Bank 3│Bank 4│Bank 5│Bank 6│Bank 7│
├──────┼──────┼──────┼──────┼──────┼──────┼──────┼──────┤
│ 0-7  │ 8-15 │16-23 │24-31 │32-39 │40-47 │48-55 │56-63 │ Row 0
│64-71 │72-79 │80-87 │88-95 │96-103│...   │...   │...   │ Row 1
└──────┴──────┴──────┴──────┴──────┴──────┴──────┴──────┘

Thread 0 reads addr 0  → Bank 0  ─┐
Thread 1 reads addr 64 → Bank 0  ─┤ CONFLICT! Same bank
Thread 2 reads addr 128→ Bank 0  ─┘ Serialized access
```

### 6.2 Swizzling Solution

```
Original linear layout:    Swizzled layout:
T0→[0]  T1→[64]            T0→[0]   T1→[72]
T2→[128] T3→[192]          T2→[144] T3→[216]
↓ All hit Bank 0           ↓ Different banks!

Swizzle function:
addr' = addr ^ ((addr >> 6) << 3)  // XOR row bits into bank bits
```

### 6.3 Compiler Handling

| Approach | When | Who |
|----------|------|-----|
| **Static layout** | Shape known | Compiler picks conflict-free |
| **Swizzle pattern** | Regular access | Hardware or compiler inserts |
| **Padding** | Simple fix | Compiler adds dummy elements |
| **Access reorder** | Flexible | Scheduler avoids conflicts |

---

## 7. Compile-Time vs Runtime

### 7.1 Known at Compile Time

| Property | Optimization |
|----------|--------------|
| Tile shape | Unroll exactly, allocate registers |
| Loop bounds | Peel, vectorize, parallelize |
| Memory layout | Conflict-free access pattern |
| Sparsity pattern | Skip computation, specialized kernel |

### 7.2 Runtime Uncertainty

| Property | Handling |
|----------|----------|
| Variable shape | Guards + JIT or multi-version |
| Cache misses | Prefetch, latency hiding (OOO/warps) |
| Bank conflicts | Conservative padding or HW stall |
| Spill to memory | VLIW: explicit spill code |

### 7.3 Example: Dynamic Shape

```python
# Compile time: generate 3 versions
if N % 128 == 0:
    kernel_128(...)  # Fully optimized
elif N % 64 == 0:
    kernel_64(...)   # Partial unroll
else:
    kernel_generic(...)  # Loop with bounds check
```

---

## 8. Summary Comparison

| Aspect | SIMD+OOO | SIMT | VLIW |
|--------|----------|------|------|
| **Scheduling** | Hardware | Warp scheduler | Compiler |
| **Register file** | Renamed | Per-thread | Physical |
| **Latency hiding** | OOO reorder | Warp switching | Software pipeline |
| **Bank conflict** | HW stall | Swizzle+pad | Compiler schedule |
| **Parallelism** | ILP | Thread-level | Bundle slots |
| **Compiler effort** | Low | Medium | High |
| **HW complexity** | High | Medium | Low |
