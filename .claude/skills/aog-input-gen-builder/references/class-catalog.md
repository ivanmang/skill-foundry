# aog-input-gen-builder — class capabilities catalog

_Moved verbatim from SKILL.md (SkillsBench Phase 3 slim): known V1
limitations (BLOCK-class), the V1.5/V1.7 unblocked classes with SCHEMA
examples, and per-class express/block decisions. Consult the class you
are generating before emitting BLOCK._

## Known limitations (V1) — current BLOCK-class

1. ~~**Variable-length input lists** (op Cat)~~ — **UNBLOCKED V1.7
   (2026-05-21)**: case_gen now supports `kind="list_of_tensors"` with
   `list_length_plan` sweep + per-item `per_item_shape_derive`. See
   §"V1.7 unblocked: variable-length tensor lists" below for the SCHEMA
   shape. 13_Cat / 14_Split / similar variadic-list ops can now be
   expressed without BLOCK.
2. **FFT / complex tensors** (op#23 HyenaFftSizePaddingRfft) — case_gen
   dtype plan doesn't emit torch.complex64/128. **BLOCK + extension request.**
3. **Dropout RNG reference** (op#15) — reference output depends on RNG
   state; not reproducible bit-exact. Phase O1.5 classifies as
   DET_POLICY=n/a; edge_dataset verification should compare *mask
   distribution* not bit-exact. Skill emits stub with warning.
4. **Docstring parsing is regex-based**, not proper NLP. If the op's
   docstring omits "must be > 0" but the constraint is implicit in the
   formula (e.g. indices into tensor of length N), skill may miss the
   invariant. Orchestrator must review.
5. **Dim-constraint shapes** like NMS `[N, 4]` (last dim must equal 4)
   — case_gen has `base_shape_filter` to reject invalid bases but no
   constructive primitive to PRODUCE valid 4-dim ones. **BLOCK + extension.**

## V1.5 unblocked classes (2026-05-18) — DO express, DO NOT BLOCK

Four previously-BLOCK-class limitations were resolved by case_gen V1.5
(commit `c2262f86`). DO NOT emit BLOCK on these patterns; DO express
them using the new SCHEMA fields.

### 1. Multi-rank ops — use `schema["ranks"]`

When the source contract admits inputs of multiple ranks
(e.g. 5_Cumsum / 8_Sort accept `x` of rank ∈ {1, 2, 3, 4}; 17_AdamW
accepts multi-rank parameter tensors), declare a **list** instead of
a single `rank`:

```python
SCHEMA = {
    "tensor_inputs": [{"name": "x", "role": "operand"}],
    "scalar_inputs": [...],
    "tensor_output": "out",
    "ranks": [1, 2, 3, 4],   # ← was: "rank": 4 (silent coverage reduction)
}
```

`generate_cases` loops per rank internally + merges. Each case carries
`meta.rank` for downstream filtering. `_shape_plan` already supports
rank 1..4 (1D / 2D / 3D-d3_* / 4D-d4_*) so multi-rank gets the
typical+edge shape coverage for each rank.

### 2. Multi-dtype ops — use `schema["dtypes"]`

When the reference is dtype-branched (5_Cumsum: CPU `np.cumsum` for
fp32/fp16, NPU `torch.cumsum` for bf16) OR when validating multiple
dtypes is required (sort / topk on fp32/fp16/bf16), declare a list:

```python
SCHEMA = {
    ...
    "dtypes": [torch.float32, torch.float16, torch.bfloat16],
}
```

`generate_cases` loops per dtype + merges. Each case carries
`meta.dtype` (str tag like `"float32"`). Tensor data is generated in
the per-case dtype. The single-dtype `dtype=` kwarg on
`generate_cases()` remains the V1 path; if `schema["dtypes"]` is
declared, it takes precedence.

### 3. Cross-scalar dependencies — use 2-arg `derive`

When one scalar's value depends on another scalar (e.g. TopK's `k`
depends on `dim` AND base_shape — `k = min(shape[dim], 8)`), declare
the derive with two parameters:

```python
def derive_dim(base_shape):  # 1-arg, V1 unchanged
    return -1

def derive_k(base_shape, scalars):  # 2-arg, NEW V1.5
    dim = scalars["dim"]
    return min(base_shape[dim], 8)

SCHEMA = {
    "scalar_inputs": [
        {"name": "dim", "dtype": "int", "default": 0, "derive": derive_dim},
        {"name": "k",   "dtype": "int", "default": 1, "derive": derive_k},
    ],
    ...
}
```

The skill inspects the callable signature at runtime: 1-param keeps
V1 semantics (base_shape only), 2-param gets `(base_shape, scalars)`
where `scalars` is the dict of already-resolved scalars from the same
case. Scalars are resolved in **declaration order** — a later derive
can reference any earlier scalar by name.

### 5. Rank-dependent variable-length tuple — use `tuple_of_int` + `length_derive`

(Added 2026-05-06 as case_gen "P0aaa task #105", documented in SKILL.md
2026-05-19. Previously this class was incorrectly emitting BLOCK because
the skill didn't surface the primitive.)

When a scalar parameter is a tuple of ints whose length depends on the
input tensor's rank (e.g. 15_Pad's `pad: tuple` — must have 2 ints per
padded dim, so `len(pad) = 2 * rank`), declare a `tuple_of_int` scalar
with `length_derive`:

```python
SCHEMA = {
    "op_name": "15_Pad",
    "tensor_inputs": [{"name": "x", "role": "operand"}],
    "scalar_inputs": [
        {"name": "pad", "dtype": "tuple_of_int",
         "length_derive": lambda base_shape: 2 * len(base_shape),
         "value_range": (0, 5)},     # each int drawn uniformly from [0, 5]
        {"name": "mode", "dtype": "str", "default": "constant",
         "probe_values": ["constant", "reflect", "replicate"]},
        # Note: `value` only meaningful when mode=="constant" — case_gen
        # passes it through as-is; the harness's CPU-truth bundler calls
        # Model.forward with all scalars; the model implementation should
        # ignore `value` when mode != "constant" (PyTorch's pad behavior).
        {"name": "value", "dtype": "float", "default": 0.0,
         "probe_values": [0.0, 1.0, -1.0]},
    ],
    "tensor_output": "out",
    "ranks": [2, 3, 4],
    "dtypes": [torch.float32, torch.float16],
}
```

`length_derive(base_shape)` returns the tuple's length; values are drawn
uniformly from `value_range` (default `(0, 5)`). If you also declare
`derive`, it overrides `length_derive` for that case.

For ops where a scalar's validity depends on another scalar's value
(15_Pad's `value` only used when `mode == "constant"`), the current
recipe is to **declare both scalars unconditionally** and let
Model.forward / the kernel ignore the irrelevant one. The case_gen layer
does not yet support conditional scalar sampling (`applies_when`); if
you need that semantic, BLOCK with note "applies_when conditional
scalar sampling not yet in case_gen — needs primitive extension".

### 6. Optional-tensor inputs (`weight=None, bias=None`)

**V1.6.B (2026-05-19, DEBT-069 Gap A): use `optional=True`**

When `forward()` declares optional tensor parameters that default to
`None` (e.g. 10_LayerNorm `forward(x, normalized_shape, weight=None,
bias=None)`, 25_NLLLoss `forward(input, target, weight=None, ...)`),
declare those tensors with `optional=True`. case_gen forks each case
into 2 variants: tensor materialized + tensor absent (`inputs[name] = None`).
With k optional tensors, case count multiplies by 2^k (all-pairs of
presence states).

```python
SCHEMA = {
    "tensor_inputs": [
        {"name": "x", "role": "operand"},
        {"name": "weight", "optional": True,
         "shape_derive": lambda base: [base[-1]]},
        {"name": "bias",   "optional": True,
         "shape_derive": lambda base: [base[-1]]},
    ],
    "scalar_inputs": [
        {"name": "normalized_shape", "dtype": "tuple_of_int",
         "length_derive": lambda base: 1,
         "value_range": (None, None)},
    ],
    ...
}
```

Behavior:
- Each base case forks into `2^k` cases where k = count of optional tensors
- Absent-case `inputs[name]` is Python `None` — Model.forward(weight=None)
  short-circuits PyTorch's un-weighted reduction path
- Per-case meta records `optional_<name>_present: True | False` for downstream
  filtering
- Case name suffix `_<name>T` or `_<name>F` indicates presence per tensor

Empirical anchor (2026-05-19): 25_NLLLoss kw-5 1-char fix (`wsum > 0.0f`
→ `wsum != 0.0f`) only catchable because the failing case had weight
present. With `optional=True`, both the weight-present and weight=None
paths get tested per case → kernel that crashes on `weight is None`
or that always reads `weight[target[i]]` without presence check gets
caught.

### 7. Variable-length tensor lists (`tensors: list[Tensor]`)

**V1.7 (2026-05-21, 13_Cat BLOCK class closure): use `kind="list_of_tensors"`**

When `forward()` accepts a Python list of tensors of variable length
(13_Cat `forward(tensors: list, dim: int)`, 14_Split-merge, block_diag,
etc.), declare with `kind="list_of_tensors"` + `list_length_plan`.
case_gen forks each case once per list length, producing a Python list
of N tensors per fork in `inputs[name]`.

```python
SCHEMA = {
    "tensor_inputs": [
        {
            "name": "tensors",
            "kind": "list_of_tensors",
            "list_length_plan": [2, 3, 4],  # sweep N ∈ {2, 3, 4}
            # OPTIONAL per-item shape: omit → all items use base_shape (uniform)
            # 3-arg: lambda(base_shape, item_idx, list_length) → shape_list
            # 4-arg: lambda(base_shape, item_idx, list_length, scalars) → shape_list
            "per_item_shape_derive": lambda s, i, N: [s[0] + i * 16] + list(s[1:]),
        },
    ],
    "scalar_inputs": [
        {"name": "dim", "dtype": "int", "default": 0, "probe_values": [0, 1, -1]},
    ],
    ...
}
```

Behavior:
- Each base case forks into `len(list_length_plan)` cases (multiplies case count).
- Per-case `inputs[name]` is a Python `list[torch.Tensor]` of length N.
- `per_item_shape_derive` can produce non-uniform shapes — e.g. concat along
  dim 0 where each item has a different dim-0 size.
- Per-case meta records `list_length_<name>: N` for filtering.
- Case name suffix `_<name>N<value>` indicates the list length per case.

For non-uniform concat-along-dim shapes (the 13_Cat use case), use the
4-arg form to read `scalars["dim"]` and vary only the concat axis:

```python
def per_item_shape(base_shape, i, N, scalars):
    dim = int(scalars.get("dim", 0)) % len(base_shape)
    s = list(base_shape)
    s[dim] = s[dim] + i * 16   # only the concat-axis varies
    return s
```

Empirical anchor (2026-05-21): 13_Cat documented as the canonical
BLOCK-class case in `SKILL.md` V1 §"Known limitations" #1. Without this
primitive, the skill correctly emitted `O2_5_BLOCK.md` (per P0aaa: no
silent restriction). With V1.7, 13_Cat / 14_Split / similar variadic
ops can be expressed; BLOCK is no longer required.

If `value_range` doesn't work because elements must EQUAL specific shape
indices (not just uniform-random), use `derive` to return the exact
tuple:

```python
{"name": "normalized_shape", "dtype": "tuple_of_int",
 "derive": lambda base: tuple([base[-1]])}   # last-dim only
```

### 4. Rank-dependent probe values — use callable `probe_values`

When a scalar's probe set depends on the rank (e.g. `dim` for rank=4
admits {-4..3}, for rank=1 admits {-1, 0}), declare `probe_values` as
a callable:

```python
SCHEMA = {
    "scalar_inputs": [
        {"name": "dim", "dtype": "int", "default": 0,
         "probe_values": lambda rank: list(range(-rank, rank))},
    ],
    "ranks": [1, 2, 3, 4],
    ...
}
```

Or shape-dependent (use parameter name `base_shape` to pick this form):

```python
"probe_values": lambda base_shape: list(range(-len(base_shape), len(base_shape)))
```

Currently applied in scalar-only mode + sign_off cross-probe pairs.
Tensor-mode Band C probe loop is not yet implemented; if you need
explicit scalar sweep at base_shape for a tensor-mode op, emit a BLOCK
with note "tensor-mode Band C probe not yet implemented".

### Worked schema — 5_Cumsum

```python
SCHEMA = {
    "op_name": "5_Cumsum",
    "formula": "out = torch.cumsum(x, dim=dim)  # prefix-sum along axis",
    "tensor_inputs": [{"name": "x", "role": "operand"}],
    "scalar_inputs": [
        {"name": "dim", "dtype": "int", "default": 0,
         "derive": lambda base_shape: -1},  # last axis works for any rank
    ],
    "tensor_output": "out",
    "ranks": [1, 2, 3, 4],
    "dtypes": [torch.float32, torch.float16, torch.bfloat16],
}
```

Produces `4 ranks × 3 dtypes × N_shape_plan` cases. No silent coverage
reduction. No BLOCK.

### Worked schema — 9_TopK (cross-scalar dependency)

```python
def derive_k(base_shape, scalars):
    return min(base_shape[scalars["dim"]], 8)

SCHEMA = {
    "op_name": "9_TopK",
    "tensor_inputs": [{"name": "x", "role": "operand"}],
    "scalar_inputs": [
        {"name": "k",        "dtype": "int", "default": 1, "derive": derive_k},
        {"name": "dim",      "dtype": "int", "default": 0,
         "derive": lambda base_shape: -1},
        {"name": "largest",  "dtype": "bool", "default": True,
         "probe_values": [True, False]},
        {"name": "sorted",   "dtype": "bool", "default": True,
         "probe_values": [True, False]},
    ],
    "tensor_output": "out",
    "ranks": [1, 2, 3, 4],
    "dtypes": [torch.float32, torch.float16, torch.bfloat16],
}
```

Note `k` is declared AFTER `dim` so `derive_k` can read
`scalars["dim"]` from the already-resolved dict.

