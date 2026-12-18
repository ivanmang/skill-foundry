# TPU v5e Softmax Compilation Analysis (Real Hardware)

## Test Environment
- **Hardware:** TPU v5litepod-1 (v5e single chip)
- **Zone:** us-west4-a  
- **Project:** tpu-ir-dump-2026
- **JAX:** Latest with libtpu

---

## Pass-by-Pass IR Evolution

### Pass 0: Before Optimizations (Input HLO)

The input is the staged softmax with 4 separate operations:

```
ENTRY %main.25 (Arg_0.1: f32[8,1024]) -> f32[8,1024] {
  %Arg_0.1 = f32[8,1024]{1,0} parameter(0)                    ; No tiling yet!
  %constant.3 = f32[] constant(-inf)
  
  ; Stage 1: reduce_max
  %reduce.8 = f32[8]{0} reduce(%Arg_0.1, %constant.3), dimensions={1}
  
  ; Reshape/broadcast chain for row_max
  %reshape.9 = f32[8,1]{1,0} reshape(%reduce.8)
  %broadcast.10 = f32[8,1]{1,0} broadcast(%reshape.9)
  %reshape.11 = f32[8]{0} reshape(%broadcast.10)
  %broadcast.12 = f32[8,1024]{1,0} broadcast(%reshape.11)
  
  ; Stage 2: subtract + exp
  %subtract.13 = f32[8,1024]{1,0} subtract(%Arg_0.1, %broadcast.12)
  %exponential.14 = f32[8,1024]{1,0} exponential(%subtract.13)
  
  ; Stage 3: reduce_sum  
  %reduce.19 = f32[8]{0} reduce(%exponential.14, %constant.2), dimensions={1}
  
  ; Reshape/broadcast chain for row_sum
  %reshape.20 = f32[8,1]{1,0} reshape(%reduce.19)
  %broadcast.21 = f32[8,1]{1,0} broadcast(%reshape.20)
  %reshape.22 = f32[8]{0} reshape(%broadcast.21)
  %broadcast.23 = f32[8,1024]{1,0} broadcast(%reshape.22)
  
  ; Stage 4: divide
  ROOT %divide.24 = f32[8,1024]{1,0} divide(%exponential.14, %broadcast.23)
}
```

**Key observation:** No tiling annotations, verbose reshape/broadcast chains.

---

### Pass 19: TPU-Tiling-Rewriter (Layout Assignment)

The TPU tiling pass adds `T(8,128)` tile shape annotations:

```
ENTRY %main.25 (Arg_0.1: f32[8,1024]) -> f32[8,1024] {
  %Arg_0.1 = f32[8,1024]{1,0:T(8,128)} parameter(0)          ; ← T(8,128) added!
  %constant.3 = f32[]{:T(128)} constant(-inf)
  
  ; Stage 1: reduce_max (now tiled)
  %reduce.8 = f32[8]{0:T(128)} reduce(%Arg_0.1, %constant.3), dimensions={1}
  
  ; Simplified broadcast (reshapes eliminated!)
  %broadcast.12 = f32[8,1024]{1,0:T(8,128)} broadcast(%reduce.8), dimensions={0}
  
  ; Stage 2: subtract + exp (tiled)
  %subtract.13 = f32[8,1024]{1,0:T(8,128)} subtract(%Arg_0.1, %broadcast.12)
  %exponential.14 = f32[8,1024]{1,0:T(8,128)} exponential(%subtract.13)
  
  ; Stage 3: reduce_sum (tiled)
  %reduce.19 = f32[8]{0:T(128)} reduce(%exponential.14, %constant.2), dimensions={1}
  
  ; Simplified broadcast
  %broadcast.23 = f32[8,1024]{1,0:T(8,128)} broadcast(%reduce.19), dimensions={0}
  
  ; Stage 4: divide (tiled)
  ROOT %divide.24 = f32[8,1024]{1,0:T(8,128)} divide(%exponential.14, %broadcast.23)
}
```

**Changes:**
- All tensors now have `T(8,128)` tiling (8 rows × 128 columns per tile)
- Redundant reshape operations eliminated
- Broadcasts simplified to direct dimension expansion

---

### Pass 30: Before TPU_Fusion

Same structure as Pass 19, but with `backend_config` metadata added for chunk bounds:

```
%broadcast.12 = f32[8,1024]{1,0:T(8,128)} broadcast(%reduce.8), dimensions={0},
    backend_config={"output_chunk_bound_config":{"output_chunk_bound":["8"]}}
```

---

### Pass 31: After TPU_Fusion ⭐ (Key Transform!)

The fusion pass creates two fused computations:

```
; FUSION 1: sub + exp + reduce (for computing row_sum)
%fused_computation.2 (param_0.9: f32[8,1024], param_1.11: f32[8]) -> f32[8] {
  %param_0.9 = f32[8,1024]{1,0:T(8,128)} parameter(0)         ; input x
  %param_1.11 = f32[8]{0:T(128)} parameter(1)                  ; row_max
  %broadcast.4 = f32[8,1024]{1,0:T(8,128)} broadcast(%param_1.11)
  %subtract.4 = f32[8,1024]{1,0:T(8,128)} subtract(%param_0.9, %broadcast.4)
  %exponential.4 = f32[8,1024]{1,0:T(8,128)} exponential(%subtract.4)
  %constant.4 = f32[]{:T(128)} constant(0)
  ROOT %reduce.0 = f32[8]{0:T(128)} reduce(%exponential.4, %constant.4)  ; → row_sum
}

; FUSION 2: sub + exp + div (for final output)
%fused_computation.1 (param_0.8: f32[8,1024], param_1.10: f32[8], param_2.3: f32[8]) -> f32[8,1024] {
  %param_0.8 = f32[8,1024]{1,0:T(8,128)} parameter(0)         ; input x
  %param_2.3 = f32[8]{0:T(128)} parameter(2)                   ; row_max
  %broadcast.3 = f32[8,1024]{1,0:T(8,128)} broadcast(%param_2.3)
  %subtract.2 = f32[8,1024]{1,0:T(8,128)} subtract(%param_0.8, %broadcast.3)
  %exponential.2 = f32[8,1024]{1,0:T(8,128)} exponential(%subtract.2)
  %param_1.10 = f32[8]{0:T(128)} parameter(1)                  ; row_sum
  %broadcast.2 = f32[8,1024]{1,0:T(8,128)} broadcast(%param_1.10)
  ROOT %divide.0 = f32[8,1024]{1,0:T(8,128)} divide(%exponential.2, %broadcast.2)
}

ENTRY %main.25 (Arg_0.1: f32[8,1024]) -> f32[8,1024] {
  %Arg_0.1 = f32[8,1024]{1,0:T(8,128)} parameter(0)
  %constant.3 = f32[]{:T(128)} constant(-inf)
  
  ; Step 1: Standalone reduce_max
  %reduce.8 = f32[8]{0:T(128)} reduce(%Arg_0.1, %constant.3), dimensions={1}
  
  ; Step 2: Fused (sub + exp + reduce_sum)
  %fusion.1 = f32[8]{0:T(128)} fusion(%Arg_0.1, %reduce.8), kind=kLoop, 
      calls=%fused_computation.2
  
  ; Step 3: Fused (sub + exp + div) → final output
  ROOT %fusion = f32[8,1024]{1,0:T(8,128)} fusion(%Arg_0.1, %fusion.1, %reduce.8),
      kind=kLoop, calls=%fused_computation.1
}
```

**Critical insight:** `exp(x - row_max)` is computed TWICE:
1. In `fused_computation.2` to get `row_sum`
2. In `fused_computation.1` to produce final output

This is a **recomputation tradeoff** — cheaper to recompute exp than to materialize and store the 8×1024 intermediate!

---

### Pass 44-45: Final Scheduler (BRKGA)

The scheduler reorders instructions for memory efficiency:

```
ENTRY %main.25 (Arg_0.1: f32[8,1024]) -> f32[8,1024] {
  %constant.3 = f32[]{:T(128)} constant(-inf)      ; ← Moved up!
  %Arg_0.1 = f32[8,1024]{1,0:T(8,128)} parameter(0)
  %reduce.8 = f32[8]{0:T(128)} reduce(...)
  %fusion.1 = f32[8]{0:T(128)} fusion(...)
  ROOT %fusion = f32[8,1024]{1,0:T(8,128)} fusion(...)
}
```

The scheduler hoists constants to reduce live ranges.

---

### Pass 52: After VMEM Info + Final Optimizations

Memory space annotations `S(1)` added (VMEM assignment) and async copies inserted:

```
%fused_computation.1 (...) -> f32[8,1024] {
  %param_0.8 = f32[8,1024]{1,0:T(8,128)S(1)} parameter(0)    ; ← S(1) = VMEM!
  %param_2.3 = f32[8]{0:T(128)S(1)} parameter(2)
  ...
}

ENTRY %main.25 (...) -> f32[8,1024] {
  %Arg_0.1 = f32[8,1024]{1,0:T(8,128)} parameter(0)
  
  ; Async copy: HBM → VMEM
  %copy-start = (...) copy-start(%Arg_0.1)
  
  %reduce.8 = f32[8]{0:T(128)S(1)} reduce(...)              ; ← S(1) = output to VMEM
  
  ; Async copy done (overlapped with reduce)
  %copy-done = f32[8,1024]{1,0:T(8,128)S(1)} copy-done(%copy-start)
  
  %fusion.1 = f32[8]{0:T(128)S(1)} fusion(%copy-done, %reduce.8)
  ROOT %fusion = f32[8,1024]{1,0:T(8,128)} fusion(...)       ; Output back to HBM
}
```

**Key additions:**
- `S(1)` = VMEM (vector memory / scratchpad)
- `copy-start` / `copy-done` = async HBM↔VMEM transfers
- Copy overlaps with `reduce.8` computation!

---

## Key Findings

### 1. TPU Tile Shape: `T(8,128)`

All tensors are tiled with shape annotation `{1,0:T(8,128)}`:
- **8 rows** per tile (matches TPU sublane count)
- **128 columns** per tile (matches TPU lane count / 32-bit elements)

```
%Arg_0.1 = f32[8,1024]{1,0:T(8,128)} parameter(0)
                           ^^^^^^^^
                           TPU tile shape!
```

For 8×1024 input: each row spans 8 tiles (1024/128 = 8)

---

### 2. Fusion: TPU Fuses MORE Than CPU

**Fusion 1:** `fused_computation.2` — sub + exp + reduce_sum
```
%subtract.4 = subtract(%param_0.9, %broadcast.4)  ; x - max
%exponential.4 = exponential(%subtract.4)         ; exp(x - max)
ROOT %reduce.0 = reduce(%exponential.4, ...)      ; sum(exp)
```

**Fusion 2:** `fused_computation.1` — sub + exp + div (final output)
```
%subtract.2 = subtract(%param_0.8, %broadcast.3)  ; x - max
%exponential.2 = exponential(%subtract.2)         ; exp(x - max)
ROOT %divide.0 = divide(%exponential.2, %broadcast.2)  ; exp / sum
```

**Key insight:** TPU compiler fused `sub + exp` TWICE — once for computing sum, once for final output. This avoids materializing the full exp array!

---

### 3. Memory Usage: Only 104.5KB

```
Total bytes used: 107012 (104.5KiB)

Allocations:
- 32.0KiB: output f32[8,1024]
- 32.0KiB: input f32[8,1024]  
- 36.5KiB: temp (includes f32[8,1024] + 2x f32[8])
- ~4KB: thread-local + constants
```

**No spills!** Compare to Hexagon's 5KB stack spills.

---

### 4. TPU-Specific Passes

| Pass | Purpose |
|------|---------|
| `tpu-tiling-rewriter` | Assigns T(8,128) tile shapes |
| `tpu_fusion` | Main fusion pass |
| `tpu-loop-fusion-enhancer` | Additional fusion opportunities |
| `tpu-copy-normalizer` | Optimizes data movement |
| `final_scheduler` | Memory-aware instruction scheduling |
| `plumb-vmem-info` | VMEM allocation hints |

---

### 5. Large Shape Handling (128×8192)

Same tile shape `T(8,128)` used:
```
f32[128,8192]{1,0:T(8,128)}
```

This means:
- 128/8 = 16 row tiles
- 8192/128 = 64 column tiles
- Total: 1024 tiles processed

The compiler handles tiling automatically — no code change needed!

---

## Execution Flow (After Fusion)

```
ENTRY %main.25:
  1. reduce.8 = reduce(%input) → row_max[8]          ; Stage 1
  2. fusion.1 = fusion(%input, row_max)              ; Stage 2+3 fused
     ├─ broadcast row_max
     ├─ subtract
     ├─ exp  
     └─ reduce_sum → row_sum[8]
  3. fusion = fusion(%input, row_sum, row_max)       ; Stage 2+4 fused
     ├─ broadcast row_max
     ├─ subtract
     ├─ exp
     ├─ broadcast row_sum
     └─ divide → output[8,1024]
```

**Notice:** The TPU compiler recomputes `exp(x - row_max)` in both fusions rather than materializing the intermediate. This is a register-pressure vs recomputation tradeoff — for TPU, recomputation is cheaper!

---

## Comparison: TPU v5e vs Hexagon vs CPU XLA

| Aspect | TPU v5e | Hexagon LLVM | CPU XLA |
|--------|---------|--------------|---------|
| **Tile shape** | T(8,128) explicit | None (full unroll) | None |
| **Fusion** | sub+exp+reduce fused | No fusion | sub+exp fused |
| **Memory** | 104KB (managed) | 5KB stack spills | No spills |
| **Recomputation** | exp computed 2x | N/A | No recompute |
| **Scheduling** | final_scheduler | No modulo sched | Per-kernel |

---

## Key Passes Dump Files

```
/tmp/xla_tpu_dump/
├── module_0017.jit_softmax_staged...0020.tpu-tiling-rewriter.after_tiling_propagation.txt
├── module_0017.jit_softmax_staged...0031.Main_fusion.after_tpu_fusion.txt
├── module_0017.jit_softmax_staged...0046.final_scheduler.after_constant-deferring.txt
├── module_0017.jit_softmax_staged...after_optimizations-memory-usage-report.txt
└── module_0017.jit_softmax_staged.tpu_comp_env.txt
```

---

## Conclusion

**TPU compiler successfully transforms PTO-style staged code into efficient tiled execution:**

1. ✅ **Automatic tiling** with T(8,128) matching hardware
2. ✅ **Aggressive fusion** (sub+exp+reduce in single kernel)
3. ✅ **Recomputation** to avoid materializing intermediates
4. ✅ **Memory-aware scheduling** (final_scheduler pass)
5. ✅ **No spills** — managed memory allocation

This is exactly what we want PTO compiler to achieve!
