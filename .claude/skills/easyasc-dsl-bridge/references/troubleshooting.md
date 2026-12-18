## Troubleshooting

| Symptom | Likely cause | Action |
|---|---|---|
| `gen_bridge.py: autogen directory not found` (exit 3) | easyasc-codegen (stage 5) didn't finish building | Re-run `run_codegen.py {op_name} --build`; verify `build_out/autogen/aclnn_*.h` exists before retrying |
| `gen_bridge.py: function aclnn{Op}CustomGetWorkspaceSize not found in <header>` (exit 4) | Kernel name in DSL doesn't match what easyasc-codegen registered | Confirm DSL has `def {op_name}_custom(...)`; sometimes easyasc renames internal capitals — the header is authoritative |
| `gen_bridge.py: header tensor X cannot be matched to any remaining DSL tensor` (exit 4) | Header has more tensors than DSL declared | Either DSL is missing an input/output, or the header dropped a tensor unexpectedly — check whether codegen optimized something away |
| `gen_bridge.py: header scalar X cannot be matched to any remaining DSL Var` (exit 4) | Header expects a runtime scalar that DSL doesn't declare | Add a corresponding `Var` to the DSL kernel signature with the same name |
| `gen_bridge.py: kernel function `{op_name}_custom` not found` (exit 2) | DSL function name doesn't match | Fix DSL — function MUST be named `{op_name}_custom` |
| `gen_bridge.py: scalar derivation not supported` (exit 2) | DSL has Var with name unknown to dim-alias rules AND not in op_desc.attributes | Add value to `op_desc.json` attributes or rename Var to dim alias (M/N/H/D/K) |
| `gen_bridge.py: cannot infer output shape for 'foo'` (exit 2) | The output's shape in `op_desc.json` doesn't match any of the 5 supported patterns | Add `shape_expr` to the output decl in `op_desc.json` (see Pattern 5), or extend `infer_output_shape_expr` in `gen_bridge.py`, or hand-write cpp |
| Compile fails: `aclTensor does not name a type` | Wrong include path | Already handled by the generator's forward-declaration; if you see this, you're using a stale `gen_bridge.py` |
| Runtime `aclnnXxx not in libcust_opapi.so` | The `.run` from stage 5 wasn't installed yet, or `ASCEND_CUSTOM_OPP_PATH` not sourced | `source output/{op_name}/vendors/customize/bin/set_env.bash` before running evaluation |
| Runtime aclnn returns 161001 (PARAM_NULLPTR) | Tensor `.storage().data()` was nullptr — usually means the tensor wasn't moved to NPU | Verify `Model.to(device)` and `inputs.to(device)` precede the call |
| Runtime aclnn returns 361001 (stream not in current ctx) | NPUGuard or device index wrong | Check `input.device().index()` matches the active torch_npu device |
| Runtime aicore exception 507015 (MTE DDR out of range) | Real kernel bug — UB overalloc, mask issue, or out-of-bounds DataCopy | This is **NOT** a bridge issue. Invoke `ascendc-op-debug` per the cake workflow |

## Files

```
skills/easyasc-dsl-bridge/
├── SKILL.md                                 ← this file
├── scripts/
│   └── gen_bridge.py                        ← generator (Python AST + f-string template)
└── tests/
    └── test_shape_infer.py                  ← pytest for the 5 shape patterns + ModelNew skeleton
```

Run tests from the v2 repo root:

```bash
pytest skills/easyasc-dsl-bridge/tests/test_shape_infer.py -v
```
