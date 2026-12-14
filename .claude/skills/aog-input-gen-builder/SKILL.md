---
name: aog-input-gen-builder
description: >
  Phase O2.5 input_gen.py + edge dataset generator for the bundled orchestrator.
  Reads a source-architecture AscendC package or a differentiable forward spec, infers
  the case_gen SCHEMA (tensor_inputs,
  scalar_inputs, shape_derive, invariants), and emits a ready-to-run
  input_gen.py under `workspace/{op}/`. Running that script produces the
  edge_inputs.pt + manifest.json artifacts the workflow_critic enforces at
  `O2_5.B.*` — removing the "hand-write input_gen.py per op" burden that
  used to make orchestrators reach for `.workflow_exception_O2_5` waivers.
  Use when Phase O2.5 needs deterministic edge inputs for a new operator.

  Status: V1 (2026-04-24). Three templates (simple / fused / scalar-shaped)
  cover the patterns seen in ops #3, #5, #6, #11, #20, #24, #25. Complex
  cases (FFT op#23, variable-length lists) still need manual authoring
  but should be rare.
category: ascendc-dev
license: CANN Open Software License Agreement Version 2.0
origin: cannbot
maturity: ready
owner: cannbot
---

# /aog-input-gen-builder


> **Anti-pressure protocols (MANDATORY, load first)**: read `${CLAUDE_PLUGIN_ROOT}/kb/shared/ANTI_PRESSURE_PROTOCOLS.md` before any decision. P1–P8 are LLM-pressure drift modes (user-watching, context-filling, batch-throughput, simple-op assumption, failure discomfort, infrastructure friction, closure desire, tool-path-of-least-resistance) that override technical rules under load. Cite the relevant Px at every high-leverage decision point (spawn / done / PARTIAL / skip-verify).

Invoked from the bundled orchestrator's Phase O2.5 Step 1 for migration or
backward generation, or by a human directly. Produces
`workspace/{op}/input_gen.py` + (after running it)
`edge_inputs.pt` + `manifest.json` + `edge_dataset.pt` — the four artifacts
the workflow_critic `O2_5.B.art{1..4}` rules require before aog-kernel-worker
is allowed to spawn.

## When to invoke

- **From the bundled orchestrator** (primary use): Phase O2.5 Step 1, immediately
  after the source contract or differentiable forward specification is staged.
  Any op that doesn't already have a
  valid `workspace/{op}/input_gen.py` + artifacts triggers this skill.
- **Standalone**: `Skill(name="aog-input-gen-builder", args="<op_source_path> [workspace_dir]")`
  produces a SCHEMA-ready `input_gen.py` at workspace_dir (default `workspace/{op_slug}/`).

Do NOT invoke when:
- `workspace/{op}/input_gen.py` already exists AND passes critic check
  (has `from case_gen import` + `COVERAGE_TIER` string constant).

## Contract

### Input
- `source_path`: absolute path to one of:
  - Source-architecture AscendC operator directory for `port_a3_to_a5`
  - PyTorch forward spec with `BACKWARD_SPEC` for `backward`
- `workspace_dir`: (optional) where to write `input_gen.py`. Default:
  `workspace/{lowercase_op_name}/`

### Output (files written to workspace_dir)
- `input_gen.py` — always (ready-to-run, passes critic inv1)
- After running `python3 input_gen.py`:
  - `edge_inputs.pt` — initial inputs
  - `manifest.json` — metadata, case list, sha256
- After running on-A5 edge_runner.py (for float-sensitive ops) OR in-python
  reference (for int-only ops):
  - `edge_dataset.pt` — inputs + reference outputs

## Workflow (5 steps)

### Step 1 — Read source

Identify the op class (`simple` / `fused` / `scalar-shaped` / `other`):

| Class | Markers | Template |
|-------|---------|----------|
| `simple` | Single return tensor, 1-3 input tensors, same shape, single dtype; no shape_derive needed | `templates/input_gen.simple.py` |
| `fused` | Multiple shape-related tensors (e.g. `[N,2H]` + `[1,2H]` + `[N,1]`); may have scalar probe values | `templates/input_gen.fused.py` |
| `scalar-shaped` | Tensor shapes depend on scalar input values (e.g. op#3: `sampled_token_ids=[num_queries,1]`) | `templates/input_gen.scalar_shaped.py` |
| `other` | In-place mutation on multiple tensors, variable-length lists, FFT rank variants, dropout RNG | Emit `scalar-shaped` stub + `# TODO:` markers + surface the ambiguity to user |

Read:
1. The Model class `forward()` signature — argument names + type annotations
2. The Model class docstring — dtype (look for `dtype: int64`, `torch.float16`), shape hints (`[num_seqs,]`, `[N, H]`), constraints (`Must be > 0`, `non-negative`, `index into ...`)
3. Committed source tests/fixtures or forward-spec examples, when present —
   actual shape patterns, scalar default values, and variation range

### Step 2 — Classify each input

For each argument in `forward(self, <args>)`:

**Tensor inputs** (infer):
- `dtype`: from docstring (`dtype: int64` → `torch.int64`) or a committed source case (`"dtype": "bf16"`)
- `shape_derive`: examine source cases — how does this tensor's shape relate to base_shape?
  - Always `base_shape` → no `shape_derive` needed (simple case)
  - Different rank / broadcast → `shape_derive: lambda s: [...]`
  - Shape depends on a scalar → `shape_derive: lambda s, sc: [sc["<scalar>"], ...]`
- `invariant` (from docstring keywords):
  - "index into" / "token id" / "mapping" / "permutation" → `"permutation"` (if shape matches output numel) or `"index_range:<scalar>"` (if indices into another tensor)
  - "non-negative" / ">= 0" → `"non_negative"`
  - "positive" / "must be > 0" / "seq_len" / "count" → `"positive"`
- `int_range` (for int tensors without invariant): examine source-case value ranges; default `(0, 1000)` is safe for general int64.

**Scalar inputs** (infer):
- `dtype`: `"int"` for named counts / indices; `"float"` for scale factors; `"bool"` for flags; `"str"` for enum modes
- `default`: from the first committed source case, or the most common value across cases
- `probe_values`: union of all distinct values seen in source cases (deduplicated, sorted)
- `derive(base_shape)`: if the scalar value equals a dimension of any tensor's shape (e.g. `num_seqs == input_tokens.shape[0]`), emit `lambda s: s[0]` (or equivalent). Skip `probe_values` when `derive` is set — the two are mutually exclusive by design (Band C skips derived scalars).
- `invariant`: "positive" / "non_negative" for counts; "le:<other>" for tight dependencies (informational, not enforced in case_gen yet)

### Step 3 — Pick template + fill SCHEMA

Copy the appropriate template from `templates/input_gen.<class>.py` to `workspace/{op}/input_gen.py`, replace:
- `<<<OP_NAME>>>`
- `<<<FORMULA>>>` — one-line pseudo-code from the docstring
- `<<<SCHEMA>>>` — the filled SCHEMA dict
- `<<<DTYPE>>>` — `torch.int64` / `torch.float32` / etc (global default; per-tensor override via `dtype` in tensor_input)
- `<<<COVERAGE_TIER>>>` — `pilot` for fast iteration, `sign_off` for archival op, `production` rarely.

Validate BEFORE writing the file:
- SCHEMA dict is syntactically valid Python (`ast.parse` the emitted SCHEMA lines)
- Every tensor_input has a `name`
- Every scalar with `derive` has no `probe_values` (mutually exclusive)
- If rank=1 and all tensor shape_derive produce `[base[0]]`, consider using no `shape_derive` (simpler SCHEMA)

### Step 4 — Run input_gen.py + validate

```bash
cd workspace/{op}
python3 input_gen.py
```

Expected stdout: `wrote edge_inputs.pt ({N} cases) + manifest.json` where N is
- `pilot`: 12-18
- `sign_off`: 28-45
- `production`: 50-80

Fail modes + fixes:
- `RuntimeError: input_gen.py was NOT customized per op` → SCHEMA has placeholder `<<<>>>` markers left in; re-check Step 3
- `ValueError: base_shape_filter excludes default base_shape AND every shape_plan entry` → filter is too strict; loosen `base_shape_filter` OR adjust `rank`
- `ValueError: shape_derive returned ... must be list[int]` → shape_derive callable returned a negative or non-int dim; check arithmetic
- `invariant=...<scalar>... must be positive integer` → scalar referenced by `index_range:<scalar>` evaluated to 0/negative; check its `derive` or `default`

### Step 5 — Produce edge_dataset.pt

Two paths:

**Path A — int-only op (no float rounding)**: reference is computable in pure Python/CPU bit-exact. Write a small `compute_reference.py` next to `input_gen.py` that loads `edge_inputs.pt`, applies the formula in Python, saves `edge_dataset.pt`. No A5 round-trip needed.

**Path B — float op (CANN/torch_npu reference needed)**: write an `edge_runner.py` adapted from `workspace/moefinalizerouting/edge_runner.py` (stage_dir pattern, `.npu().contiguous()` standard). Transfer to A5 via stage dir, run, scp back. This is the same pattern as op#5/op#6.

The skill emits a stub of the appropriate path based on input dtypes (all-int → Path A, any float → Path B). User/orchestrator adjusts the formula.

## Templates

See `templates/` for the three starting points:

- `input_gen.simple.py` — 1-3 tensors, same shape, no scalars or simple probe_values; rank 1-4. Covers op#5 (was overshooting for this class, this template is the MINIMUM SCHEMA).
- `input_gen.fused.py` — multi-tensor with shape_derive for broadcast relationships; rank 2-4. Covers ops #6 (MoeFinalizeRouting: 7 tensors, multiple shape_derive) and #11 (DequantSwigluQuant: shape-interdep).
- `input_gen.scalar_shaped.py` — tensor shapes depend on scalar values, scalars derived from base_shape; rank 1-2. Covers op#3 (AdvanceStepFlashattn) and similar vLLM-style ops.

## Integration with the bundled orchestrator

Phase O2.5 Step 1 should invoke this skill BEFORE any attempt to write input_gen.py manually. Orchestrator workflow:

```
# Phase O2.5 Step 1 (migration/backward)
if not (workspace/{op}/input_gen.py exists AND passes critic inv1):
    Skill(name="aog-input-gen-builder",
          args=f"{source_contract_path} workspace/{op}")
    # Now workspace/{op}/input_gen.py exists with valid SCHEMA

# Step 2: run input_gen.py to produce edge_inputs.pt + manifest.json
bash: cd workspace/{op} && python3 input_gen.py

# Step 3: produce edge_dataset.pt (Path A or B per dtype)
# ...
```

When the skill cannot confidently infer a field, it emits it with a
`# TODO: orchestrator review` comment and stops short of running
`python3 input_gen.py`. Orchestrator finalizes the SCHEMA (guided by the
TODOs), then runs it. If the TODO cannot be resolved even with domain
knowledge, orchestrator may file a case_gen feature request (DEBT) but
should NOT fall back to `.workflow_exception_O2_5` — that path is for
genuine engine-level gaps, not authoring-ergonomics gaps (aog-self-critic C17).

## CRITICAL RULE (P0aaa, 2026-05-06): Input requirements are immutable

**Never restrict the operator's input space to fit case_gen's expressive
power.** If the source contract or differentiable forward specification admits inputs that the current
case_gen SCHEMA cannot express (e.g. non-square chained matmul `[M,K1] →
[K1,N1] → [N1,N2]` with K1≠N1≠N2 needs rank-4 base_shape; rank-dependent
tuple lengths; dim-constrained shapes like NMS `[N, 4]`), the skill MUST:

1. **Emit BLOCK** with explicit engine-extension request, citing what
   primitive is missing. Do NOT write `input_gen.py`.
2. **Open a DEBT entry** for the missing case_gen primitive (the same
   DEBT may already exist; check `docs/DEBT.md`).
3. **Refuse to silently restrict** — e.g. simplifying chained-matmul to
   K=N square case is silent coverage fraud. The kernel passing on
   K=N doesn't validate the spec's K≠N admission.
4. **Refuse to emit `coverage_completeness: degraded`** — that's the
   same fraud with a label.

The acceptable outcomes are: (a) fully express the spec in SCHEMA and
proceed; (b) BLOCK + file engine extension request. There is no third
option.

User direction 2026-05-06: "we cannot modify or simplify the input
requirement." Caught when V1 of this skill silently restricted L4 2_FFN
to K=N square cases.


## Class capabilities (consult before BLOCK)

Known limitations (current BLOCK-class) and the V1.5/V1.7 **unblocked** classes
(multi-rank, variable-length tensor lists, …) with their SCHEMA shapes live in
`references/class-catalog.md`. Rule: before emitting BLOCK for a pattern, check
whether a case_gen version already unblocked it.

## When NOT to use

- Not for ops whose `input_gen.py` already exists — this skill authors it from scratch.
- Not for output-side golden tensors or performance fixtures — input generation only.

Fallback: if `case_gen` is unavailable or a class is not in the catalog, emit BLOCK
with an explicit extension request naming the class and the missing SCHEMA
feature — do not approximate with an unsupported field.

## Provenance

Built 2026-04-24 after a correction that op generation must enter the complete
Skill-driven workflow instead of being hand-driven. Covers the Phase O2.5 automation gap previously
documented in handover §"未 codify 的隐含知识" #4 (case_gen invariants)
and the absence of an input_gen.py authoring skill. See
`${CLAUDE_PLUGIN_ROOT}/skills/aog-self-critic/SKILL.md` §C17 for the full incident analysis.
