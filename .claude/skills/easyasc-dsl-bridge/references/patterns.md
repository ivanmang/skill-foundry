## Supported patterns

The auto-generator handles common operator families. If your DSL doesn't match, the script raises a clear error; you can either fix the DSL or hand-maintain the cpp and skip this stage.

| Aspect | Supported |
|---|---|
| GMTensor inputs | ≥ 1 |
| GMTensor outputs | ≥ 1 (single-output returns `at::Tensor`; multi-output returns `std::tuple<at::Tensor, ...>`) |
| Scalar (Var) parameters | 0 or more, see "Scalar resolution rules" below. Vars not present in the aclnn header are skipped (codegen-baked). |
| Output shape | One of 5 patterns (see below) — covers elementwise, reductions, matmul, batched matmul, plus an explicit `shape_expr` escape hatch. |
| Call ordering | Whatever the aclnn header dictates (no longer constrained to inputs→scalars→outputs). |
| dtypes (tensor) | bfloat16, float16, float32, int8, int32, int64 |
| dtypes (scalar) | int → `int64_t`, float → `double`, bool → `bool` — final c_type comes from header, not DSL |
| Tensor layout | Contiguous ND only |

### Output shape inference patterns

Patterns are checked in order; pattern 5 (explicit `shape_expr`) takes priority over 1–4.

| # | Match condition | Typical operator family |
|---|---|---|
| 1 | `out.shape == in[0].shape` | Elementwise, LayerNorm, RMSNorm, residual fusion |
| 2 | `out.shape == in[0].shape[:-1]` | Per-row reductions, dynamic-quant scale |
| 3 | `out.shape == in[0].shape[:-1] + [in[1].shape[-1]]` | `(M,K)@(K,N)→(M,N)`, `(B,S,K)@(K,N)→(B,S,N)` |
| 4 | `out.shape == in[0].shape[:-2] + [in[0].shape[-2], in[1].shape[-1]]` | Batched matmul / attention `QK^T` |
| 5 | `op_desc.output_shapes[i].shape_expr` field present | Anything that doesn't fit 1–4 |

#### Pattern 5 — `shape_expr` mini-grammar

When the four built-in patterns don't fit, add a `shape_expr` string to the output decl in `op_desc.json`. Grammar (whitespace-insensitive, `+` joins terms; `<idx>`/`<start>`/`<stop>` are ints, may be negative):

```
term := "input<idx>.shape"
      | "input<idx>.shape[<start>:<stop>]"
      | "input<idx>.shape[<k>]"
```

Examples:

```jsonc
{ "name": "y",     "shape_expr": "input0.shape" }                                 // pattern 1
{ "name": "scale", "shape_expr": "input0.shape[:-1]" }                            // pattern 2
{ "name": "y",     "shape_expr": "input0.shape[:-1] + input1.shape[-1:]" }        // matmul
{ "name": "y",     "shape_expr": "input0.shape[:-2] + input0.shape[-2:-1] + input1.shape[-1:]" }
```

### Scalar resolution rules

For each `Var`-annotated parameter in the DSL, in DSL declaration order, the resolver looks up:

1. **Dim aliases** — Var name maps to a runtime expression on the first input tensor:

   | Var name | C++ expression | Type |
   |---|---|---|
   | `M` | `<input>.numel() / <last_dim>` | `int64_t` |
   | `N`, `H`, `D`, `K` | `<input>.size(-1)` | `int64_t` |

   When `M` co-occurs with one of `N/H/D/K`, M's expression reuses the sibling variable (avoids re-walking the shape). If `M` is the only dim Var, it falls back to `<input>.numel() / <input>.size(-1)`.

2. **`op_desc.json["attributes"]` lookup** — any non-dim Var name MUST appear as a key in `attributes`; the value is plumbed into the cpp by **one of four resolution modes** depending on the value's syntax:

   ```json
   "attributes": {
     "eps": 1e-6,                                    // mode A: baked literal
     "qmax": 127,                                    //         (numeric / bool)
     "use_smooth_scales": false,                     //         ↓ default if no marker

     "eps_tunable": "@pybind:1e-6",                  // mode B: runtime pybind arg
                                                     //         caller passes value at every call;
                                                     //         <default> shows up in py signature

     "inv_h": "@f:1.0 / static_cast<double>(H)",     // mode C: host-derived double
                                                     //         computed at call time on host;
                                                     //         can reference earlier-resolved Vars

     "N": "@y.size(-2)"                              // mode D: int64_t from C-expression
                                                     //         used to override dim alias for
                                                     //         multi-input ops (e.g. matmul)
   }
   ```

   Type mapping is by Python type: `bool` → `bool`, `int` → `int64_t`, `float` → `double`.

   **Mode B (`@pybind:<default>`)** is the **fm-easyasc-style runtime path**. The attribute becomes an explicit `double` arg in both the C++ `*_impl_npu` signature and the pybind module def (`py::arg("eps") = <default>`), so `ModelNew`/test_cases can pass per-call values like `1e-3` or `1e-12`. Use this for `eps`, `alpha`, `slope`, `threshold`, etc. that vary per test case.

   **Mode C (`@f:<C-expr>`)** is the **fm-easyasc `inv_h` host-precompute pattern**. The expression is emitted as a local `double` initializer; it can reference any already-resolved Var or input tensor. Saves a `dup+rec` pair inside the device kernel for the common `1/H` reciprocal:

   ```python
   # DSL: kernel signature takes inv_h as Var, kernel body uses muls(sum, sum, inv_h)
   @kernel()
   def rms_norm_custom(x, gamma, y, M: Var, H: Var, eps: Var, inv_h: Var): ...
   ```
   ```json
   // op_desc.json:
   "attributes": {
     "eps":   "@pybind:1e-6",
     "inv_h": "@f:1.0 / static_cast<double>(H)"
   }
   ```
   → cpp emits `int64_t H = x.size(-1); double inv_h = 1.0 / static_cast<double>(H);` (in dependency order — dim_last → pybind → derived → dim_row), saving 2 vec ops + a [TILE_M, 1] UB tile per row tile.

3. **Otherwise → `ValueError`**. The error message tells the user to either add the value to `op_desc.attributes`, or rename to a recognized dim alias, or bake as a Python constant in the kernel body.

#### Examples

| Operator | DSL Vars | op_desc.attributes | Result |
|---|---|---|---|
| `dynamic_quant` | `M, N` | (any) | both auto-derived from input shape |
| `add_rms_norm` (legacy) | `eps, M, H` | `{"eps": 1e-6}` | `H = x.size(-1); double eps = 1e-06; M = x.numel() / H;` — eps baked, no runtime config |
| `rms_norm` (fm-style) | `eps, inv_h, M, H` | `{"eps": "@pybind:1e-6", "inv_h": "@f:1.0/static_cast<double>(H)"}` | eps is a per-call pybind arg; inv_h precomputed on host (no device `dup+rec`); kernel signature: `rms_norm_custom(x, gamma, *, eps=1e-6)` |
| `leaky_relu` | `slope` | `{"slope": "@pybind:0.01"}` | slope per-call configurable; ModelNew can pass any value |
| `softmax_with_temp` | `temperature` | `{"temperature": 1.0}` | baked at 1.0 |
| `cumsum` | `dim` | `{"dim": -1}` | `int64_t dim = -1;` baked |
| `matmul_custom` | `M, N, K` | `{"M": "@x.size(-2)", "N": "@y.size(-2)", "K": "@x.size(-1)"}` | manual override per-tensor dim derivation |
| `unknown_scalar foo` | `foo` | (not present) | ❌ ValueError; user must add to attributes |

#### Output dtype follows input dtype (NOT op_desc dtype)

When DSL keeps fp32 internally but op_desc declares the public dtype as e.g. fp16, the bridge inserts a cast layer. The **output cast destination dtype is `<first_input>.scalar_type()`**, NOT the op_desc-baked dtype. This way the *same* kernel binary serves fp16 / fp32 / bf16 callers: fp32 input → no cast → fp32 output; fp16 input → cast in → kernel computes fp32 → cast back to fp16; etc. The op_desc dtype is used only to pick the kernel's internal dtype.

### When auto-generation fails

`gen_bridge.py` exits non-zero with a precise reason. Allowed responses:

1. **Fix the DSL** — restructure the DSL to use only supported patterns (most common: bake an awkward scalar as a Python constant).
2. **Add to `op_desc.attributes`** — if the Var represents a tunable attribute, add a default value to `attributes` and re-run.
3. **Hand-write the cpp** once, then in `cake.md` mark stage 5 as `skipped (manual cpp)` for that op. Note in `REVIEW.md` so the next op author can extend `gen_bridge.py`.

