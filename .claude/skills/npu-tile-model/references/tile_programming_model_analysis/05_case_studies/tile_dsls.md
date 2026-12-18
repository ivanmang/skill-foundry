# Case Study: Tile-Based DSLs

Survey of tile-centric programming languages and their compilation strategies.

---

## 1. Triton (OpenAI/NVIDIA)

### Overview
- **Target:** NVIDIA GPUs (PTX → SASS)
- **Abstraction:** Explicit tiles with `tl.load`, `tl.store`, `tl.dot`
- **Parallelism:** Program-per-tile, GPU grid maps to tiles

### Example: GEMM
```python
@triton.jit
def gemm_kernel(A, B, C, M, N, K, BLOCK_M: tl.constexpr, BLOCK_N: tl.constexpr, BLOCK_K: tl.constexpr):
    pid_m = tl.program_id(0)
    pid_n = tl.program_id(1)
    
    # Tile pointers
    offs_m = pid_m * BLOCK_M + tl.arange(0, BLOCK_M)
    offs_n = pid_n * BLOCK_N + tl.arange(0, BLOCK_N)
    offs_k = tl.arange(0, BLOCK_K)
    
    # Accumulator
    acc = tl.zeros((BLOCK_M, BLOCK_N), dtype=tl.float32)
    
    for k in range(0, K, BLOCK_K):
        # Load tiles
        a = tl.load(A + offs_m[:, None] * K + (k + offs_k)[None, :])
        b = tl.load(B + (k + offs_k)[:, None] * N + offs_n[None, :])
        # Tile MMA
        acc += tl.dot(a, b)
    
    # Store tile
    tl.store(C + offs_m[:, None] * N + offs_n[None, :], acc)
```

### Compilation Pipeline
```
Triton DSL → Triton IR → MLIR (Triton dialect)
    → LLVM IR → PTX → SASS (via ptxas)
```

### Key Features
- **Constexpr tiles:** Shape known at compile time
- **Auto-vectorization:** Compiler picks vector width
- **Tensor core mapping:** `tl.dot` → `mma.sync`
- **Autotuning:** Grid search over BLOCK sizes

---

## 2. Mojo (Modular)

### Overview
- **Target:** Multi-target (CPU SIMD, GPU, custom accelerators)
- **Abstraction:** `Tile[M, N, dtype]` as first-class type
- **Parallelism:** Explicit `parallelize`, `vectorize`

### Example: Matrix Multiply
```mojo
fn matmul[T: DType, M: Int, N: Int, K: Int](
    A: Tile[M, K, T], B: Tile[K, N, T], C: Tile[M, N, T]
):
    @parameter
    for i in range(0, M, TILE_M):
        @parameter
        for j in range(0, N, TILE_N):
            var acc = Tile[TILE_M, TILE_N, T].zeros()
            
            @parameter
            for k in range(0, K, TILE_K):
                let tile_a = A[i:i+TILE_M, k:k+TILE_K]
                let tile_b = B[k:k+TILE_K, j:j+TILE_N]
                acc = acc.fma(tile_a, tile_b)
            
            C[i:i+TILE_M, j:j+TILE_N] = acc
```

### Key Features
- **Compile-time metaprogramming:** `@parameter` loops unroll
- **Hardware abstraction:** Same code → different backends
- **Zero-cost abstractions:** Tiles compile to raw ops
- **MLIR backend:** Leverages MLIR infrastructure

---

## 3. TVM TIR (Apache TVM)

### Overview
- **Target:** Universal (CPU, GPU, NPU, FPGA)
- **Abstraction:** Tensor IR with explicit scheduling
- **Parallelism:** Schedule primitives (split, reorder, bind)

### Example: GEMM Schedule
```python
# Declare computation
A = te.placeholder((M, K), name="A")
B = te.placeholder((K, N), name="B")
k = te.reduce_axis((0, K), name="k")
C = te.compute((M, N), lambda i, j: te.sum(A[i, k] * B[k, j], axis=k), name="C")

# Schedule (tiling + GPU mapping)
s = te.create_schedule(C.op)
bx, tx = s[C].split(s[C].op.axis[0], factor=TILE_M)
by, ty = s[C].split(s[C].op.axis[1], factor=TILE_N)
s[C].reorder(bx, by, tx, ty)
s[C].bind(bx, te.thread_axis("blockIdx.x"))
s[C].bind(by, te.thread_axis("blockIdx.y"))
s[C].bind(tx, te.thread_axis("threadIdx.x"))
s[C].bind(ty, te.thread_axis("threadIdx.y"))
```

### TIR (Low-Level)
```python
@T.prim_func
def gemm(A: T.Buffer[(M, K), "float32"], 
         B: T.Buffer[(K, N), "float32"],
         C: T.Buffer[(M, N), "float32"]):
    for i, j in T.grid(M, N):
        with T.block("C"):
            C[i, j] = T.float32(0)
            for k in range(K):
                C[i, j] += A[i, k] * B[k, j]
```

### Key Features
- **Separation of concerns:** Compute vs schedule
- **Auto-scheduler:** MetaSchedule, Ansor
- **Target-specific lowering:** Different schedules per device

---

## 4. Halide

### Overview
- **Target:** CPU (x86, ARM), GPU (CUDA, OpenCL, Metal)
- **Abstraction:** Functional image pipelines
- **Parallelism:** Schedule language (compute_at, vectorize, parallel)

### Example: Blur
```cpp
Func blur_x("blur_x"), blur_y("blur_y");
Var x("x"), y("y");

// Algorithm (what to compute)
blur_x(x, y) = (input(x-1, y) + input(x, y) + input(x+1, y)) / 3;
blur_y(x, y) = (blur_x(x, y-1) + blur_x(x, y) + blur_x(x, y+1)) / 3;

// Schedule (how to compute)
blur_y.tile(x, y, xi, yi, 256, 32)
      .vectorize(xi, 8)
      .parallel(y);
blur_x.compute_at(blur_y, x)
      .vectorize(x, 8);
```

### Key Features
- **Producer-consumer fusion:** `compute_at` for locality
- **Bounds inference:** Automatic buffer sizing
- **Sliding window:** `store_at` for streaming

---

## 5. MLIR Linalg

### Overview
- **Target:** Universal IR for tensor compilers
- **Abstraction:** Named tensor operations + structured ops
- **Lowering:** Progressive lowering to loops → vectors → LLVM

### Example: Matmul
```mlir
func.func @matmul(%A: tensor<128x256xf32>, 
                   %B: tensor<256x512xf32>,
                   %C: tensor<128x512xf32>) -> tensor<128x512xf32> {
  %result = linalg.matmul ins(%A, %B : tensor<128x256xf32>, tensor<256x512xf32>)
                          outs(%C : tensor<128x512xf32>) -> tensor<128x512xf32>
  return %result : tensor<128x512xf32>
}
```

### Tiling Transform
```mlir
// Before tiling
linalg.matmul ins(%A, %B) outs(%C)

// After tile + fuse
scf.forall (%i, %j) in (4, 8) {
  %tileA = tensor.extract_slice %A[%i*32, 0] [32, 256] [1, 1]
  %tileB = tensor.extract_slice %B[0, %j*64] [256, 64] [1, 1]
  %tileC = tensor.extract_slice %C[%i*32, %j*64] [32, 64] [1, 1]
  
  %result = linalg.matmul ins(%tileA, %tileB) outs(%tileC)
  
  tensor.parallel_insert_slice %result into %C[%i*32, %j*64] [32, 64] [1, 1]
}
```

### Key Features
- **Named ops:** `linalg.matmul`, `linalg.conv_2d_nhwc_hwcf`
- **Generic op:** Express any einsum-like computation
- **Transform dialect:** Composable schedule directives

---

## 6. Comparison Table

| DSL | Tile Explicitness | Target | Scheduling | Autotuning |
|-----|-------------------|--------|------------|------------|
| **Triton** | High | NVIDIA GPU | Implicit | Yes |
| **Mojo** | Very High | Multi | Explicit | Manual |
| **TVM TIR** | Medium | Multi | Explicit | Yes (Ansor) |
| **Halide** | Low (functional) | Multi | Explicit | Yes |
| **MLIR Linalg** | Medium | Multi | Transform dialect | External |

---

## 7. Compilation Patterns

### 7.1 Shape Specialization
```
Generic kernel (dynamic M, N, K)
    ↓ JIT compile
Specialized kernel (M=1024, N=1024, K=512)
    ↓ Unroll, vectorize
Optimized native code
```

### 7.2 Tile Size Selection
```
Constraints:
- Tile fits in register file
- Tile is multiple of HW vector width
- Tile utilizes compute units (tensor cores)

Search:
- Grid search (Triton autotuner)
- ML-based (TVM Ansor)
- Analytical model (Roofline)
```

### 7.3 Memory Hierarchy Mapping
```
Global memory    → Tile load to shared/scratchpad
Shared memory    → Sub-tile load to registers
Register file    → Compute (MMA, FMA)
Register file    → Sub-tile store to shared
Shared memory    → Tile store to global
```

---

## 8. Key Takeaways

1. **Tiles are the abstraction:** All modern AI compilers think in tiles
2. **Schedule separation:** Compute (what) vs Schedule (how)
3. **Hardware-aware:** Tile sizes match HW constraints
4. **Autotuning critical:** Search space too large for manual tuning
5. **Progressive lowering:** High-level tiles → loops → vectors → instructions
