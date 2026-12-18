## What I do

Generate initial AscendDSL code for **Cube+Vector (CV) fused operators** — kernels that combine matrix multiplication (cube) with element-wise or reduction operations (vector). The generated DSL uses `tl.scope('cube')` and `tl.scope('vector')` to separate compute phases, with cross-core synchronization.

## Prerequisite: env.json

Read `output/{op_name}/env.json` before generating cube/vector DSL. Use `soc_version`, `cube_core_cnt`, `vector_core_cnt`, and memory-size fields for hardware budgets. Treat `null` fields as unknown rather than falling back silently.

## Workflow

1. Read input functional PyTorch code `output/{op_name}/{op_name}_functional.py`
2. Read CV DSL knowledge: @references/ascend_dsl_cv.py
3. **Match examples** — find the best reference for each sub-pattern in the operator:

   **Direct match** (operator maps to a single example):

   | Operator pattern | Example pair (`references/input_example/` + `references/output_example/`) |
   |---|---|
   | matmul + activation (GELU, ReLU, etc.) | `matmul_gelu.py` |
   | norm + matmul + scale | `rms_matmul_scale.py` |
   | matmul + bias + activation | `matmul_bias_relu.py` |
   | matmul + add (residual) | `matmul_add.py` |
   | matmul + GLU (SwiGLU/GeGLU/ReGLU) | `matmul_swiglu.py` |
   | matmul + add + normalization (multi-output) | `matmul_add_rmsnorm.py` |
   | FFN (dual matmul) | `ffn_silu.py` |
   | flash attention (Q@K→softmax→S@V) | `flash_attn_basic.py` |
   | conv2d (1x1 pointwise, kH=kW=1, stride=1, pad=0) | `conv2d_1x1.py` |
   | conv2d + bias (general kH×kW) | `conv2d_bias.py` |

   **No direct match** (complex/multi-stage operators like MLA, custom fusions):

   When no single example covers the full operator, use **decompose → match → compose**:
   1. **Decompose**: Run Step 0 (DAG analysis) to break the operator into individual stages (each stage = one Cube or Vector scope)
   2. **Match each stage**: Map each stage to the closest existing example's corresponding scope:
      - Cube stage doing matmul → any example's `scope('cube')` (e.g., from `matmul_gelu.py`)
      - Vector stage doing RMSNorm → `rms_matmul_scale.py`'s vector scope
      - Vector stage doing RoPE → `ascend_dsl_cv.py` §3.6
      - Vector stage doing activation → `matmul_gelu.py`'s vector scope
      - Vector stage doing cast only → Fixpipe pattern or simple `vcast` loop
   3. **Compose**: Chain the matched scopes in DAG order, adding workspace segments and cross-core events at each Cube↔Vector boundary. Use `ascend_dsl_cv.py` §3.1 for multi-scope layout patterns.

   **Example**: MLAPre (4C+4V) decomposes into:
   - C1 (matmul) → match `matmul_gelu.py` cube scope
   - V1 (RMSNorm) → match `rms_matmul_scale.py` vector scope
   - C2 (matmul) → match cube scope
   - V2 (split + RoPE) → match `ascend_dsl_cv.py` §3.6 for RoPE, simple cast loop for split
   - C3 (per-head matmul) → match cube scope + head-major layout rule (§0.2.1)
   - C4 (matmul) → match cube scope
   - V3 (cast) → simple `vcast` loop
   - V4 (RMSNorm + RoPE) → combine `rms_matmul_scale.py` vector scope + §3.6

4. Generate Ascend DSL code
5. Save to `output/{op_name}/{op_name}_dsl.py`
6. Continue to the next step in agent workflow

### Input Explain
- **[module_fn]**: a pure PyTorch functional implementation that contains matrix multiplication fused with other operations
- **[Model Definition]**: a `Model(nn.Module)` calling [module_fn]
- **[Configurations]**: hyper-parameters and input helper functions

### Fixpipe Optimization (Cube-Only Pattern)

When the Vector scope **only** performs `tl.vcast(dst, src)` for fp32→fp16 type conversion and no other computation (no GELU, RMSNorm, reduction, etc.), the NPU fixpipe hardware can perform this cast automatically as part of the Cube output path. In this case, generate a **Cube-only** DSL without any Vector scope.

#### Detection Criteria
- The functional PyTorch code's post-matmul processing is limited to `.half()` / `.to(torch.float16)` type cast
- No activation functions, normalization, or other element-wise operations after matmul

#### DSL Generation Rules for Fixpipe
1. **No `tl.scope('vector')` block** — omit entirely
2. **No `tl.cross_core_set` / `tl.cross_core_wait`** — no cross-core synchronization needed
3. **`DTYPE_C = tl.half`** — Cube output type is fp16 directly (not fp32)
4. **Cube writes to output tensor directly** — `tl.dot(...)` writes to the final output `D`, not a workspace
5. **Host does not allocate workspace** — no `torch.empty(...)` for intermediate buffers

> **Note**: Fixpipe is a conditional optimization. If the Vector scope contains any computation beyond a simple fp32→fp16 cast, use the standard CV dual-scope pattern described below.

---

