# A5 Vector Intrinsic IR

Low-level vector intrinsics reference for Ascend A5 (NPU_ARCH 3101).

## Documents

| Document | Description |
|----------|-------------|
| [a5_intrinsic_ir.md](a5_intrinsic_ir.md) | Complete A5 vector intrinsic IR reference with math semantics |
| [vpto_intrinsic_mapping.md](vpto_intrinsic_mapping.md) | VPTO IR ↔ A5 Intrinsic ISA cross-reference, math defs & conflict analysis |
| [vpto-spec-draft.md](vpto-spec-draft.md) | Modified VPTO spec with math definitions and C1–C7 fixes |
| [vpto-spec-changelog.md](vpto-spec-changelog.md) | Changelog, open discussion items (VF/PB/VLOOP user-visibility, etc.) |
| [vpto-use-cases.md](vpto-use-cases.md) | Tile op → ISA decomposition use cases, ISA tricks, compile & verification plan |
| [vpto-use-case-plan.md](vpto-use-case-plan.md) | Per-ISA coverage plan, gap analysis, missing composition patterns |
| [vpto-use-cases-draft.md](vpto-use-cases-draft.md) | Drafted use cases: cmp+sel, transpose, predicate, broadcast, quant/dequant, etc. |
| [vpto-spec-draft-withusecase.md](vpto-spec-draft-withusecase.md) | Latest merged vpto-spec.md + embedded use cases + new sections 6-8 |

## Quick Reference

- **Source:** `__clang_cce_vector_intrinsics.h` in bisheng_compiler
- **Vector Width:** 256 bytes (256×s8, 128×f16, 64×f32, 32×s64)
- **Predication:** Every op takes `vector_bool mask` + `Mode` (ZEROING/MERGING)
- **FP8/FP4:** A5 supports e4m3, e5m2, e8m0, e2m1x2, e1m2x2 formats

## ISA Categories

1. **Predicate** (pge, pset, pld, pst, pmov, psel, ppack)
2. **Load** (vld, vlds, vsldb, vgather)
3. **Store** (vst, vsts, vsstb, vscatter)
4. **Binary Arith** (vadd, vsub, vmul, vdiv, vmax, vmin)
5. **Bitwise** (vand, vor, vxor, vshl, vshr)
6. **Unary** (vabs, vneg, vexp, vln, vsqrt)
7. **Reduction** (vcadd, vcgadd, vcmax, vcmin)
8. **Conversion** (vcvt, vcvtfi, vcvtif, vpack)
9. **Rearrange** (vdup, vmov, vintlv, vslide, vsqz)
10. **Fused** (vaddrelu, vaxpy, vmulscvt)

## Related

- [../INDEX.md](../INDEX.md) - PTO-ISA documentation
- [../../ascendc/micro_api/INDEX.md](../../ascendc/micro_api/INDEX.md) - AscendC MicroAPI analysis
