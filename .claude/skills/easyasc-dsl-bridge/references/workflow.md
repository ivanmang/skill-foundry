## Workflow

1. **Sanity check** that `{op_name}_dsl.py`, `{op_name}_op_desc.json`, AND the aclnn header all exist:
   ```bash
   ls output/{op_name}/{op_name}_dsl.py \
      output/{op_name}/{op_name}_op_desc.json \
      output/{op_name}/easyasc_workspace/{op_name}_raw/build_out/autogen/aclnn_*.h
   ```
   If the header is missing, stage 5 (easyasc-codegen) did not finish — re-run it with `--build` and verify before proceeding here.
2. **Run the generator script**:
   ```bash
   python3 ${CLAUDE_SKILL_DIR}/scripts/gen_bridge.py {op_name} \
       [--work-dir output/{op_name}]
   ```
   This parses the DSL AST + op_desc.json + the aclnn header, then produces the cpp and ModelNew skeleton. cpp overwrites any prior content; ModelNew is preserved if it already exists. The script's stdout reports the resolved call sequence — confirm it matches your mental model of the kernel:
   ```
   call sequence (from header):
     input_tensor   x                const aclTensor *
     input_tensor   residual         const aclTensor *
     input_tensor   weight           const aclTensor *
     scalar         M                int64_t
     scalar         H                int64_t
     output_tensor  y                const aclTensor *
   ```
3. **Validate** the generated files:
   - `{op_name}.cpp` must contain the literal string `aclnn{CamelCase}Custom`.
   - The pybind function name must be `{op_name}_custom`.
   - `{op_name}_custom.py` must be importable: `python -c "import ast; ast.parse(open('output/{op_name}/{op_name}_custom.py').read())"`.
   - Compile-test by running `python3 skills/ascendc-evaluation/scripts/generate_pybind.py {op_name}`. The build must succeed; otherwise re-inspect the DSL signature or extend `gen_bridge.py`.
4. **Edit ModelNew if needed** — the generated skeleton is a passthrough that only handles `forward(*input_tensors)`. If the original `Model` class in `{op_name}_reference.py` has `nn.Parameter` members (weight / bias / scales / etc.), edit `output/{op_name}/{op_name}_custom.py` to mirror them:
   - Copy `Model.__init__`'s parameter declarations into `ModelNew.__init__` verbatim — including any `torch.manual_seed(...)` calls used for deterministic init.
   - Update `forward(...)` to pass those parameters as additional args to `fn(...)`.
   - Update `module_fn(...)` signature to receive them.

   Vars declared in the DSL kernel are typically baked at codegen time and do NOT need to be in `module_fn` — but if your op exposes a runtime Var (e.g. dynamic dim) through the pybind, add it. The bridge script's "call sequence" output tells you which Vars survive into the aclnn signature.
5. **Continue to the next stage** in the cake workflow (`ascendc-evaluation`).

