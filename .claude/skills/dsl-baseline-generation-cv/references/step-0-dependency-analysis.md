### Step 0: Data Dependency Analysis (MANDATORY before DSL generation)

Before writing any DSL code, you MUST analyze the functional PyTorch code and construct a data dependency graph. This determines the scope layout, workspace allocation, synchronization, and UB buffer strategy.

#### 0.1 Construct the Data Flow DAG

Classify each operation in [module_fn] by execution unit:

| Operation Type | Execution Unit | Memory Level |
|---|---|---|
| MatMul / GEMM / Linear | **Cube** (AIC) | L0C accumulation |
| Conv2d (1x1, stride=1, pad=0) | **Cube** (AIC) | L0C accumulation (reshape to MatMul) |
| Conv2d (general kH×kW) | **Cube** (AIC) | L0C accumulation (im2col via Load3D + Mmad, use `tl.conv2d_dot()`) |
| Element-wise (Add/Mul/Exp/Sigmoid/ReLU/GELU/SiLU/Cast) | **Vector** (AIV) | UB |
| Reduction (ReduceSum/ReduceMax/Mean/Variance) | **Vector** (AIV) | UB |
| RoPE (rotary position embedding) | **Vector** (AIV) | UB (see `ascend_dsl_cv.py` §3.6) |
| Softmax (= ReduceMax + Sub + Exp + ReduceSum + Div) | **Vector** (AIV) | UB |
| Data movement (GM↔UB) | **Vector MTE** | UB↔GM |

For each operation node, annotate:
- Input tensor source (GM / workspace / UB)
- Output tensor destination (GM / workspace / UB)
- Data type (fp16 / fp32 / bf16 / int8 / int32)

Edge rules:
- If output crosses Cube↔Vector boundary → mark as **"needs workspace in GM"**
- If within same execution unit → data can stay in **UB or L0** (no workspace needed)

#### 0.2 Determine Scope Layout from DAG

From the DAG, determine how many `tl.scope('cube')` and `tl.scope('vector')` blocks are needed and their ordering:

| Fusion Pattern | DAG Structure | Scope Layout |
|---|---|---|
| MatMul + Activation | `[C] MM → ws → [V] Act → GM` | 1C + 1V |
| MatMul + Bias + Activation | `[C] MM → ws → [V] (bias + Act) → GM` | 1C + 1V |
| MatMul + Add (residual) | `[C] MM → ws → [V] (residual + Add) → GM` | 1C + 1V |
| MatMul + SwiGLU | `[C] MM → ws → [V] (split + gate) → GM` | 1C + 1V |
| MatMul + Add + RmsNorm | `[C] MM → ws → [V] (Add + Norm) → GM` | 1C + 1V, multi-output |
| Norm + MatMul + Scale | `[V] Norm → ws; [C] MM → ws; [V] Scale → GM` | 1V + 1C + 1V |
| FFN (MM1→Act→MM2) | `[C]→ws→[V]→ws→[C]→ws→[V]→GM` | 2C + 2V alternating |
| Flash Attention | `[C] Q@K→[V] softmax→[C] P@V→[V] rescale` per KV block | 2C + 2V per iteration |
| Conv2d (1x1, bias-only) | `[C] dot (reshape) → GM` (Fixpipe) | Cube-only |
| Conv2d (general, bias-only) | `[C] conv2d_dot → GM` (ConvBias, Fixpipe) | Cube-only |
| Conv2d + Activation | `[C] conv2d_dot → ws → [V] (bias + Act) → GM` | 1C + 1V |
| MLA Preprocess | See §0.2.1 below | 4C + 4V multi-stage |

##### 0.2.1 MLA Multi-Stage Scope Layout

For MLA-class operators (4+ Cube stages with interleaved Vector processing):

```
Data flow:
  [C1] token_x @ W_DQ → ws_cq_raw (fp32)
  [V1] RMSNorm(ws_cq_raw) → ws_cq (bf16)
  [C2] ws_cq @ W_UQ_QR → ws_qr (fp32)
  [C4] token_x @ W_DKV_KR → ws_dkv (fp32)     ← parallel with C2
  [V2] split(ws_qr) → ws_qc (bf16, head-major) + RoPE(q_r) → out_query_rope
  [C3] ws_qc @ W_UK → ws_qn (fp32, per-head)   ← depends on V2
  [V3] cast(ws_qn) → out_query
  [V4] RMSNorm(ckv) + RoPE(kr) → out_c_kv, out_k_rope
```

**Key layout rule for per-head matmul**: When V2 writes intermediate data (ws_qc) consumed by C3's per-head matmul, use **head-major layout** — head h's M rows are stored contiguously at `[h*M, (h+1)*M)`. This allows C3 to do standard `(M,D) @ (D,Hckv)` GEMM per head without strided access.

#### 0.3 Derive Workspace from DAG

For each edge that crosses Cube↔Vector boundary:
- **One workspace segment** per cross-boundary data transfer
- Size = output shape × sizeof(output_dtype)

Workspace mode selection:
- **Full mode**: `size = M × N × sizeof(dtype)` — default for most operators
- **Streaming double-buffer**: `size = L1_M × L1_N × cores × 2 × sizeof(dtype)` — when full is too large or pipeline overlap needed
- **Multi-segment**: concatenate separate segments — when multiple different-shaped intermediates needed

#### 0.4 Derive Cross-Core Events from DAG

Count the number of Cube↔Vector boundary crossings in the DAG:
- **1 crossing** → 1 event (e.g., matmul_gelu: `matmul_ready_id = 0`)
- **2 crossings** → 2 events (e.g., FFN: `mm1_done`, `act_done`)
- **N crossings** → N events for multi-stage operators (e.g., MLA: 6 events)

Event placement rule:
- **Set**: after producer's last write operation
- **Wait**: before consumer's first read operation

**Critical for multi-core**: `SetBlockDim` must equal `min(tileCountM, aic_core_num)`. Cores with no work must NOT be scheduled, otherwise they skip the matmul loop without firing CrossCoreSetFlag, causing paired AIV cores to deadlock.

#### 0.5 UB Buffer Planning (192KB constraint)

**Critical: UB total is only 192KB (196,608 bytes).**

For simple operators (total buffer need < 192KB):
- Allocate each buffer independently with `tl.alloc_ub()`

For complex operators (multiple stages exceed 192KB):
- **Stage-sequential reuse**: buffers from completed stages are reused by later stages
- **Peak UB = max(peak_stage_1, peak_stage_2, ..., peak_stage_n)** must fit in 176KB (192KB - 16KB system)

---

