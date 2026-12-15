### Step 4 — Recommend KB sections

For each tag identified, look up the table in §Step 2, then use the installed
`knowledge-query` skill with the current platform to resolve any official
b-tier recommendation. Do not scan the knowledge tree. Anti-pattern:
fabricating `OL-XXX` numbers or guessed paths.

Don't repeat default-loaded items: `shared/ALWAYS_LOADED_RULES.md`、`shared/ANTI_PRESSURE_PROTOCOLS.md`、`shared/HIASCEND_DOC_URLS.md`、`$CANNBOT_KNOWLEDGE_ROOT/knowledge/common/platforms/concepts/target_ascend950pr.md`（按 target 路由）以及 brief 构造经 knowledge-query 注入的 OKF top-5 卡片块。The Python brief construction adds these regardless.

Each recommendation must include:
- `path`（插件编排资产使用 `${CLAUDE_PLUGIN_ROOT}/kb/shared/...`；官方 b-tier 使用
  knowledge-query 返回的 `$CANNBOT_KNOWLEDGE_ROOT/knowledge/...` `local_path`。
  API 契约另用 `ascendc-api-knowledge-query`，不存在单一 API catalog。）
- `reason` (one sentence — why this section applies to THIS op, citing the source signature that triggered it)

### Step 4.5 — Determine algorithm_classification + layered_implementation_plan (schema v3, P0aau-c35.e)

After §Step 2-3 (tags) and §Step 4 (KB recs), determine:

**Step 4.5.1 — Pick algorithm_classification**:

Read `model.py` `forward()` carefully. Count distinct algorithmic sub-ops in the
reference decomposition (NOT plumbing — count actual compute primitives like
matmul, softmax, reduce, scatter, quant, dequant). Decision rule:

- **`single_op`**: 1-2 distinct sub-ops where each is a single line of torch
  code (e.g. `out = x * sigmoid(x * 1.702)` — 1 sub-op fused with one elementwise
  multiply; classify single_op). Examples from current backlog: 1_GELU, 3_Add,
  4_Abs, 18_FusedAddRmsnorm (2 sub-ops but each trivially decomposed).
- **`fused`**: ≥3 distinct sub-ops, OR multi-output API contract (returns
  Tuple[...]), OR sub-ops that share intermediate tensors with materialized state
  (e.g. attention's softmax output feeds matmul's input). Examples:
  3_FusionAttention, 6_MoeFinalizeRouting, 9_TopKTopP, 10_SwigluQuant,
  11_DequantSwigluQuant, 12_KvRmsnormRopeCache, 20_FusedRopeWithQkNormAndKvCacheUpdate,
  27_MultiMaskAttentionAggregation, 29_TanhGatedResidualAddBackward.
- **`other`**: stochastic (15_AttentionSoftmaxWithSoftcappingAndDropout), FFT
  (23_HyenaFftSizePaddingRfft — complex tensor decomposition unclear),
  non-decomposable optimizer-update (17_AdamW — algorithmic but state-coupled).

**Step 4.5.2 — Build the layer plan (only if algorithm_classification == "fused")**:

Walk `model.py.forward` line by line. For each line that produces a new
intermediate tensor, ask: "could a CPU-truth `ref_layer_N(*inputs) → outputs_added`
be expressed in one torch expression?" If yes, that's a layer.

Special cases:
- **Multi-output return**: if `forward()` returns Tuple, Layer 1 lists ALL
  Tuple element names in `outputs_placeholder`. Subsequent layers fill them
  via `outputs_filled`.
- **Backward ops**: layer order is gradient-propagation order (Layer 1 = output-side
  gradient, Layer N = input-side gradient). The `reference_decomposition` per
  layer is the corresponding torch.autograd partial.
- **Optional features**: if a feature appears in <30% of fixture cases (e.g. pse
  pre-bias in 1/61 FA cases), wire it as a final `optional: true` layer with
  `verify_against: full_fixture`. The non-feature path doesn't need feature wiring.

**Step 4.5.3 — Self-check before write**:

- Layer 1's `outputs_placeholder` covers ALL final-return-tuple elements? If
  multi-output and missed, regenerate.
- Each layer's `reference_decomposition` is valid Python expression with only
  imported names from torch / math / model.py forward signature? If unclear,
  regenerate.
- Total layer count is reasonable (typical 2-5 mandatory + 1 optional)? More than
  6 layers is suspicious — re-examine if some can merge.
- For non-fused ops: `applicable: false` with rationale string (don't leave
  empty).

If the layer plan can't be cleanly expressed (e.g. iterative algorithm with
data-dependent loop count, fused op where Layer N+1's input shape depends on
Layer N's output values not just dtype), set `applicable: false` with
`rationale_when_inapplicable` explaining the structural blocker. The Tier 3
methodology gracefully degrades — these ops still go through standard
`await_worker` path.

