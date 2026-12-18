### Complexity Levels and Generation Strategy

#### Level 1: Simple CV (1 Cube + 1 Vector)

Single MatMul followed by single Vector post-processing. Use existing examples directly.
- **Examples**: matmul_gelu, matmul_relu, matmul_bias_relu, matmul_add
- **Workspace**: 1 segment (M×N×sizeof(fp32))
- **Events**: 1

**Code pattern**: see examples in `references/output_example/matmul_gelu.py` etc.

#### Level 1-Conv: Conv2d (Cube-only or 1 Cube + 1 Vector)

Conv2d operators. Two sub-patterns:

**1x1 Conv (kH=1, kW=1, stride=1, pad=0)**: Equivalent to matmul after reshape.
- Use `tl.dot()` with Fixpipe (Cube-only, no Vector scope).
- Host reshapes input `[N,Cin,H,W]` → `[N*H*W,Cin]`, weight `[Cout,Cin,1,1]` → `[Cin,Cout]`.
- **Example**: `conv2d_1x1.py`

**General Conv (kH>1 or kW>1 or stride>1 or pad>0)**: Use `tl.conv2d_dot()`.
- Maps to Catlass `BlockConv` (im2col via Load3D handled internally).
- If post-processing is bias-only: Cube-only via ConvBias (bias fused in Cube via BT buffer).
- If post-processing includes activation: Cube→workspace→Vector pattern (same as matmul+activation).
- Input format: NC1HWC0 (C0=16 for fp16). Weight format: FracZ (KDC1KHKWN1N0C0).
- **Example**: `conv2d_bias.py`

#### Level 2: CV with Complex Vector (1 Cube + 1 Vector, more complex)

Single MatMul, but Vector does more (split, reduction, multi-output, gate).
- **Examples**: matmul_swiglu, matmul_add_rmsnorm, rms_matmul_scale
- **Workspace**: 1-2 segments
- **Events**: 1

Specific patterns for SwiGLU, RmsNorm, bias+activation: see `references/output_example/` and `ascend_dsl_cv.py` §3.5.

#### Level 3: Multi-Cube CV (2+ Cube stages)

Multiple MatMul operations with Vector processing between them. **MUST draw DAG first (Step 0).**

- **FFN (MM1→Act→MM2)**: 2C + 2V. See `references/output_example/ffn_silu.py`.
  - Workspace: 3 segments. Events: 3.

- **Flash Attention (Q@K→softmax→P@V)**: 2C + 2V per KV block. See `references/output_example/flash_attn_basic.py`.
  - Iterative scope pattern with running max/sum.

- **MLA Preprocess (4C + 4V)**: See §0.2.1 above for DAG and layout rules.
  - Workspace: 6 segments. Events: 6.
  - RoPE implementation: see `ascend_dsl_cv.py` §3.6 (uses `tl.ub_copy` for swap halves + `tl.vmul_scalar` for partial negate).
  - Per-head matmul: use head-major workspace layout.

---

### Generation Requirements

Your task is to generate an **Ascend DSL (CV)** that replicates the computation in [module_fn], optimized for the input shape specified in Configurations.

#### Key Rules

1. **Dual Scope Structure**: Use `tl.scope('cube')` for matrix ops and `tl.scope('vector')` for element-wise/reduction ops.

2. **Layouts**: Define 2D layouts for all global tensors using `tl.make_layout(tl.make_shape(...), tl.make_stride(...))`.

3. **Matrix Compute**: Use `tl.dot(A_ptr, A_layout, B_ptr, B_layout, C_ptr, C_layout, actual_block_shape)` within `tl.scope('cube')`.

4. **Cross-Core Sync**: Use `tl.cross_core_set(event_id)` / `tl.cross_core_wait(event_id)` at each Cube↔Vector boundary.

5. **Workspace**: Host allocates workspace tensors for intermediates that cross Cube↔Vector boundaries.

6. **Tiling in Kernel**: Tiling constants (L1_M, L1_N, etc.) defined inside kernel. Host only passes problem sizes.

7. **Subcore Partitioning**: Vector scope may use `tl.get_num_sub_blocks()` / `tl.get_sub_block_id()` for parallel row processing.

8. **Vector compute patterns**: See `ascend_dsl_cv.py` §3.5 (activations) and §3.6 (RoPE) for standard implementations.

#### Host Function Requirements
- Read input tensor shapes and pass problem sizes into the kernel
- Allocate workspace tensors as needed
- Launch kernel with `kernel_name[core_num](args...)`

#### Kernel Function Requirements
- Define tiling constants at the top
- Define global layouts for all tensors
- Include a task partition comment block explaining core assignment
- Use one outer task loop: `for task in range(aicore_id, total, aicore_num)`
- Place `tl.scope('cube')` and `tl.scope('vector')` inside the task loop

Natural-language comments are mandatory and are part of the DSL.
