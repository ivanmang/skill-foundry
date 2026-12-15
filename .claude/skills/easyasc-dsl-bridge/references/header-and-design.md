## How the aclnn header is used as ground truth

`gen_bridge.py` parses the autogen header via `parse_aclnn_header()` to get an ordered list of `(param_name, c_type, kind)` tuples (kind ∈ {tensor, scalar, internal}). The trailing `uint64_t *workspaceSize, aclOpExecutor **executor` are stripped — those are handled by the cpp template.

The remaining ordered params are then matched against DSL entities via `build_call_sequence()`:

| Header param kind | Matching strategy (in order) |
|---|---|
| tensor | (a) case-insensitive name match against DSL inputs+outputs; (b) special case `out` → single remaining DSL output; (c) positional fallback with stderr WARN |
| scalar | (a) case-insensitive name match against DSL Vars; (b) positional fallback with stderr WARN |

DSL Vars that don't appear in the header are **silently skipped** — these are codegen-baked (e.g. an `eps` constant that easyasc inlined). The c++ assignment lines and the call arg list both reflect this filtering.

If the header's c_type for a scalar differs from what DSL+op_desc derived (e.g. DSL said `int64_t` but header says `double`), a stderr message is printed and the header's c_type wins.

Exit codes:
- `0` — cpp produced successfully
- `1` — DSL or op_desc file missing
- `2` — DSL parse error or scalar derivation unsupported
- `3` — aclnn header missing (run easyasc-codegen with --build first)
- `4` — aclnn header could not be parsed

## Bridge cpp design — why these specific patterns

The generator hardcodes three design choices, all derived from real failures seen on 910B2:

1. **`std::call_once`-guarded dlopen of `libcust_opapi.so` (RTLD_LAZY | RTLD_GLOBAL)**
   CAKE's stock helper dlopens `libopapi.so` (the system aclnn library) by default and falls back to `libcust_opapi.so` only if `ASCEND_CUSTOM_OPP_PATH` is set at extension-load time. The fallback path has subtly different stream-context handling. By dlopen'ing `libcust_opapi.so` directly, we both (a) sidestep the env-var ordering issue and (b) keep the dispatch path identical to easyasc's own torchplugin (which **is** the reference that works on real device).
2. **`c10_npu::NPUGuard guard(devidx)` before `getCurrentNPUStream(devidx).stream(false)`**
   Without the guard, calling aclnn from a process where torch_npu has multiple devices initialized produces `stream not in current ctx` (rt 107003 → aclnn 361001). The guard sets the ACL device context to match the tensor's device.
3. **`aclrtMalloc(... ACL_MEM_MALLOC_HUGE_FIRST)` for the workspace, freed after explicit `aclrtSynchronizeStream`**
   PyTorch's `at::empty(...kByte)` allocator returns memory from the caching pool, which is not always huge-page aligned. easyasc's macro uses `aclrtMalloc(... HUGE_FIRST)` to match what the kernel expects. Synchronous free after `SynchronizeStream` avoids leaking workspace across calls.

The generator does **not** create a raw `aclrtCreateStream` — that pollutes torch_npu's stream registry and breaks subsequent torch ops in the same process (verified during debugging).

