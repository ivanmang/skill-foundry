# Hexagon HVX Vectorization: E2E Examples

Hexagon V73+ with HVX (Hexagon Vector eXtensions) — 128-byte vector registers, 32 × float32 per vector.

**Key:** V68 cost model often prefers scalar unroll; V73+ enables HVX vectorization.

---

## 1. Element-wise Add (HVX Vectorized)

### 1.1 C Source

```c
void eltwise_add(float* __restrict__ dst, 
                 const float* __restrict__ a, 
                 const float* __restrict__ b, 
                 int n) {
    for (int i = 0; i < n; i++) {
        dst[i] = a[i] + b[i];
    }
}
```

### 1.2 Compilation (V73 + HVX)

```bash
clang -target hexagon -mcpu=hexagonv73 -mhvx=v73 -mhvx-length=128B \
  -O3 -fvectorize -S -o eltwise_v73.s eltwise_add.c
```

**Vectorization remark:**
```
remark: vectorized loop (vectorization width: 32, interleaved count: 1)
```

### 1.3 LLVM IR (Vectorized)

```llvm
; Vector body - 32 floats per iteration
vector.body:
  %index = phi i64 [ 0, %vector.ph ], [ %index.next, %vector.body ]
  
  ; Load 32 floats from a[]
  %12 = getelementptr inbounds float, ptr %a, i64 %index
  %13 = load <32 x float>, ptr %12, align 4           ; HVX load
  
  ; Load 32 floats from b[]
  %14 = getelementptr inbounds float, ptr %b, i64 %index
  %15 = load <32 x float>, ptr %14, align 4           ; HVX load
  
  ; Vector add
  %16 = fadd <32 x float> %13, %15                    ; 32-wide SIMD
  
  ; Store 32 floats to dst[]
  %17 = getelementptr inbounds float, ptr %dst, i64 %index
  store <32 x float> %16, ptr %17, align 4            ; HVX store
  
  %index.next = add nuw i64 %index, 32
  %exit = icmp eq i64 %index.next, %n.vec
  br i1 %exit, label %middle.block, label %vector.body
```

**Key change:** `<32 x float>` — 32 floats = 128 bytes = 1 HVX vector register

### 1.4 Final Assembly (HVX)

```asm
eltwise_add:
// %bb.0:
	{
		p0 = cmp.gt(r3,#0); if (!p0.new) jump:nt .LBB0_11
	}
// %bb.1:
	{
		r4 = #0
		p0 = cmp.gtu(r3,#31); if (!p0.new) jump:t .LBB0_8  // n > 31?
	}
// %bb.2:                               // Vector setup
	{
		r4 = and(r3,##2147483616)       // n & ~31 (round down)
		v1 = vmemu(r1+#0)               // v1 = a[0:31]  (HVX LOAD)
	}
	{
		r8 = add(r1,#128)               // a + 128 (next vector)
		r7 = add(r2,#128)               // b + 128
		v0 = vmemu(r2+#0)               // v0 = b[0:31]  (HVX LOAD)
	}
	{
		r6 = lsr(r4,#5)                 // iterations = n/32
		r5 = add(r0,#128)               // dst + 128
		if (!cmp.gtu(r6.new,#1)) jump:t .LBB0_3
	}
// %bb.4:
	{
		r9 = add(r6,#-2)
		p0 = cmp.gtu(r6,#2)
		r6 = add(r8,#128)
		v2.qf32 = vadd(v1.sf,v0.sf)     // v2 = v1 + v0  (HVX FP ADD)
	}
	{
		loop0(.LBB0_5,r9)               // HW loop
		r8 = add(r7,#128)
		v1 = vmemu(r8+#0)               // prefetch next a[]
	}
	{
		r7 = add(r5,#128)
		r9 = r0
		v0 = vmemu(r7+#0)               // prefetch next b[]
	}
	{
		if (!p0) jump:nt .LBB0_6
		v2.sf = v2.qf32                 // convert qf32 -> sf
	}
	.p2align	4
.LBB0_5:                                // ===> HVX VECTOR LOOP
	{
		r9 = r5
		v3.qf32 = vadd(v1.sf,v0.sf)     // SLOT_XLANE: v3 = a + b
		vmemu(r9+#0) = v2               // SLOT_ST: store result
	}
	{
		r5 = r7
		r7 = add(r7,#128)
		v0 = vmemu(r8+#0)               // SLOT_LD: load b[]
	}
	{
		r8 = add(r8,#128)
		r6 = add(r6,#128)
		v1 = vmemu(r6+#0)               // SLOT_LD: load a[]
	}
	{
		nop
		v2.sf = v3.qf32                 // convert for next iter
	} :endloop0
// ... scalar cleanup for remainder ...
```

### 1.5 HVX Instructions Used

| Instruction | Slot | Description |
|-------------|------|-------------|
| `vmemu(r1+#0)` | CVI_LD | Unaligned vector load (128B) |
| `vmemu(r0+#0) = v2` | CVI_ST | Unaligned vector store |
| `v2.qf32 = vadd(v1.sf,v0.sf)` | CVI_VA | Vector FP add (QF32 format) |
| `v2.sf = v2.qf32` | CVI_VS | Convert QF32 → SF (single float) |

**QF32:** Hexagon's internal FP accumulator format with extra precision bits

### 1.6 Slot Utilization (HVX Loop)

| Packet | Scalar SLOT0-3 | CVI_LD | CVI_ST | CVI_VA/VS |
|--------|----------------|--------|--------|-----------|
| 1 | r9=r5 | - | vmemu= | vadd |
| 2 | r5=r7, r7+=128 | vmemu | - | - |
| 3 | r8+=, r6+= | vmemu | - | - |
| 4 | nop | - | - | v2.sf=qf32 |

**Throughput:** 32 floats per 4 packets = **8 floats/packet**

---

## 2. Element-wise Add + ReLU (HVX)

### 2.1 C Source

```c
void eltwise_add_relu(float* __restrict__ dst,
                      const float* __restrict__ a,
                      const float* __restrict__ b,
                      int n) {
    for (int i = 0; i < n; i++) {
        float sum = a[i] + b[i];
        dst[i] = sum > 0.0f ? sum : 0.0f;
    }
}
```

### 2.2 LLVM IR (Vectorized)

```llvm
vector.body:
  %13 = load <32 x float>, ptr %a.ptr              ; load a[0:31]
  %15 = load <32 x float>, ptr %b.ptr              ; load b[0:31]
  %16 = fadd <32 x float> %13, %15                 ; sum = a + b
  %17 = fcmp ogt <32 x float> %16, zeroinitializer ; mask = sum > 0
  %18 = select <32 x i1> %17, <32 x float> %16, <32 x float> zeroinitializer
  store <32 x float> %18, ptr %dst.ptr             ; store result
```

### 2.3 Final Assembly (HVX)

```asm
.LBB1_5:                                // HVX Loop
	{
		v2 = vmemu(r1+#0)               // load a[]
		v1 = vmemu(r2+#0)               // load b[]
	}
	{
		v3.qf32 = vadd(v2.sf,v1.sf)     // sum = a + b (QF32)
		v2 = vmemu(r9+#0)               // prefetch
	}
	{
		v3.sf = v3.qf32                 // QF32 → float
		v1 = vmemu(r8+#0)               // prefetch
	}
	{
		v3.sf = vmax(v3.sf,v0.sf)       // ReLU: max(sum, 0)  ← HVX VMAX!
		v2.qf32 = vadd(v2.sf,v1.sf)
	}
	{
		vmemu(r12+#0) = v3              // store result
		// ...
	}
:endloop0
```

**Key instruction:** `vmax(v3.sf, v0.sf)` — HVX max replaces scalar mux!

---

## 3. Reduce Sum (HVX Vectorized)

### 3.1 Requirement: `-ffast-math`

```bash
# Without -ffast-math:
remark: loop not vectorized: cannot prove it is safe to reorder 
        floating-point operations

# With -ffast-math:
remark: vectorized loop (vectorization width: 32, interleaved count: 2)
```

FP addition is not associative by IEEE standard. `-ffast-math` allows reordering.

### 3.2 C Source

```c
void reduce_sum_row(float* __restrict__ dst,
                    const float* __restrict__ src,
                    int rows, int cols) {
    for (int r = 0; r < rows; r++) {
        float sum = 0.0f;
        for (int c = 0; c < cols; c++) {
            sum += src[r * cols + c];
        }
        dst[r] = sum;
    }
}
```

### 3.3 LLVM IR (Vectorized Reduction)

```llvm
vector.body:
  %vec.phi = phi <32 x float> [ zeroinitializer, %entry ], [ %37, %vector.body ]
  %vec.phi2 = phi <32 x float> [ zeroinitializer, %entry ], [ %33, %vector.body ]
  
  ; Load 64 elements (2 x 32, interleaved)
  %26 = load <32 x float>, ptr %ptr1
  %27 = load <32 x float>, ptr %ptr2
  %30 = load <32 x float>, ptr %ptr3
  %31 = load <32 x float>, ptr %ptr4
  
  ; Accumulate (2 independent accumulators for ILP)
  %32 = fadd fast <32 x float> %30, %26      ; acc1 += chunk1
  %33 = fadd fast <32 x float> %31, %27      ; acc2 += chunk2
  
  ; Merge accumulators
  %37 = fadd fast <32 x float> %33, %32
  
  ; Horizontal reduction at loop end
  %38 = tail call fast float @llvm.vector.reduce.fadd.v32f32(
          float -0.0, <32 x float> %37)
```

**Key intrinsic:** `llvm.vector.reduce.fadd.v32f32` — reduces 32 floats to 1

### 3.4 Final Assembly (Reduction)

```asm
.LBB0_5:                                // Inner vector loop
	{
		v3 = vmem(r15+#1)               // load chunk1
		v4 = vmem(r15+#0)               // load chunk2
	}
	{
		v7.qf32 = vadd(v7.sf,v0.sf)     // acc1 += chunk
		v4 = vmem(r11+#0)
	}
	{
		v5.qf32 = vadd(v5.sf,v6.sf)     // acc2 += chunk
		// ...
	}
	// ... more accumulation ...
:endloop0

// --- Horizontal reduction (tree) ---
	{
		v3.qf32 = vadd(v26.sf,v3.sf)    // merge accumulators
	}
	{
		v3.sf = v3.qf32
	}
	{
		v3.qf32 = vadd(v3.sf,v27.sf)    // pairwise add
	}
	{
		v3.sf = v3.qf32
	}
	{
		v3.qf32 = vadd(v3.sf,v28.sf)    // continue tree
	}
	// ... log2(32) = 5 stages of reduction ...
	{
		r0 = vextract(v3,r0)            // extract final scalar
	}
```

**Reduction strategy:** 
1. Vector loop with multiple accumulators (ILP)
2. Merge accumulators
3. Tree reduction via pairwise `vadd`
4. `vextract` to get final scalar

---

## 4. Reduce Max (HVX)

### 4.1 LLVM IR

```llvm
%97 = tail call fast float @llvm.vector.reduce.fmax.v32f32(<32 x float> %96)
```

### 4.2 Assembly

```asm
	{
		v1.sf = vmax(v1.sf, v2.sf)      // pairwise max
	}
	{
		v1.sf = vmax(v1.sf, v3.sf)
	}
	// ... tree reduction ...
	{
		r0 = sfmax(r0, r1)              // final scalar max
	}
```

---

## 5. Comparison: V68 vs V73

| Aspect | V68 (scalar) | V73 (HVX) |
|--------|--------------|-----------|
| **Width** | 1 float/op | 32 float/op |
| **Loop body** | 8 scalar packets | 4 HVX packets |
| **Throughput** | ~2 floats/cycle | ~8 floats/cycle |
| **Reduction** | Serial chain | Tree + vextract |
| **ReLU** | `mux(p0,r,0)` | `vmax(v,v0)` |

**Why V68 didn't vectorize:**
- Cost model deemed HVX setup overhead > benefit
- Small loop bodies, unknown trip count
- V73 has improved cost model + newer HVX features

---

## 6. HVX Slot Summary

| Slot | Pipeline | Example Instructions |
|------|----------|---------------------|
| **CVI_LD** | Vector Load | `vmem`, `vmemu` |
| **CVI_ST** | Vector Store | `vmem =`, `vmemu =` |
| **CVI_MPY0/1** | Vector Multiply | `vmpy`, `vmpyacc` |
| **CVI_SHIFT** | Vector Shift | `vasl`, `vasr`, `vlsr` |
| **CVI_XLANE** | Cross-Lane | `vdeal`, `vshuff`, `vror` |
| **CVI_VA** | Vector ALU | `vadd`, `vsub`, `vmax`, `vmin` |
| **CVI_VS** | Vector Shift | Format conversion |

**Packet can issue:** 1 scalar packet (4 slots) + multiple CVI ops

---

## 7. Files on pto-b10

```
~/hexagon_ir_analysis/
├── eltwise_add.c
├── eltwise_v73.s          # HVX vectorized
├── eltwise_v73.ll         # LLVM IR with <32 x float>
├── reduce_sum.c
├── reduce_v73_fast.s      # HVX with -ffast-math
├── reduce_v73_fast.ll     # Shows llvm.vector.reduce.fadd
└── broadcast_mul.c
```

**Commands:**
```bash
# V73 + HVX vectorization
clang -target hexagon -mcpu=hexagonv73 -mhvx=v73 -mhvx-length=128B \
  -O3 -fvectorize -S -o output.s input.c

# For reductions (requires reordering permission)
clang ... -ffast-math ...

# Show vectorization decisions
clang ... -Rpass=loop-vectorize -Rpass-analysis=loop-vectorize ...
```
