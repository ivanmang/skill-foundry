# AscendC

Huawei C++ kernel-development framework for Ascend NPU. Layers from highest-level `adv_api` down to low-level `micro_api` intrinsics. Kernels are compiled through the CANN compiler → PTO-ISA assembly pipeline.

## Knowledge Base

| Directory | Documented | Description |
|-----------|-----------|-------------|
| [micro_api/](micro_api/INDEX.md) | ✅ | Low-level vector intrinsics (`AscendC::MicroAPI`): `RegTensor<T>`, `MaskReg`, `AddrReg`, group reductions |
| adv_api/ | 🔲 TBD | High-level operators: softmax, matmul, layernorm, flash-attention |
| basic_api/ | 🔲 TBD | Mid-level tensor ops: DataCopy, SetValue, Reduce |
| simt_api/ | 🔲 TBD | SIMT-style programming model (single-source, thread-indexed) |
| c_api/ | 🔲 TBD | C interface for external callers |

## API Layer Quick Reference

```
adv_api   →  softmax(), matmul(), layernorm()        [highest abstraction]
basic_api →  DataCopy(), SetValue(), Reduce()
micro_api →  VecAdd(), VecMul(), MaskReg, AddrReg    [documented here]
simt_api  →  SIMT thread indexing
c_api     →  C wrapper functions                      [lowest user-facing]
             ↓
         PTO-ISA / VPTO IR
             ↓
         Hardware (A5 vector unit, MTE2/MTE3)
```

## When to Use This Section

| Task | Go here |
|------|---------|
| Understanding vector register types (`RegTensor`, `MaskReg`) | [micro_api/overview.md](micro_api/overview.md) |
| How AscendC maps to PTO-ISA instructions | [micro_api/overview.md](micro_api/overview.md) + [../pto-isa/a5_intrinsic/INDEX.md](../pto-isa/a5_intrinsic/INDEX.md) |
| High-level operator development (softmax, matmul) | adv_api/ *(TBD)* |
| Pipeline sync in CANN kernels | [../pto-isa/vpto/01-pipeline-sync.md](../pto-isa/vpto/01-pipeline-sync.md) |
| Writing and running AscendC testcases | [../workflows/author.md](../workflows/author.md) |

## Cross-References

- → [pto-isa/INDEX.md](../pto-isa/INDEX.md) — PTO assembly level
- → [pto-isa/a5_intrinsic/INDEX.md](../pto-isa/a5_intrinsic/INDEX.md) — A5 intrinsic IR (maps directly to AscendC micro_api)
- → [pto-isa/vpto/INDEX.md](../pto-isa/vpto/INDEX.md) — VPTO IR (compiler-internal representation)
