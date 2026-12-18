# Hexagon VLIW Compilation: End-to-End Examples

Complete compilation flow from C source → LLVM IR → Machine IR → Final ASM for AI workloads.

---

## Example 1: Reduce Sum (Row-wise Reduction)

### 1.1 C Source Code

```c
// reduce_sum.c - Row-wise sum reduction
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

**Characteristics:**
- Outer loop: parallel (each row independent)
- Inner loop: **reduction** (accumulator dependency chain)

---

### 1.2 LLVM IR (After Frontend + O3 Optimization)

```bash
clang -target hexagon -mcpu=hexagonv68 -O3 -S -emit-llvm -o reduce_sum.ll reduce_sum.c
```

**Key section (inner loop, 8x unrolled):**

```llvm
; Inner reduction loop - unrolled 8x
28:                                               ; preds = %23, %28
  %29 = phi i32 [ %63, %28 ], [ 0, %23 ]           ; loop index
  %30 = phi float [ %62, %28 ], [ 0.0, %23 ]       ; accumulator (sum)
  
  ; Load 8 elements
  %32 = getelementptr float, ptr %27, i32 %29
  %33 = load float, ptr %32, align 4              ; src[i+0]
  %34 = fadd float %30, %33                       ; sum += src[i+0]
  
  %35 = or disjoint i32 %29, 1                    ; i+1 via OR (faster)
  %36 = getelementptr float, ptr %27, i32 %35
  %37 = load float, ptr %36, align 4              ; src[i+1]
  %38 = fadd float %34, %37                       ; sum += src[i+1]
  
  %39 = or disjoint i32 %29, 2
  %40 = getelementptr float, ptr %27, i32 %39
  %41 = load float, ptr %40, align 4              ; src[i+2]
  %42 = fadd float %38, %41                       ; sum += src[i+2]
  
  ; ... iterations 3-6 ...
  
  %59 = or disjoint i32 %29, 7
  %60 = getelementptr float, ptr %27, i32 %59
  %61 = load float, ptr %60, align 4              ; src[i+7]
  %62 = fadd float %58, %61                       ; sum += src[i+7]
  
  %63 = add nuw nsw i32 %29, 8                    ; i += 8
  %65 = icmp eq i32 %64, %15                      ; loop exit check
  br i1 %65, label %66, label %28
```

**Key observations:**
1. Loop unrolled 8x automatically
2. `phi` nodes for accumulator — creates **dependency chain**
3. Sequential `fadd` — each depends on previous result
4. `or disjoint` used instead of `add` for offset (optimization)

---

### 1.3 Machine IR (After Instruction Selection, Before Scheduling)

```bash
llc -mtriple=hexagon -mcpu=hexagonv68 -print-before=machine-scheduler reduce_sum.ll
```

```
bb.28 (inner loop):
  liveins: $r3, $r6, $r7
  
  ; Load operations (independent)
  $r8 = L2_loadri_io $r3, -16     ; load src[i+0]
  $r9 = L2_loadri_io $r3, -12     ; load src[i+1]
  $r12 = L2_loadri_io $r3, -8     ; load src[i+2]
  $r13 = L2_loadri_io $r3, -4     ; load src[i+3]
  $r14 = L2_loadri_io $r3, 0      ; load src[i+4]
  $r15 = L2_loadri_io $r3, 4      ; load src[i+5]
  $r16 = L2_loadri_io $r3, 8      ; load src[i+6]
  $r17 = L2_loadri_io $r3, 12     ; load src[i+7]
  
  ; Accumulate (sequential dependency!)
  $r6 = F2_sfadd $r6, $r8         ; sum += src[i+0]
  $r6 = F2_sfadd $r6, $r9         ; sum += src[i+1]  ← depends on above!
  $r6 = F2_sfadd $r6, $r12        ; sum += src[i+2]
  $r6 = F2_sfadd $r6, $r13        ; sum += src[i+3]
  $r6 = F2_sfadd $r6, $r14        ; sum += src[i+4]
  $r6 = F2_sfadd $r6, $r15        ; sum += src[i+5]
  $r6 = F2_sfadd $r6, $r16        ; sum += src[i+6]
  $r6 = F2_sfadd $r6, $r17        ; sum += src[i+7]
  
  ; Loop control
  $r7 = A2_addi $r7, 8            ; i += 8
  $r3 = A2_addi $r3, 32           ; ptr += 32 bytes
  ENDLOOP0
```

**Instruction classes:**
| Instruction | Type | Slots | Latency |
|-------------|------|-------|---------|
| `L2_loadri_io` | Load | SLOT0-1 | 2 cycles |
| `F2_sfadd` | FP ALU | SLOT0-3 | 3 cycles |
| `A2_addi` | Int ALU | SLOT0-3 | 1 cycle |

---

### 1.4 Machine IR (After Scheduling)

The scheduler **interleaves loads and adds** to hide latency:

```
; BEFORE: all loads, then all adds
load, load, load, load, load, load, load, load
add, add, add, add, add, add, add, add

; AFTER: interleaved (scheduler output)
load[0], load[1], load[2], load[3]
add[0],  load[4], load[5]              ; add while loading
add[1],  load[6], load[7]
add[2]
add[3], add[4]                          ; back-to-back when no choice
add[5], add[6], add[7]
```

But **sfadd chain is still serial** — accumulator dependency cannot be broken.

---

### 1.5 After Packetizer (VLIW Bundles)

```bash
llc -mtriple=hexagon -mcpu=hexagonv68 -print-after=hexagon-packetizer reduce_sum.ll
```

```
bb.28 (inner loop, packetized):
  BUNDLE {
    $r6 = F2_sfadd $r6, $r8           ; SLOT0: sum += src[i+0]
    $r7 = A2_addi $r7, 8              ; SLOT2: i += 8
    $r8 = L2_loadri_io $r3, -16       ; SLOT1: load src[i+8] (next iter)
    $r12 = L2_loadri_io $r3, -8       ; SLOT0: load src[i+10]
  }
  BUNDLE {
    $r9 = L2_loadri_io $r3, -12       ; SLOT1: load
  }
  BUNDLE {
    $r6 = F2_sfadd $r6, $r8           ; SLOT0: sum += 
    $r8 = L2_loadri_io $r3, -4        ; SLOT1: load
  }
  BUNDLE {
    $r6 = F2_sfadd $r6, $r9           ; SLOT0: sum +=
    $r9 = L2_loadri_io $r3, 0         ; SLOT1: load
  }
  BUNDLE {
    $r6 = F2_sfadd $r6, $r12          ; SLOT0: sum +=
  }
  BUNDLE {
    $r6 = F2_sfadd $r6, $r8           ; SLOT0: sum +=
    $r8 = L2_loadri_io $r3, 4         ; SLOT1: load
  }
  BUNDLE {
    $r6 = F2_sfadd $r6, $r9           ; SLOT0: sum +=
    $r9 = L2_loadri_io $r3, 8         ; SLOT1: load
  }
  BUNDLE {
    $r6 = F2_sfadd $r6, $r8           ; SLOT0: sum +=
    $r3 = A2_addi $r3, 32             ; SLOT2: ptr += 32
    $r8 = L2_loadri_io $r3, 12        ; SLOT1: load (for next iter)
  }
  BUNDLE {
    $r6 = F2_sfadd $r6, $r9           ; SLOT0: sum +=
    nop                                ; SLOT1: bubble (wait for r8 load)
    ENDLOOP0                           ; HW loop control
  }
```

**Slot utilization per packet:**

| Packet | SLOT0 | SLOT1 | SLOT2 | SLOT3 |
|--------|-------|-------|-------|-------|
| 1 | sfadd | load | add | load |
| 2 | - | load | - | - |
| 3 | sfadd | load | - | - |
| 4 | sfadd | load | - | - |
| 5 | sfadd | - | - | - |
| 6 | sfadd | load | - | - |
| 7 | sfadd | load | - | - |
| 8 | sfadd | load | add | - |
| 9 | sfadd | NOP | ENDLOOP | - |

**Average: ~2.2 slots/packet** (accumulator dependency limits ILP)

---

### 1.6 Final Assembly

```asm
.LBB0_28:                               // Inner Loop Header
	{
		r6 = sfadd(r6,r8)               // sum += loaded value
		r7 = add(r7,#8)                 // i += 8
		r8 = memw(r3+#-16)              // load src[i+0]
		r12 = memw(r3+#-8)              // load src[i+2]
	}
	{
		r9 = memw(r3+#-12)              // load src[i+1]
	}
	{
		r6 = sfadd(r6,r8)               // sum +=
		r8 = memw(r3+#-4)               // load src[i+3]
	}
	{
		r6 = sfadd(r6,r9)               // sum +=
		r9 = memw(r3+#0)                // load src[i+4]
	}
	{
		r6 = sfadd(r6,r12)              // sum +=
	}
	{
		r6 = sfadd(r6,r8)               // sum +=
		r8 = memw(r3+#4)                // load src[i+5]
	}
	{
		r6 = sfadd(r6,r9)               // sum +=
		r9 = memw(r3+#8)                // load src[i+6]
	}
	{
		r6 = sfadd(r6,r8)               // sum +=
		r3 = add(r3,#32)                // ptr += 32
		r8 = memw(r3+#12)               // load src[i+7]
	}
	{
		r6 = sfadd(r6,r9)               // sum +=
		nop                              // bubble for r8 load latency
	} :endloop0                          // HW loop: decrement + branch
```

---

## Example 2: Element-wise Add with ReLU

### 2.1 C Source Code

```c
void eltwise_add_relu(float* __restrict__ dst,
                      const float* __restrict__ a,
                      const float* __restrict__ b,
                      int n) {
    for (int i = 0; i < n; i++) {
        float sum = a[i] + b[i];
        dst[i] = sum > 0.0f ? sum : 0.0f;  // ReLU
    }
}
```

### 2.2 LLVM IR (Key Section)

```llvm
for.body:
  %a.val = load float, ptr %a.ptr
  %b.val = load float, ptr %b.ptr
  %sum = fadd float %a.val, %b.val
  %cmp = fcmp ogt float %sum, 0.0        ; sum > 0?
  %relu = select i1 %cmp, float %sum, float 0.0  ; conditional
  store float %relu, ptr %dst.ptr
```

### 2.3 Machine IR (Before Packetizer)

```
$r8 = L2_loadri_io $r1, 0      ; load a[i]
$r9 = L2_loadri_io $r2, 0      ; load b[i]
$r10 = F2_sfadd $r8, $r9       ; sum = a[i] + b[i]
$p0 = F2_sfcmpgt $r10, $r11    ; p0 = (sum > 0) where r11=0.0
$r10 = C2_mux $p0, $r10, $r11  ; r10 = p0 ? sum : 0.0
S2_storeri_io $r0, 0, $r10     ; store dst[i]
```

**Key Hexagon feature:** `C2_mux` — predicated select (no branch!)

### 2.4 Final Assembly

```asm
.LBB1_3:                                // Inner Loop
	{
		r8 = memw(r3+#-28)              // load a[i]
		r9 = memw(r6+#-28)              // load b[i]
	}
	{
		r10 = sfadd(r8,r9)              // sum = a + b
	}
	{
		p0 = sfcmp.gt(r10,r11)          // p0 = (sum > 0)
	}
	{
		r10 = mux(p0,r10,r11)           // r10 = p0 ? sum : 0
		memw(r7+#-28) = r10.new         // store with .new (same cycle!)
	}
	...
:endloop0
```

**Key feature:** `.new` suffix enables **same-cycle store** of the mux result!

---

## Example 3: Broadcast Scalar Multiply

### 3.1 C Source

```c
void broadcast_scalar_mul(float* __restrict__ dst,
                          const float* __restrict__ src,
                          float scalar,
                          int n) {
    for (int i = 0; i < n; i++) {
        dst[i] = src[i] * scalar;
    }
}
```

### 3.2 LLVM IR

```llvm
for.body:
  %val = load float, ptr %src.ptr
  %result = fmul float %val, %scalar   ; scalar stays in register
  store float %result, ptr %dst.ptr
```

### 3.3 Final Assembly

```asm
	// r2 holds scalar (never reloaded - register broadcast)
.LBB0_3:
	{
		r5 = add(r5,#8)
		r8 = memw(r3+#-28)              // load src[i]
		r9 = memw(r3+#-24)              // load src[i+1]
	}
	{
		r8 = sfmpy(r8,r2)               // src[i] * scalar
		r10 = memw(r3+#-20)
		r11 = memw(r3+#-16)
	}
	{
		r9 = sfmpy(r9,r2)               // src[i+1] * scalar
		memw(r7+#-28) = r8              // store
	}
	...
:endloop0
```

**Scalar broadcast:** `r2` (scalar) reused every iteration — no reload needed.

---

## Summary: Key Hexagon Compiler Transformations

| Stage | Transformation | Example |
|-------|----------------|---------|
| **Frontend** | C → LLVM IR | `fadd float %a, %b` |
| **Loop Unroll** | 8x unroll | 8 loads + 8 fadds per iteration |
| **InstSelect** | IR → MachineInstr | `F2_sfadd`, `L2_loadri_io` |
| **Scheduling** | Reorder for latency | Interleave load/compute |
| **Packetizer** | Group into VLIW | `{ load \| load \| add \| - }` |
| **HW Loop** | Zero-overhead loop | `loop0` + `ENDLOOP0` |
| **Predication** | Branch → mux | `mux(p0, r10, r11)` |
| **.new Forwarding** | Same-cycle use | `memw = r10.new` |

---

## Files on pto-b10

```
~/hexagon_ir_analysis/
├── eltwise_add.c           # E2E source
├── eltwise_add.ll          # LLVM IR
├── eltwise_add.s           # Final ASM
├── reduce_sum.c            # Reduction source
├── reduce_sum.ll           # LLVM IR  
├── reduce_sum.s            # Final ASM
├── broadcast_mul.c         # Broadcast source
├── softmax_nomath.c        # Complex multi-phase
├── softmax.ll              # LLVM IR
└── softmax.s               # Final ASM (692 lines)
```

**Commands to reproduce:**
```bash
# Generate LLVM IR
clang -target hexagon -mcpu=hexagonv68 -mhvx=v68 -mhvx-length=128B \
  -O3 -S -emit-llvm -o file.ll file.c

# Generate ASM
clang -target hexagon -mcpu=hexagonv68 -mhvx=v68 -mhvx-length=128B \
  -O3 -S -o file.s file.c

# Dump all passes
llc -mtriple=hexagon -mcpu=hexagonv68 -print-after-all file.ll -o /dev/null 2>&1

# Dump after specific pass
llc -mtriple=hexagon -mcpu=hexagonv68 -print-after=hexagon-packetizer file.ll
```
