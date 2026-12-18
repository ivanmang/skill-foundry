# XLA Softmax Compilation Analysis: How XLA Fuses PTO-Style Stages

## Test Setup
- **Input:** PTO-style staged softmax (4 separate stages)
- **Shape:** 8×1024 (matches TPU register tile width)
- **Backend:** CPU (XLA still applies fusion passes)

## What XLA Did

### 1. Input StableHLO (Before Optimization)
```
%0 = stablehlo.reduce(%arg0) applies stablehlo.maximum  ; Stage 1: row max
%2 = stablehlo.broadcast_in_dim %0 → 8x1024
%3 = stablehlo.subtract %arg0, %2                        ; Stage 2: sub
%4 = stablehlo.exponential %3                            ; Stage 2: exp
%5 = stablehlo.reduce(%4) applies stablehlo.add          ; Stage 3: row sum
%7 = stablehlo.broadcast_in_dim %5 → 8x1024
%8 = stablehlo.divide %4, %7                             ; Stage 4: div
```

**Observation:** 4 separate operations, NOT fused in source.

---

### 2. After XLA Fusion Pass

```
ENTRY %main.3 (x.1: f32[8,1024]) -> f32[8,1024] {
  %x.1 = f32[8,1024] parameter(0)
  
  ; Stage 1: Row max (tiled reduction)
  %reduce-window = f32[8,32] reduce-window(%x.1), window={size=1x32 stride=1x32}
  %reduce_max.7 = f32[8] reduce(%reduce-window), dimensions={1}
  
  ; FUSION 1: subtract + exponential fused!
  %subtract_exponential_fusion = f32[8,1024] fusion(%x.1, %reduce_max.7), 
      kind=kLoop, calls=%fused_computation.1
  
  ; Stage 3: Row sum (tiled reduction)
  %reduce-window.1 = f32[8,32] reduce-window(%subtract_exponential_fusion), 
      window={size=1x32 stride=1x32}
  %reduce_sum.7 = f32[8] reduce(%reduce-window.1), dimensions={1}
  
  ; FUSION 2: broadcast + divide fused!
  ROOT %broadcast_divide_fusion = f32[8,1024] fusion(%subtract_exponential_fusion, %reduce_sum.7),
      kind=kLoop, calls=%fused_computation
}
```

### 3. Fusion Details

**Fusion 1: `subtract_exponential_fusion`**
```
%fused_computation.1 (param_0: f32[8,1024], param_1: f32[8]) -> f32[8,1024] {
  %param_0 = f32[8,1024] parameter(0)           ; input
  %param_1 = f32[8] parameter(1)                 ; row_max
  %sub.1 = f32[8,1024] broadcast(%param_1)       ; broadcast max
  %sub.0 = f32[8,1024] subtract(%param_0, %sub.1) ; x - max
  ROOT %exp.0 = f32[8,1024] exponential(%sub.0)  ; exp(x - max)
}
```

**Fusion 2: `broadcast_divide_fusion`**
```
%fused_computation (param_0: f32[8,1024], param_1: f32[8]) -> f32[8,1024] {
  %param_0 = f32[8,1024] parameter(0)           ; exp_x
  %param_1 = f32[8] parameter(1)                 ; row_sum
  %div.1 = f32[8,1024] broadcast(%param_1)       ; broadcast sum
  ROOT %div.0 = f32[8,1024] divide(%param_0, %div.1) ; exp_x / sum
}
```

---

### 4. Tiled Reduction: reduce-window

XLA also **tiled the reductions** using `reduce-window`:

```
; Original: reduce 1024 elements per row
; XLA tiled: reduce-window with size=1x32, stride=1x32
;            → produces 8x32 intermediate
;            → then final reduce to 8

%reduce-window = f32[8,32] reduce-window(%x.1), 
    window={size=1x32 stride=1x32}, to_apply=%region_0.1
%reduce_max.7 = f32[8] reduce(%reduce-window), dimensions={1}
```

**Why tile size 32?**
- 32 floats = 128 bytes = cache line / vector register width
- Two-level reduction reduces memory traffic

---

### 5. Generated LLVM IR: Vectorized Inner Loop

The fused kernel uses **SIMD vectorization**:

```llvm
vector.body:
  %wide.load = load <4 x float>, ptr %14    ; Load 4 floats (NEON)
  %16 = fsub <4 x float> %wide.load, %broadcast.splat  ; sub - max
  ; ... Taylor series exp approximation ...
  %exp_f3218.i22 = fmul <4 x float> %exp_f3217.i21, %32  ; exp result
```

**Key observations:**
- Uses `<4 x float>` vectors (AArch64 NEON on GB10)
- Broadcasts `row_max` to scalar splat
- Taylor series exp (not libm call) for vectorization
- No stack spills in inner loop!

---

## XLA Fusion vs Hexagon LLVM

| Aspect | XLA | Standard LLVM (Hexagon) |
|--------|-----|-------------------------|
| **Fuse sub+exp** | ✅ Automatic | ❌ Separate loops |
| **Fuse broadcast+div** | ✅ Automatic | ❌ Separate loops |
| **Tile reductions** | ✅ reduce-window | ❌ Full reduction |
| **Vectorize exp** | ✅ Taylor series | ❌ libm call |
| **Register allocation** | ✅ No spills | ❌ 5KB stack |

---

## Why XLA Can Fuse

1. **High-level IR (StableHLO):** Operations have semantic meaning
   - `exponential`, `reduce`, `broadcast` are first-class ops
   - Not just "load-store-loop" like LLVM IR

2. **Fusion pass knows semantics:**
   - `kLoop` fusion: element-wise ops can share loop
   - `kInput` fusion: producer-consumer with compatible iteration
   - Reductions tile separately (can't fuse with element-wise)

3. **Memory analysis:**
   - XLA knows broadcast doesn't need materialization
   - Scalar `row_max` can be kept in register across fusion

---

## TPU v5e: Would Do Even More

On actual TPU, XLA would also:
1. **Map to MXU/VPU:** systolic array for matmuls, vector for softmax
2. **VMEM allocation:** 16MB scratchpad, not stack
3. **Pipeline scheduling:** software pipelining across tiles
4. **Megacore fusion:** parallelize across TPU cores

The HLO structure would be similar, but LLO (Low-Level Optimizer) would add:
- `tpu-memory-space-assignment`
- `tpu-layout-assignment` 
- `tpu-schedule`

---

## Key Insight

**XLA's secret:** It operates at the **right abstraction level**.

```
                    ┌─────────────────┐
StableHLO:          │ reduce, exp,    │  ← Semantic ops
                    │ broadcast, div  │
                    └────────┬────────┘
                             │ XLA Fusion Pass
                             ▼
                    ┌─────────────────┐
Fused HLO:          │ fusion{sub,exp} │  ← Fused kernels
                    │ fusion{bcast,div}│
                    └────────┬────────┘
                             │ Codegen
                             ▼
                    ┌─────────────────┐
LLVM IR:            │ vectorized loop │  ← Low-level
                    │ no spills       │
                    └─────────────────┘
```

Standard LLVM starts at the bottom level — it can't "see" the semantic structure to fuse.

---

## Files on Server

```
~/xla_softmax_dump/
├── module_0005.jit_softmax_staged.*.txt           # HLO passes
├── module_0005.*.subtract_exponential_fusion*.ll  # Fused LLVM IR
├── module_0005.*.broadcast_divide_fusion*.ll      # Fused LLVM IR
└── ... (253 files total)
```

---

## Next Steps

1. **Run on actual TPU v5e** (Colab) to see TPU-specific passes
2. **Compare LLO output** with HLO to see instruction scheduling
3. **Pallas kernel** to see explicit tile control
4. **Larger shapes** to trigger multi-tile tiling
