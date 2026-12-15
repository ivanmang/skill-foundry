## Anti-patterns (must avoid)

- **Don't recurse into `op_taxonomy.py`'s `OP_TAGS`**. That's the very thing this skill replaces.
- **Don't tag plumbing as compute character**. KV cache index-write is `stateful-cache`, NOT additionally `scatter-gather`. cos/sin shape-1 expand inside a fused op is plumbing, NOT `broadcast`.
- **Don't fabricate KB paths**. The tag→KB tables in §Step 2 are authoritative for v2. If you cite a section not in those tables, verify with Glob or omit.
- **Don't silently use undeclared target-side code as truth.** Any target, sibling,
  or archive source consulted for classification must be provenance-recorded and
  remains non-authoritative; migration truth is the fresh source-architecture NPU capture.
- **Don't tag `reference-ub` unless meaningful**. For non-transcendental deterministic ops, omit. For transcendentals, default-include (the libm-vs-NPU gap is real).

For AscendC-source-other-soc inputs (Atlas A2 / older arch), apply same compute-structure tag table; the primitives are similar names.

## Output handoff

Write `workspace/<op>/op_classification.json`. Print summary line. Exit.

If JSON write fails or content invalid, write `workspace/<op>/op_classification.error` with the error reason — Python orchestrator caller falls back to default-only KB load + warns.

## Provenance

- v1 (P0aaj 2026-05-06): initial draft
- v2 (P0aak 2026-05-07): post-validation iteration. Two test agents (1_gelu, 12_kvrms) found:
  - Free-form-vs-canonical tag confusion → resolved (descriptive metadata, KB recs are load-bearing)
  - `reference-ub` ambiguity → fixed with positive/negative examples
  - Source-language tags ungated → dropped (no distinct KB)
  - Path verification expensive → curated tag→KB tables in §Step 2
  - mtime cache fragile → content-hash (`source_sha256`)
  - Large-file sampling → 50KB head+tail+grep strategy
  - Source coverage gaps → source-signature guidance expanded
  - Multi-tag layering → §Step 3 explicit + plumbing anti-pattern
- v3 (P0aau-c35.e 2026-05-09): Tier 3 layered fused-op methodology. Origin:
  3_FusionAttention C35 audit showed fused-op single-shot worker spawn has zero
  diagnostic granularity at Phase D failure. Schema gains
  `algorithm_classification` + `layered_implementation_plan`; classifier walks
  `model.py.forward` to enumerate sub-ops and emit per-layer reference
  decomposition + multi-output API contract from Layer 1. State machine
  routing (Stage 2) reads `applicable: true` to dispatch through
  `await_layer_worker`. Backward-compat: schema_version=2 readers ignore the
  new fields; brief construction tolerates absent fields by falling back to
  standard `await_worker` routing.

- v3.1 (task#31 2026-06-04): added the `matmul` compute-structure tag and the `attention` op-family tag (the FA-vs-Sinkhorn structural discriminator) + structural-detection guidance. The `attention` tag lets `is_fa_class` narrow to `ATTENTION`; the deterministic op-name backstop (`is_attention_named`) remains a safety net because tag emission is probabilistic. Design: `docs/design/FA_CLASS_DESIGN_NOTES.md#task31-classifier-fa-structural-tag-design`.

C34 of /aog-self-critic flags the bench-name-keyed regression class this skill prevents.
