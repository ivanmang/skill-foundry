## What I do

I read the easyasc DSL file (`{op_name}_dsl.py`), the operator description (`{op_name}_op_desc.json`), AND the autogen aclnn header at `output/{op_name}/easyasc_workspace/{op_name}_raw/build_out/autogen/aclnn_{snake}_custom.h`, then produce two artifacts that wire the kernel to PyTorch:

1. `output/{op_name}/{op_name}.cpp` — pybind cpp using easyasc-style EXECOP dispatch (bypasses CAKE's `pytorch_npu_helper.hpp::EXEC_NPU_CMD`)
2. `output/{op_name}/{op_name}_custom.py` — ModelNew Python wrapper (a passthrough skeleton; needs manual edit if Model has `nn.Parameter` members)

Without these, `ascendc-evaluation` fails on real device with `aicore exception, runtime result = 507015` even though the kernel binary itself is correct, and there is no Python wrapper for the eval harness to load.

Parameter ordering comes entirely from the aclnn header (see [How the aclnn header is used as ground truth](#how-the-aclnn-header-is-used-as-ground-truth)); the DSL AST is used only for input/output classification, Var → dim-alias mapping, output-shape inference, and dtype-cast detection.

## When to invoke

Triggered as **stage 6** of the cake agent workflow (v2.1), AFTER `easyasc-codegen` (stage 5) and before `ascendc-evaluation` (stage 7). The cpp produced here will be:
- Compiled by `generate_pybind.py` during stage 7 (`ascendc-evaluation`)
- Linked at runtime against `libcust_opapi.so` (provided by stage 5's installed `.run`) and `libnnopbase.so` (CANN runtime)

May also be re-run any time the DSL signature OR the aclnn header changes (added a Var, renamed inputs, etc.) — it overwrites `{op_name}.cpp` from scratch. ModelNew is **preserved** if it already exists (so manual nn.Parameter edits survive re-runs).

## Inputs

- `op_name` — the operator name (e.g. `dynamic_quant`)
- `output/{op_name}/{op_name}_dsl.py` — must contain a top-level `@kernel()`-decorated function named `{op_name}_custom`
- `output/{op_name}/{op_name}_op_desc.json` — must have `shape_info.input_shapes[].dtype` and `shape_info.output_shapes[].dtype` (and `.name` for sanity-checking against DSL params). Optionally `shape_info.output_shapes[i].shape_expr` for ops whose output shape can't be inferred from input shapes alone (see Pattern 5 below).
- `output/{op_name}/easyasc_workspace/{op_name}_raw/build_out/autogen/aclnn_{snake}_custom.h` — **must exist**. Produced by `easyasc-codegen --build` (stage 5). If missing, this skill exits non-zero with code 3 — there is no AST-based fallback, by design (the entire reason this skill runs after codegen is to use the header as ground truth).

## Outputs

- `output/{op_name}/{op_name}.cpp` — EXECOP-style pybind. Self-contained: no headers required outside torch_npu's bundled `third_party/acl/inc`. Overwritten on every run.
- `output/{op_name}/{op_name}_custom.py` — ModelNew Python wrapper. **Only written if not present** (preserves manual edits to add nn.Parameter mirroring). Skeleton is a passthrough that calls `custom_ops_lib.{op_name}_custom(*inputs)`.

Also `mkdir -p`s `{op_name}Custom/build_out/` idempotently for standalone runs (the link target itself is owned by `easyasc-codegen`, which produces the `.run`).

The file is structured as:
```
#include <torch/extension.h>
#include <torch_npu/csrc/core/npu/NPUStream.h>
#include <torch_npu/csrc/core/npu/NPUGuard.h>
#include "acl/acl.h"
#include <dlfcn.h>, <mutex>, <vector>, <iostream>

extern "C" forward decls of aclTensor / aclOpExecutor / aclnnStatus

namespace {
  // function-pointer typedefs for GetWorkspace, Exec, aclCreateTensor, aclDestroyTensor
  // std::once_flag-guarded loader that dlopen()s libcust_opapi.so + libnnopbase.so
  //   and dlsym()s aclnn{Camel}Custom + aclnn{Camel}CustomGetWorkspaceSize
  // CHECK_ACL macro
  // toAclTensor helper (uses dlsym'd aclCreateTensor)
}

std::tuple<at::Tensor, ...> {op_name}_custom_impl_npu(args...) {
  std::call_once(g_dl_once, load_aclnn_symbols);

  // shape inference for output tensors (from op_desc.json)
  // scalar inference (M = numel/last_dim, N = last_dim, etc.)
  // device guard + current torch_npu stream

  // EXECOP sequence:
  uint64_t workspace_size = 0;
  aclOpExecutor *executor = nullptr;
  void *workspace_addr = nullptr;
  int ws_ret = g_get_ws(...inputs..., ...scalars..., ...outputs..., &workspace_size, &executor);
  TORCH_CHECK(ws_ret == 0, ...);
  if (workspace_size > 0) CHECK_ACL(aclrtMalloc(&workspace_addr, ws_size, ACL_MEM_MALLOC_HUGE_FIRST));
  int run_ret = g_exec(workspace_addr, workspace_size, executor, acl_stream);
  TORCH_CHECK(run_ret == 0, ...);
  CHECK_ACL(aclrtSynchronizeStream(acl_stream));
  if (workspace_size > 0) CHECK_ACL(aclrtFree(workspace_addr));

  // aclDestroyTensor on each
  return std::make_tuple(outputs...);
}

PYBIND11_MODULE(TORCH_EXTENSION_NAME, m) {
  m.def("{op_name}_custom", &{op_name}_custom_impl_npu, ...);
}
```

