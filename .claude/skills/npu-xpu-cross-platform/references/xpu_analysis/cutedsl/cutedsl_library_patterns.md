# CuTeDSL Library-Level Patterns: Polymorphism, Branching & Dynamic Shapes

This document summarizes how CuTeDSL (NVIDIA's Python DSL for CUTLASS) enables library-like operator development with:
1. **Multi-dtype template patterns** (polymorphism)
2. **Branch handling with shared logic**
3. **Dynamic shape support & const optimization**

---

## 1. Multi-Dtype Polymorphism (Template-Like Patterns)

### 1.1 The Challenge

In C++ CUTLASS, template metaprogramming handles multiple datatypes:
```cpp
template<typename ElementA, typename ElementB, typename ElementC>
struct Gemm { ... };
```

CuTeDSL achieves similar flexibility through Python's dynamic typing + compile-time specialization.

### 1.2 Pattern: Type as Constexpr Parameter

```python
import cutlass
import cutlass.cute as cute

@cute.kernel
def elementwise_kernel(
    gA: cute.Tensor,
    gB: cute.Tensor, 
    gC: cute.Tensor,
    dtype: cutlass.Constexpr  # Compile-time type selection
):
    tidx, _, _ = cute.arch.thread_idx()
    
    # dtype flows through - copy atom specializes automatically
    copy_atom = cute.make_copy_atom(
        cute.nvgpu.CopyUniversalOp(), 
        dtype  # Specialized at compile time
    )
    # ... rest of kernel
```

### 1.3 Pattern: Factory Functions for Operator Variants

```python
def create_gemm_kernel(
    a_dtype: cutlass.Constexpr,
    b_dtype: cutlass.Constexpr,
    c_dtype: cutlass.Constexpr,
    acc_dtype: cutlass.Constexpr = cutlass.Float32
):
    """Factory that returns a specialized kernel."""
    
    @cute.kernel
    def gemm_kernel(gA: cute.Tensor, gB: cute.Tensor, gC: cute.Tensor):
        # MMA atom selection based on dtype
        if cutlass.const_expr(a_dtype == cutlass.Float16):
            mma_op = cute.nvgpu.MmaUniversalOp(cutlass.Float16)
        elif cutlass.const_expr(a_dtype == cutlass.BFloat16):
            mma_op = cute.nvgpu.MmaUniversalOp(cutlass.BFloat16)
        else:
            mma_op = cute.nvgpu.MmaUniversalOp(cutlass.Float32)
        
        # ... kernel body using mma_op
    
    return gemm_kernel

# Usage - generates specialized kernel
fp16_gemm = create_gemm_kernel(cutlass.Float16, cutlass.Float16, cutlass.Float16)
bf16_gemm = create_gemm_kernel(cutlass.BFloat16, cutlass.BFloat16, cutlass.Float32)
```

### 1.4 Pattern: Python Class as Kernel Template

```python
class TiledGemm:
    """Library-like operator with configurable types and tile sizes."""
    
    def __init__(
        self,
        a_dtype,
        b_dtype, 
        c_dtype,
        tile_m: int = 128,
        tile_n: int = 128,
        tile_k: int = 32,
        num_stages: int = 3
    ):
        self.a_dtype = a_dtype
        self.b_dtype = b_dtype
        self.c_dtype = c_dtype
        self._tile_m = tile_m
        self._tile_n = tile_n
        self._tile_k = tile_k
        self._num_stages = num_stages
    
    @cute.kernel
    def kernel(self, mA: cute.Tensor, mB: cute.Tensor, mC: cute.Tensor):
        # self.* values become compile-time constants!
        # Tile sizes baked into generated code
        thr_layout = cute.make_layout(
            (self._tile_m // 16, self._tile_n // 16),
            stride=(self._tile_n // 16, 1)
        )
        # ... kernel implementation
    
    @cute.jit
    def launch(self, A, B, C):
        # ... launch logic

# Different "instantiations" like C++ templates
fp16_gemm = TiledGemm(cutlass.Float16, cutlass.Float16, cutlass.Float16)
mixed_gemm = TiledGemm(cutlass.Float16, cutlass.Float16, cutlass.Float32, tile_m=256)
```

**Key insight**: Class member variables (`self.*`) accessed in `@cute.kernel` are evaluated at compile time (meta-stage) and become constants in the generated code.

---

## 2. Branch Handling: Sharing Logic Across Variants

### 2.1 Constexpr Conditionals (Compile-Time Branch Elimination)

The key primitive is `cutlass.const_expr()` which evaluates conditions at compile time:

```python
@cute.kernel
def gemm_with_epilogue(
    gA: cute.Tensor,
    gB: cute.Tensor,
    gC: cute.Tensor,
    do_relu: cutlass.Constexpr,     # Compile-time flag
    do_bias: cutlass.Constexpr,     # Compile-time flag
    bias: cute.Tensor
):
    # Main GEMM computation (shared logic)
    acc = compute_gemm(gA, gB)
    
    # Compile-time branch - unused branches are ELIMINATED from generated code
    if cutlass.const_expr(do_bias):
        acc = acc + bias[...]
    
    if cutlass.const_expr(do_relu):
        acc = cute.max(acc, 0.0)
    
    # Store result
    gC[...] = acc
```

**Result**: 
- `gemm_with_epilogue(..., do_relu=True, do_bias=False)` generates kernel WITHOUT bias code
- `gemm_with_epilogue(..., do_relu=True, do_bias=True)` generates kernel WITH bias code
- No runtime branching overhead - branches removed at compile time

### 2.2 Pattern: Epilogue Function Injection

```python
def make_gemm_with_epilogue(epilogue_fn):
    """Higher-order function - inject custom epilogue."""
    
    @cute.kernel  
    def gemm_kernel(gA: cute.Tensor, gB: cute.Tensor, gC: cute.Tensor, *epilogue_args):
        # Shared GEMM logic
        acc = compute_gemm_tiles(gA, gB)
        
        # Custom epilogue - function inlined at compile time
        result = epilogue_fn(acc, *epilogue_args)
        
        gC[...] = result
    
    return gemm_kernel

# Different epilogues share GEMM logic
def relu_epilogue(acc):
    return cute.max(acc, 0.0)

def gelu_epilogue(acc):
    # GELU approximation
    return 0.5 * acc * (1.0 + cute.tanh(0.797885 * (acc + 0.044715 * acc**3)))

gemm_relu = make_gemm_with_epilogue(relu_epilogue)
gemm_gelu = make_gemm_with_epilogue(gelu_epilogue)
```

### 2.3 Runtime vs Compile-Time Branching

```python
@cute.kernel
def kernel_with_both_branch_types(
    tensor: cute.Tensor,
    compile_time_flag: cutlass.Constexpr,  # Branch eliminated at compile time
    runtime_flag: cutlass.Int32            # Branch in generated code
):
    tidx, _, _ = cute.arch.thread_idx()
    
    # COMPILE-TIME branch - entire branch removed if false
    if cutlass.const_expr(compile_time_flag):
        # This code doesn't exist in binary if flag is false
        expensive_preprocessing()
    
    # RUNTIME branch - both paths in generated code
    if runtime_flag > 0:
        # Path A
        result = compute_path_a(tensor)
    else:
        # Path B  
        result = compute_path_b(tensor)
    
    # Thread-level runtime branch (common pattern)
    if tidx == 0:
        # Only thread 0 executes this
        atomic_update()
```

### 2.4 Pattern: Strategy Selection via Constexpr

```python
class CopyStrategy:
    UNIVERSAL = 0
    ASYNC_G2S = 1
    TMA = 2

@cute.kernel
def copy_kernel(
    src: cute.Tensor,
    dst: cute.Tensor,
    strategy: cutlass.Constexpr
):
    # Strategy branches eliminated - only selected path compiled
    if cutlass.const_expr(strategy == CopyStrategy.UNIVERSAL):
        copy_atom = cute.make_copy_atom(cute.nvgpu.CopyUniversalOp(), src.element_type)
    elif cutlass.const_expr(strategy == CopyStrategy.ASYNC_G2S):
        copy_atom = cute.make_copy_atom(
            cute.nvgpu.cpasync.CopyG2SOp(), 
            src.element_type,
            num_bits_per_copy=128
        )
    elif cutlass.const_expr(strategy == CopyStrategy.TMA):
        copy_atom = cute.make_copy_atom(cute.nvgpu.tma.CopyG2SOp(), src.element_type)
    
    # Use copy_atom...
```

---

## 3. Dynamic Shape Support & Const Optimization

### 3.1 The Tradeoff: Static vs Dynamic Layouts

CuTeDSL defaults to **shape specialization** - generating a new kernel for each unique input shape. This enables maximum optimization but causes recompilation.

**Static (Default)**:
```python
@cute.jit
def kernel_static(A, B, C):
    # Shapes baked in - new kernel generated per shape
    pass

# Each call with different shape = recompile
kernel_static(tensor_128x128, ...)  # Compiles kernel v1
kernel_static(tensor_256x256, ...)  # Compiles kernel v2
```

**Dynamic**:
```python
from cutlass.cute.runtime import from_dlpack

@cute.jit
def kernel_dynamic(A, B, C):
    pass

# Mark layout as dynamic - single kernel handles multiple shapes
A_cute = from_dlpack(torch_A).mark_layout_dynamic()
B_cute = from_dlpack(torch_B).mark_layout_dynamic()

kernel_dynamic(A_cute, B_cute, C_cute)  # One kernel, any shape
```

### 3.2 When Const Optimization Happens: Compilation Pipeline

```
┌─────────────────────────────────────────────────────────────────┐
│ Stage 1: Pre-Staging (Python AST)                               │
│ ─────────────────────────────────────                           │
│ • AST rewrite captures control flow (loops, branches)           │
│ • Inserts callbacks for structured IR emission                   │
│ • Constexpr values identified at this stage                     │
└──────────────────────────────────────────────────────────────┬──┘
                                                                │
                                                                ▼
┌─────────────────────────────────────────────────────────────────┐
│ Stage 2: Meta-Stage (Python Interpreter)                        │
│ ─────────────────────────────────────────                       │
│ • Python executes with proxy tensor arguments                    │
│ • Constexpr values EVALUATED HERE → folded into IR              │
│ • const_expr() branches resolved → unused branches discarded    │
│ • Tensor operations traced → flat IR for arithmetic             │
│ • Class member variables (self.*) resolved as constants         │
└──────────────────────────────────────────────────────────────┬──┘
                                                                │
                                                                ▼
┌─────────────────────────────────────────────────────────────────┐
│ Stage 3: Object-Stage (Compiler Backend)                        │
│ ─────────────────────────────────────────                       │
│ • MLIR optimization passes                                       │
│ • Lowering to hardware-specific IR                               │
│ • Standard compiler optimizations (DCE, CSE, loop opts)          │
│ • PTX/SASS generation via ptxas                                  │
└─────────────────────────────────────────────────────────────────┘
```

**Key Point**: Constexpr folding happens in **Stage 2 (Meta-Stage)**, BEFORE the heavy compilation. This is why `const_expr()` branches are truly eliminated - they never enter the compiler backend.

### 3.3 Constexpr Types and Their Behavior

```python
# Value known at JIT time - baked into IR
tile_size: cutlass.Constexpr = 128

# Value unknown until GPU execution - proxy in IR  
runtime_val: cutlass.Float32 = some_computation()

# Shape from tensor - static or dynamic based on mark_layout_dynamic()
M = tensor.shape[0]  # Constexpr if static layout, dynamic if marked
```

### 3.4 Pattern: Library with Compile-Time Config, Runtime Shapes

```python
class LibraryOperator:
    """Pattern: fix algorithm config at compile time, handle shapes at runtime."""
    
    def __init__(
        self,
        tile_m: int,        # Compile-time: tiling strategy  
        tile_n: int,
        tile_k: int,
        num_stages: int,    # Compile-time: pipeline depth
        element_type        # Compile-time: dtype
    ):
        self.tile_m = tile_m
        self.tile_n = tile_n
        self.tile_k = tile_k
        self.num_stages = num_stages
        self.element_type = element_type
    
    @cute.kernel
    def kernel(self, gA: cute.Tensor, gB: cute.Tensor, gC: cute.Tensor):
        # These are COMPILE-TIME constants (from self.*)
        TILE_M = self.tile_m  # Folded into IR
        TILE_N = self.tile_n
        TILE_K = self.tile_k
        
        # These are RUNTIME values (from tensor shapes)
        M = gA.shape[0]  # Dynamic if mark_layout_dynamic() used
        N = gB.shape[1]
        K = gA.shape[1]
        
        # Bounds checking with runtime shapes
        bidx = cute.arch.block_idx()[0]
        if bidx * TILE_M < M:  # Compile-time tile, runtime bound
            # Process tile...
            pass
    
    @cute.jit
    def __call__(self, A, B, C):
        # Accept dynamic shapes
        gA = from_dlpack(A).mark_layout_dynamic()
        gB = from_dlpack(B).mark_layout_dynamic()
        gC = from_dlpack(C).mark_layout_dynamic()
        
        M, K = gA.shape
        _, N = gB.shape
        
        grid = (
            (M + self.tile_m - 1) // self.tile_m,
            (N + self.tile_n - 1) // self.tile_n,
            1
        )
        
        self.kernel(gA, gB, gC).launch(
            grid=grid,
            block=[128, 1, 1]
        )

# One compiled kernel handles all shapes
gemm_op = LibraryOperator(128, 128, 32, 3, cutlass.Float16)
gemm_op(tensor_any_shape_A, tensor_any_shape_B, tensor_C)
```

### 3.5 Predication Pattern for Dynamic Bounds

```python
@cute.kernel
def kernel_with_predication(
    gA: cute.Tensor,
    gC: cute.Tensor,
    cC: cute.Tensor,  # Coordinate tensor for bounds checking
    shape: cute.Shape  # Runtime shape
):
    tidx = cute.arch.thread_idx()[0]
    
    # Partition tensors
    thrC = thr_copy.partition_D(gC)
    thrCrd = thr_copy.partition_S(cC)
    
    # Build predicate mask - runtime comparison with dynamic shape
    frgPred = cute.make_rmem_tensor(thrCrd.shape, cutlass.Boolean)
    for i in range(0, cute.size(frgPred), 1):
        val = cute.elem_less(thrCrd[i], shape)  # Runtime bounds check
        frgPred[i] = val
    
    # Load/store with predication
    cute.copy(copy_atom, thrA, frgA, pred=frgPred)  # Masked load
    cute.copy(copy_atom, frgC, thrC, pred=frgPred)  # Masked store
```

---

## 4. Summary: Library Design Patterns

### Pattern Comparison with High-Level Languages

| Feature | C++ CUTLASS | CuTeDSL | High-Level Equivalent |
|---------|-------------|---------|----------------------|
| Multi-dtype | Template params | `Constexpr` + factory | Generics/Templates |
| Branch elimination | `if constexpr` | `const_expr()` | Compile-time `if` |
| Polymorphism | Template specialization | Python class + Constexpr | Class hierarchy |
| Dynamic dispatch | SFINAE/Concepts | Runtime `if` in kernel | Virtual methods |
| Shape handling | Static by default | `mark_layout_dynamic()` | Dynamic arrays |

### Recommended Library Structure

```
my_operator/
├── __init__.py
├── configs.py          # Tile sizes, strategies as Constexpr
├── kernels/
│   ├── base_kernel.py  # Shared kernel logic
│   ├── epilogues.py    # Injectable epilogue functions
│   └── copy_strategies.py
├── operators/
│   ├── gemm.py         # GemmOperator class
│   └── conv.py         # ConvOperator class
└── dispatch.py         # dtype/shape routing
```

### Key Takeaways

1. **Constexpr is your template parameter** - Pass types, tile sizes, flags as `Constexpr` for zero-cost abstraction

2. **const_expr() eliminates branches** - Unlike runtime `if`, unused paths don't exist in generated code

3. **Class members become constants** - `self.*` in `@cute.kernel` are evaluated at meta-stage

4. **Dynamic shapes via mark_layout_dynamic()** - Trade specialization for recompilation avoidance

5. **Predication for bounds** - Use coordinate tensors + `pred=` for safe dynamic access

6. **Meta-stage is where folding happens** - Python runs to build IR; leverage Python's full power here

---

## References

- [CuTe DSL Overview](https://docs.nvidia.com/cutlass/latest/media/docs/pythonDSL/overview.html)
- [CuTe DSL Code Generation](https://docs.nvidia.com/cutlass/latest/media/docs/pythonDSL/cute_dsl_general/dsl_code_generation.html)
- [Static vs Dynamic Layouts](https://docs.nvidia.com/cutlass/latest/media/docs/pythonDSL/cute_dsl_general/dsl_dynamic_layout.html)
- [Control Flow](https://docs.nvidia.com/cutlass/latest/media/docs/pythonDSL/cute_dsl_general/dsl_control_flow.html)
- [CUTLASS GitHub Examples](https://github.com/NVIDIA/cutlass/tree/main/examples/python/CuTeDSL)
