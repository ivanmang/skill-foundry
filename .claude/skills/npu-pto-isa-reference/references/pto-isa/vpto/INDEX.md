# VPTO (Vector PTO) Index

VPTO is the Vector PTO Intermediate Representation — a low-level compiler IR bridging PyPTO/PTO-ISA and the Ascend 950 vector execution unit. It provides explicit control over pipelines, DMA, and vector operations at the hardware level.

## Documents

| File | Purpose | Status |
|------|---------|--------|
| [01-pipeline-sync.md](01-pipeline-sync.md) | `pto.set_flag` / `pto.wait_flag` synchronization primitives for MTE2, PIPE_V, MTE3 | ✅ |
| [02-dma-copy.md](02-dma-copy.md) | DMA loop stride configuration and GM↔UB copy operations | ✅ |
| [vpto-spec-merged-draft.md](vpto-spec-merged-draft.md) | Merged VPTO spec (base: vpto-spec.md + A5 intrinsic IR additions); DRAFT for review | 🔲 Draft |
| [vpto_a5_merge_analysis.md](vpto_a5_merge_analysis.md) | Mismatch analysis between vpto-spec.md and a5_intrinsic_ir.md; merge recommendations | ✅ |

## Relation to Other Domains

| Question | Go here |
|----------|---------|
| A5 intrinsic IR ops and types | [../a5_intrinsic/INDEX.md](../a5_intrinsic/INDEX.md) |
| How VPTO fits in the compiler pipeline | [../../pypto/ptoas_e2e_pipeline.md](../../pypto/ptoas_e2e_pipeline.md) |
| Architecture naming (Ascend 950 vs A5, DAE vs OOO) | [vpto_a5_merge_analysis.md](vpto_a5_merge_analysis.md) §1.1 |
| Pipeline sync in the context of SSBUF | [../../debugging/ssbuf-debug.md](../../debugging/ssbuf-debug.md) |

## Key Concepts

- **DAE (Decoupled Access-Execute):** MTE2 (GM→UB) and MTE3 (UB→GM) run asynchronously from PIPE_V; explicit `set_flag`/`wait_flag` required
- **`pto.*` naming:** VPTO ops use `pto.` prefix; maps to `__builtin_cce_*` CCE intrinsics
- **Vector register:** `!pto.vreg<NxT>` — 256 bytes fixed, N elements of type T
- **Loop stride DMA:** Multi-level nested loop for non-contiguous GM transfers (must configure before `copy_gm_to_ubuf`)

## Known Mismatches (Merge TODO)

- Architecture naming: "Ascend 950" (vpto-spec) vs "A5 / NPU_ARCH 3101" (a5_intrinsic) — same chip, different abstraction layers
- Predicate type: `!pto.mask` (opaque) vs `preg<N×iK>` (explicit bits-per-element)
- See full analysis: [vpto_a5_merge_analysis.md](vpto_a5_merge_analysis.md)
