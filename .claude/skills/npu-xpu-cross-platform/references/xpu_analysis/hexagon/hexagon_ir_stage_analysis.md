# Hexagon VLIW Compilation: IR Stage Analysis for AI Workloads

This document analyzes how Hexagon LLVM compiles typical AI workloads (eltwise, broadcast, reduce, softmax) through each compilation stage.

**Environment:**
- LLVM 18.1.3 on pto-b10 (aarch64)
- Target: hexagon-v68 with HVX (128B)
- Optimization: -O3

---

## 1. Workload Overview

| Workload | Pattern | Characteristics |
|----------|---------|-----------------|
| **eltwise_add** | `dst[i] = a[i] + b[i]` | Parallel, no dependencies |
| **eltwise_add_relu** | `dst[i] = max(0, a[i]+b[i])` | Parallel + conditional |
| **broadcast_scalar_mul** | `dst[i] = src[i] * scalar` | Scalar broadcast |
| **broadcast_bias_add** | `out[b,c,s] = in[b,c,s] + bias[c]` | Axis broadcast |
| **reduce_sum_row** | `dst[r] = sum(src[r,:])` | Reduction loop |
| **reduce_max_row** | `dst[r] = max(src[r,:])` | Reduction + conditional |
| **softmax** | `dst = exp(x-max)/sum(exp(x-max))` | reduce + eltwise + broadcast |

---

## 2. Stage-by-Stage IR Analysis

### 2.1 Stage 1: LLVM IR (After Clang Frontend)

**Command:**
```bash
clang -target hexagon -mcpu=hexagonv68 -mhvx=v68 -mhvx-length=128B \
  -O3 -S -emit-llvm -o eltwise_add.ll eltwise_add.c
```

**eltwise_add (simplified):**
```llvm
define void @eltwise_add(ptr %dst, ptr %a, ptr %b, i32 %n) {
entry:
  %cmp = icmp sgt i32 %n, 0
  br i1 %cmp, label %for.body.preheader, label %exit

for.body:
  %i = phi i32 [ %i.next, %for.body ], [ 0, %for.body.preheader ]
  %a.ptr = getelementptr inbounds float, ptr %a, i32 %i
  %a.val = load float, ptr %a.ptr, align 4
  %b.ptr = getelementptr inbounds float, ptr %b, i32 %i
  %b.val = load float, ptr %b.ptr, align 4
  %sum = fadd float %a.val, %b.val           ; Core operation
  %dst.ptr = getelementptr inbounds float, ptr %dst, i32 %i
  store float %sum, ptr %dst.ptr, align 4
  %i.next = add nuw nsw i32 %i, 1
  %exit.cmp = icmp eq i32 %i.next, %n
  br i1 %exit.cmp, label %exit, label %for.body
}
```

**Key observations:**
- Loop structure preserved
- Single-element operations (scalar LLVM IR)
- No VLIW structure yet

---

### 2.2 Stage 2: After Loop Unrolling

At -O3, LLVM unrolls the loop 8x:

```llvm
for.body.unrolled:
  %i = phi i32 [ %i.next, %for.body.unrolled ], [ 0, %entry ]
  
  ; Iteration 0
  %a0 = load float, ptr %a.ptr.0
  %b0 = load float, ptr %b.ptr.0
  %sum0 = fadd float %a0, %b0
  store float %sum0, ptr %dst.ptr.0
  
  ; Iteration 1
  %idx1 = or disjoint i32 %i, 1
  %a1 = load float, ptr %a.ptr.1
  %b1 = load float, ptr %b.ptr.1
  %sum1 = fadd float %a1, %b1
  store float %sum1, ptr %dst.ptr.1
  
  ; ... iterations 2-7 ...
  
  %i.next = add nuw nsw i32 %i, 8
  br ...
```

**Vectorization remark:**
```
remark: the cost-model indicates that vectorization is not beneficial
remark: interleaved loop (interleaved count: 2)
```

The cost model decided HVX vectorization isn't worth it for simple float ops — it uses **interleaving** instead.

---

### 2.3 Stage 3: Machine IR (Pre-Scheduling)

After instruction selection, before scheduling:

```
bb.3 (loop body):
  $r8 = L2_loadri_io $r7, -16    ; load a[i+0]
  $r9 = L2_loadri_io $r6, -28    ; load b[i+0]
  $r13 = L2_loadri_io $r6, -24   ; load a[i+1]
  $r14 = L2_loadri_io $r7, -8    ; load b[i+1]
  ...
  $r8 = F2_sfadd $r8, $r9        ; sum[0] = a[0] + b[0]
  $r14 = F2_sfadd $r14, $r15     ; sum[1] = a[1] + b[1]
  ...
  S2_storeri_io $r3, -28, $r8   ; store dst[i+0]
  ...
```

**Key Hexagon instructions:**
| Instruction | Class | Slot | Description |
|-------------|-------|------|-------------|
| `L2_loadri_io` | Load | SLOT0-1 | Load word with immediate offset |
| `F2_sfadd` | ALU32 | SLOT0-3 | Single-precision float add |
| `S2_storeri_io` | Store | SLOT0 | Store word with immediate offset |

---

### 2.4 Stage 4: After Machine Scheduling

The scheduler reorders instructions to maximize ILP:

```
; Before: sequential load-compute-store
L2_loadri_io    ; load a[0]
L2_loadri_io    ; load b[0]
F2_sfadd        ; compute
S2_storeri_io   ; store

; After: interleaved for latency hiding
L2_loadri_io    ; load a[0]
L2_loadri_io    ; load b[0]
L2_loadri_io    ; load a[1]  ← Interleaved
L2_loadri_io    ; load b[1]
F2_sfadd        ; compute sum[0] (latency filled)
...
```

---

### 2.5 Stage 5: After Hexagon Packetizer

**This is where VLIW bundles (packets) are formed.**

```asm
bb.3 (loop, packetized):
  BUNDLE {
    $r8 = L2_loadri_io $r7, -16    ; SLOT1: load a[i]
    $r5 = nuw nsw A2_addi $r5, 8   ; SLOT2: i += 8
    $r9 = L2_loadri_io $r6, -28    ; SLOT0: load b[i]
  }
  BUNDLE {
    $r13 = L2_loadri_io $r6, -24   ; SLOT0: load
    $r14 = L2_loadri_io $r7, -8    ; SLOT1: load
  }
  BUNDLE {
    $r15 = L2_loadri_io $r6, -20
    $r8 = F2_sfadd $r8, killed $r9  ; SLOT0: compute sum[0]
    $r10 = L2_loadri_io $r6, -16
  }
  BUNDLE {
    $r11 = L2_loadri_io $r7, 0
    S2_storeri_io $r3, -28, killed $r8  ; SLOT0: store result
  }
  ...
  BUNDLE {
    S2_storeri_io $r3, 0, killed $r19
    $r3 = A2_addi $r3, 32          ; pointer bump
    $r7 = A2_addi $r7, 32
    ENDLOOP0                        ; HW loop end
  }
```

**Packet structure analysis:**

| Packet | SLOT0 | SLOT1 | SLOT2 | SLOT3 |
|--------|-------|-------|-------|-------|
| 1 | load b[i] | load a[i] | i += 8 | - |
| 2 | load | load | - | - |
| 3 | sfadd | load | load | - |
| 4 | store | load | - | - |

**Key features:**
- Up to 4 instructions per packet
- Load-compute overlap (latency hiding)
- `ENDLOOP0` — hardware loop (zero-overhead)

---

## 3. Reduce Operation Analysis

**reduce_sum_row** has more complex scheduling due to data dependencies:

```c
float sum = 0.0f;
for (int c = 0; c < cols; c++) {
    sum += src[r * cols + c];  // RAW dependency!
}
```

**Packetized output:**
```asm
.LBB0_3:
  BUNDLE {
    $r8 = L2_loadri_io $r7, -16    ; load src[i]
    $r9 = L2_loadri_io $r7, -12    ; load src[i+1]
  }
  BUNDLE {
    $r10 = L2_loadri_io $r7, -8
    $r12 = sfadd $r8, $r12         ; sum += src[i]
  }
  BUNDLE {
    $r11 = L2_loadri_io $r7, -4
    $r12 = sfadd $r12, $r9         ; sum += src[i+1] (chained)
  }
  ...
  ENDLOOP0
```

**Dependency chain:**
```
load[i] ─→ sfadd ─→ load[i+1] ─→ sfadd ─→ ...
           │                      │
           └──────── sum ────────┘
           (must serialize adds!)
```

The scheduler **interleaves loads** to hide latency, but **sfadd must serialize** due to accumulator dependency.

---

## 4. Softmax Analysis (Complex)

Softmax combines three patterns:
1. **Reduce max** (find row maximum)
2. **Eltwise** (exp(x - max))
3. **Reduce sum** (sum of exp)
4. **Broadcast** (divide by sum)

**Generated code structure:**

```asm
softmax_row:
  ; === Phase 1: Reduce Max ===
  $r0 = memw($r21)              ; max = src[0]
  loop0(.Lmax_loop, $r_cols)
.Lmax_loop:
  $r5 = memw($r_src++)          ; load src[c]
  p0 = sfcmp.gt($r5, $r0)       ; src[c] > max?
  if (p0) $r0 = $r5             ; conditional max update
  ENDLOOP0
  
  ; === Phase 2: Exp + Sum ===
  $r_sum = #0
  loop0(.Lexp_loop, $r_cols)
.Lexp_loop:
  $r_val = memw($r_src++)
  $r_diff = sfsub($r_val, $r_max)  ; x - max
  ; ... fast_exp Taylor series ...
  $r_exp = ...
  memw($r_dst++) = $r_exp
  $r_sum = sfadd($r_sum, $r_exp)
  ENDLOOP0
  
  ; === Phase 3: Broadcast Divide ===
  $r_inv = sfdiv($r_one, $r_sum)   ; 1/sum
  loop0(.Ldiv_loop, $r_cols)
.Ldiv_loop:
  $r_val = memw($r_dst)
  $r_val = sfmpy($r_val, $r_inv)   ; val * inv_sum
  memw($r_dst++) = $r_val
  ENDLOOP0
```

**Key observations:**
- Three separate loops (not fused due to dependencies)
- Conditional update for max uses predicated register move
- Hardware loops for all three phases

---

## 5. Slot Utilization Summary

| Workload | Packets/Iter | Avg Slots/Packet | Bottleneck |
|----------|--------------|------------------|------------|
| eltwise_add | 4-5 | 2.5-3 | Load bandwidth |
| reduce_sum | 3-4 | 2.0 | Accumulator dependency |
| reduce_max | 4-5 | 2.0 | Conditional branch |
| softmax | ~15 | 2.2 | Mixed |

**Why not HVX?**
The cost model determined that for simple float32 ops:
- HVX setup overhead > benefit for small/medium arrays
- Scalar unroll+interleave achieves good ILP
- HVX would need alignment guarantees

---

## 6. Key Hexagon Features Demonstrated

### 6.1 Hardware Loops
```asm
loop0(.Lloop, $r_count)  ; Setup loop (no branch overhead)
.Lloop:
  ...
  ENDLOOP0               ; Decrement + branch in slot
```

### 6.2 Predicated Instructions
```asm
p0 = sfcmp.gt($r5, $r0)     ; Compare
if (p0) $r0 = $r5           ; Conditional move (no branch)
```

### 6.3 Post-Increment Addressing
```asm
$r_val, $r_ptr = L2_loadri_pi $r_ptr, 4  ; Load + ptr += 4
```

### 6.4 Packet Structure
```asm
{                           ; Packet start
  $r0 = memw($r1)           ; SLOT0: Load
  $r2 = add($r3, $r4)       ; SLOT2: ALU
  $r5 = mpy($r6, $r7)       ; SLOT3: Multiply
}                           ; Packet end (all issue together)
```

---

## 7. Files Generated

```
~/hexagon_ir_analysis/
├── eltwise_add.c          # Source
├── eltwise_add.ll         # LLVM IR
├── eltwise_add.s          # Scalar ASM
├── eltwise_add_hvx.s      # HVX attempt (scalar fallback)
├── broadcast_mul.c
├── reduce_sum.c
├── reduce_sum.s
├── softmax_nomath.c
├── softmax.ll
└── softmax.s
```

---

## 8. Comparison Points for TPC

| Aspect | Hexagon | TPC |
|--------|---------|-----|
| **Unroll** | Auto (LLVM) | Explicit in TPC-C |
| **Packet Width** | 4 scalar + 6 HVX | 4 fixed (LD/SPU/VPU/ST) |
| **Loop Construct** | HW loop (ENDLOOP) | LOOP/LOOPEND |
| **Predication** | Per-instruction (.new) | Per-VPU-lane |
| **Accumulator** | General register | Dedicated ACC tile |
| **Reduce** | Scalar loop | Tree reduction in VPU |
