# Inputs and output schema

## Inputs

- **workspace_path** (required): path to `workspace/<op>/` directory containing source files.

## Output schema (v3)

`workspace/<op>/op_classification.json`:

```json
{
  "op": "<op_name>",
  "schema_version": 3,
  "source_sha256": "<sha256 hex of concatenated source>",
  "op_class_tags": ["..."],
  "kb_recommendations": [
    {"path": "...", "reason": "..."}
  ],
  "algorithm_classification": "single_op | fused | other",
  "layered_implementation_plan": {
    "applicable": false,
    "rationale_when_inapplicable": "...",
    "layers": []
  },
  "rationale": "...",
  "source_signatures_observed": ["..."]
}
```

`op_class_tags` is descriptive metadata. `kb_recommendations` is the load-bearing
output for KB manifest construction. **`algorithm_classification` + `layered_implementation_plan`** are the load-bearing outputs for **Tier 3 (P0aau-c35.e, 2026-05-09)**
state machine routing — when `applicable: true`, the orchestrator routes worker
spawns through `await_layer_worker` instead of `await_worker`, building the kernel
one layer at a time per the plan.

### Schema v3 — algorithm_classification + layered_implementation_plan

**`algorithm_classification`** — one of:
- `single_op`: the op is a single algorithmic primitive or trivially-fused with ≤2 sub-steps where layered build adds no diagnostic value (e.g. 1_GELU, 3_Add, 18_FusedAddRmsnorm — 2-step fused but each step is single-line).
- `fused`: the op combines ≥3 distinct algorithmic sub-ops (matmul-chain / attention / MoE / fused-norm-with-quant / multi-stage-backward) where bug-localization at Phase D failure has high cost without per-layer evidence.
- `other`: ambiguous — emit `applicable: false` with a `rationale_when_inapplicable` explaining why layered build won't work for this op (e.g. RNG-driven, non-decomposable, scope-blocked).

**`layered_implementation_plan.applicable`**:
- `true` ONLY when `algorithm_classification == "fused"` AND each sub-op has a clear CPU-truth reference decomposition AND multi-output API contract (if any) is establishable from Layer 1.
- `false` otherwise. When false, `layers: []` and `rationale_when_inapplicable` MUST explain the gap (Tier 3 reviews this field for cousin-op coverage gaps).

**`layered_implementation_plan.layers`** — ordered list, each entry:
```json
{
  "layer": <1-based int>,
  "name": "<short descriptive name e.g. qk_matmul>",
  "sub_op": "<primitive class — matmul / softmax / reduce / scatter / quant / dequant / ...>",
  "inputs": ["<input tensor names from model.py forward signature>"],
  "outputs_added": ["<tensors this layer first produces>"],
  "outputs_placeholder": ["<final-output tensors initialized at Layer 1 with zero-fill, will be filled in later layers>"],
  "outputs_filled": ["<previously-placeholder tensors this layer fills with real values>"],
  "reference_decomposition": "<one-line Python expression callable as ref_layer_N(*inputs) → outputs_added; uses torch ops only>",
  "verify_against": "isolated_layer_ref | full_fixture",
  "optional": false
}
```

**Rules**:
- Layer 1's `outputs_placeholder` MUST list ALL final-output tensors that won't be fully computed until later layers — multi-output API contract established from Layer 1.
- Each subsequent layer's `outputs_filled` ⊆ Layer 1's `outputs_placeholder`. By the final layer, all placeholders must be filled.
- `reference_decomposition` is callable Python — the helper script `precision_eval_layer_ref.py` (Stage 2) builds the layer-N reference from this expression.
- `optional: true` indicates a feature-wiring layer (scale / mask / dropout / GQA / pse) that runs only when the fixture has cases exercising the feature; verify against `full_fixture` instead of an isolated synthetic ref.

**For `single_op`**: emit `algorithm_classification: "single_op"` + `layered_implementation_plan: {"applicable": false, "rationale_when_inapplicable": "single primitive, no fused decomposition", "layers": []}`. Brief construction routes through standard `await_worker`.

**For `other`**: same shape; rationale describes why (non-decomposable / RNG / scope-blocked / etc).

