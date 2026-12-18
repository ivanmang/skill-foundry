# TileLang Mixed Precision & Quantization Analysis

This document analyzes how TileLang handles:
1. Mixed precision computation (fp16/bf16 → fp32 → fp16/bf16)
2. bf16x2 unpacking to 2×fp32
3. Post-compute quantization (fp32 → fp8)

## Key Findings Summary

| Feature | Support | Vectorization | Generated Intrinsic |
|---------|---------|---------------|---------------------|
| fp16 → fp32 | ✅ Yes | 2-wide (half2→float2) | `__half22float2()` |
| fp32 → fp16 | ✅ Yes | 2-wide (float2→half2) | `__float22half2_rn()` |
| bf16 → fp32 | ✅ Yes | 2-wide (bfloat162→float2) | `__bfloat1622float2()` |
| fp32 → bf16 | ✅ Yes | 2-wide (float2→bfloat162) | `__float22bfloat162_rn()` |
| fp32 → fp8 (e4m3) | ✅ Yes | 2-wide (float2→fp8x2) | `__nv_cvt_float2_to_fp8x2()` |
| fp16 → fp8 | ✅ Yes | Element-wise | `(fp8_e4_t)(float)x` |
| All conversions | ✅ Fused | In registers | No HBM traffic |

---

## Test 1: FP16 → FP32 → FP16 (Cast Chain)

### Input Code
```python
x_fp16 = T.alloc_fragment((N,), "float16")
x_fp32 = T.alloc_fragment((N,), "float32")
y_fp16 = T.alloc_fragment((N,), "float16")

T.copy(X[bx, 0:N], x_fp16)
for i in T.Parallel(N):
    x_fp32[i] = T.cast(x_fp16[i], "float32")
for i in T.Parallel(N):
    x_fp32[i] = x_fp32[i] * x_fp32[i]  # compute in fp32
for i in T.Parallel(N):
    y_fp16[i] = T.cast(x_fp32[i], "float16")
T.copy(y_fp16, Y[bx, 0:N])
```

### Generated CUDA
```cpp
half_t x_fp16[8];
float x_fp32[8];
half_t y_fp16[8];

// Load fp16 (vectorized 8-wide)
*(uint4*)(x_fp16 + 0) = *(uint4*)(X + ...);

// FP16 → FP32 (vectorized 2-wide, unrolled 2x = 4 elements)
#pragma unroll
for (int i = 0; i < 2; ++i) {
    float4 __1;
    uint2 v_ = *(uint2*)(x_fp16 + (i * 4));
    // Unpack half2 → float2 (2 elements at a time)
    ((float2*)(&__1))[0] = __half22float2(((half2*)(&v_))[0]);
    ((float2*)(&__1))[1] = __half22float2(((half2*)(&v_))[1]);
    *(float4*)(x_fp32 + (i * 4)) = __1;
}

// Compute in FP32 (unrolled 8x)
#pragma unroll
for (int i_1 = 0; i_1 < 8; ++i_1) {
    x_fp32[i_1] = (x_fp32[i_1] * x_fp32[i_1]);
}

// FP32 → FP16 (vectorized 2-wide)
#pragma unroll
for (int i_2 = 0; i_2 < 2; ++i_2) {
    uint2 __2;
    float4 v__1 = *(float4*)(x_fp32 + (i_2 * 4));
    // Pack float2 → half2 (with rounding)
    ((half2*)(&__2))[0] = __float22half2_rn(((float2*)(&v__1))[0]);
    ((half2*)(&__2))[1] = __float22half2_rn(((float2*)(&v__1))[1]);
    *(uint2*)(y_fp16 + (i_2 * 4)) = __2;
}

// Store fp16 (vectorized 8-wide)
*(uint4*)(Y + ...) = *(uint4*)(y_fp16 + 0);
```

### Key Observations
1. **Vectorized conversion:** `__half22float2` converts 2 fp16 → 2 fp32 in one instruction
2. **Register-only:** All intermediate values (`x_fp16[8]`, `x_fp32[8]`, `y_fp16[8]`) in registers
3. **Fused:** No HBM traffic between conversions - all in registers
4. **Unrolled:** 2 iterations × 4 elements = 8 elements per thread

---

## Test 2: BF16 → FP32 → BF16

### Generated CUDA
```cpp
bfloat16_t x_bf16[8];
float x_fp32[8];
bfloat16_t y_bf16[8];

// Load bf16
*(uint4*)(x_bf16 + 0) = *(uint4*)(X + ...);

// BF16 → FP32 (vectorized 2-wide)
#pragma unroll
for (int i = 0; i < 2; ++i) {
    float4 __1;
    uint2 v_ = *(uint2*)(x_bf16 + (i * 4));
    // Unpack bfloat162 → float2
    ((float2*)(&__1))[0] = __bfloat1622float2((reinterpret_cast<__nv_bfloat162*>(&v_))[0]);
    ((float2*)(&__1))[1] = __bfloat1622float2((reinterpret_cast<__nv_bfloat162*>(&v_))[1]);
    *(float4*)(x_fp32 + (i * 4)) = __1;
}

// Compute...

// FP32 → BF16 (vectorized 2-wide)
#pragma unroll
for (int i_2 = 0; i_2 < 2; ++i_2) {
    uint2 __2;
    float4 v__1 = *(float4*)(x_fp32 + (i_2 * 4));
    // Pack float2 → bfloat162 (with rounding)
    (reinterpret_cast<__nv_bfloat162*>(&__2))[0] = __float22bfloat162_rn(((float2*)(&v__1))[0]);
    (reinterpret_cast<__nv_bfloat162*>(&__2))[1] = __float22bfloat162_rn(((float2*)(&v__1))[1]);
    *(uint2*)(y_bf16 + (i_2 * 4)) = __2;
}
```

### bf16x2 Unpacking Pattern
TileLang **automatically** generates the bf16x2 → 2×fp32 unpacking:
```cpp
__bfloat1622float2(bf16x2_packed) → float2
```

This is the same pattern as half2 → float2, just with different intrinsics.

---

## Test 3: FP16 → FP8 Quantization

### Input Code
```python
x_fp16 = T.alloc_fragment((N,), "float16")
y_fp8 = T.alloc_fragment((N,), "float8_e4m3")

T.copy(X[bx, 0:N], x_fp16)
for i in T.Parallel(N):
    y_fp8[i] = T.cast(x_fp16[i], "float8_e4m3")
T.copy(y_fp8, Y[bx, 0:N])
```

### Generated CUDA
```cpp
half_t x_fp16[8];
fp8_e4_t y_fp8[8];

*(uint4*)(x_fp16 + 0) = *(uint4*)(X + ...);

// FP16 → FP8 (element-wise, through float)
#pragma unroll
for (int i = 0; i < 8; ++i) {
    y_fp8[i] = ((fp8_e4_t)(float)x_fp16[i]);
}

// Store fp8 (vectorized 8-wide)
*(fp8_e4_8_t*)(Y + ...) = *(fp8_e4_8_t*)(y_fp8 + 0);
```

### Note
- Simple fp16→fp8: goes through float intermediate `(fp8_e4_t)(float)x`
- Not vectorized for this path (element-wise loop)

---

## Test 4: Softmax with FP8 Output (Post-Compute Quantization)

### Input Code
```python
# Load fp16, compute in fp32, output fp8
x_fp16 = T.alloc_fragment((N,), "float16")
x_fp32 = T.alloc_fragment((N,), "float32")
# ... softmax computation in fp32 ...
y_fp32 = T.alloc_fragment((N,), "float32")
y_fp8 = T.alloc_fragment((N,), "float8_e4m3")

for i in T.Parallel(N):
    y_fp8[i] = T.cast(y_fp32[i], "float8_e4m3")
T.copy(y_fp8, Y[bx, 0:N])
```

### Generated CUDA
```cpp
// Full kernel structure
half_t x_fp16[8];
float x_fp32[8];
float max_x[1];
float exp_x[8];
float sum_x[1];
float y_fp32[8];
fp8_e4_t y_fp8[8];

// Load fp16
*(uint4*)(x_fp16 + 0) = *(uint4*)(X + ...);

// FP16 → FP32 (vectorized)
for (int i = 0; i < 2; ++i) {
    ((float2*)(&__1))[0] = __half22float2(((half2*)(&v_))[0]);
    // ...
}

// Softmax in FP32 (all in registers!)
max_x[0] = -CUDART_INF_F;
for (int rv = 0; rv < 8; ++rv) {
    max_x[0] = max(max_x[0], x_fp32[rv]);
}
max_x[0] = tl::AllReduce<tl::MaxOp, 128, 1, 0>::run(max_x[0], shmem);

for (int i_1 = 0; i_1 < 8; ++i_1) {
    exp_x[i_1] = expf((x_fp32[i_1] - max_x[0]));
}

sum_x[0] = 0.0f;
for (int rv_1 = 0; rv_1 < 8; ++rv_1) {
    sum_x[0] = (sum_x[0] + exp_x[rv_1]);
}
sum_x[0] = tl::AllReduce<tl::SumOp, 128, 1, 0>::run(sum_x[0], shmem);

for (int i_2 = 0; i_2 < 8; ++i_2) {
    y_fp32[i_2] = (exp_x[i_2] / sum_x[0]);
}

// FP32 → FP8 (VECTORIZED 2-wide!)
#pragma unroll
for (int i_3 = 0; i_3 < 2; ++i_3) {
    fp8_e4_4_t __2;
    float4 v__1 = *(float4*)(y_fp32 + (i_3 * 4));
    // Convert float2 → fp8x2 with saturation
    (reinterpret_cast<__nv_fp8x2_storage_t*>(&__2))[0] = 
        __nv_cvt_float2_to_fp8x2(((float2*)(&v__1))[0], __NV_SATFINITE, __NV_E4M3);
    (reinterpret_cast<__nv_fp8x2_storage_t*>(&__2))[1] = 
        __nv_cvt_float2_to_fp8x2(((float2*)(&v__1))[1], __NV_SATFINITE, __NV_E4M3);
    *(fp8_e4_4_t*)(y_fp8 + (i_3 * 4)) = __2;
}

// Store fp8 (vectorized 8-wide)
*(fp8_e4_8_t*)(Y + ...) = *(fp8_e4_8_t*)(y_fp8 + 0);
```

### Key Observations
1. **fp32 → fp8 is VECTORIZED:** `__nv_cvt_float2_to_fp8x2` converts 2 floats → 2 fp8 values
2. **Saturation mode:** `__NV_SATFINITE` — saturates to finite values (no NaN/Inf)
3. **All fused:** Load fp16 → compute fp32 → output fp8, all in one kernel
4. **Only HBM touches:** Input read (fp16) and output write (fp8)

---

## Memory Traffic Analysis

For softmax with fp16 input → fp32 compute → fp8 output:

| Without fusion | With TileLang fusion |
|----------------|---------------------|
| Read fp16 from HBM | Read fp16 from HBM |
| Write fp32 to HBM | *(in registers)* |
| Read fp32, compute max, write | *(in registers + shmem for AllReduce)* |
| Read fp32, compute exp, write | *(in registers)* |
| Read fp32, compute sum, write | *(in registers)* |
| Read fp32, divide, write | *(in registers)* |
| Read fp32, quantize to fp8, write | Write fp8 to HBM |

**Traffic reduction:** 7× HBM round-trips → 2× (one read, one write)

---

## MXFP8 (Block-Scaled FP8) Considerations

TileLang's built-in `T.cast()` generates **simple fp8** (per-element quantization).

For **MXFP8** (block-scaled, like NVIDIA's format with shared exponent per 32 elements):
- Need custom quantization kernel
- Compute block max, extract shared exponent
- Scale elements, then quantize to fp8 mantissa

```python
# MXFP8 would need something like:
block_max = T.reduce_max(abs(block_data), ...)
shared_exp = extract_exponent(block_max)
scaled = block_data * 2^(-shared_exp)
quantized = T.cast(scaled, "e4m3_mantissa_only")
```

TileLang doesn't have built-in MXFP8 support yet — would need custom implementation.

---

## NPU Compiler Implications

For Ascend/A2A3 style NPUs:

| GPU Pattern | NPU Equivalent |
|-------------|----------------|
| `__half22float2()` | `VCONV` with VF source→dest type |
| `__float22half2_rn()` | `VCONV` with rounding mode |
| `__nv_cvt_float2_to_fp8x2()` | Custom micro-op or SIMD sequence |
| Register-fused compute | UB/L0C intermediate storage |
| `AllReduce` for reductions | Cross-core sync + reduce primitives |

Key insight: **Type conversion should be fused in the SIMD pipeline**, not separate DMA operations. TileLang proves this is achievable with proper layout tracking.

---

## Summary

TileLang successfully:
1. ✅ **Fuses all type conversions in registers** — no intermediate HBM traffic
2. ✅ **Vectorizes packed formats** — bf16x2↔float2, half2↔float2, float2↔fp8x2
3. ✅ **Supports post-compute quantization** — fp32 softmax → fp8 output in one kernel
4. ✅ **Generates optimal CUDA intrinsics** — hardware-accelerated conversion paths

The pattern `load_low_prec → compute_high_prec → store_low_prec` is fully supported with minimal memory traffic.
