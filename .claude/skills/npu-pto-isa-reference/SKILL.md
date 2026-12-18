---
name: npu-pto-isa-reference
description: >
  PTO-ISA reference: documented instructions (TLOAD, TASSIGN, TFILLPAD, TQUANT, TPUSH/TPOP A3+A5 guides, ISA layout), memory model, NZ format and tile slicing, A5 intrinsic IR and the VPTO specs, ST testing guides (cpu-sim, npu-sim, ascendc-st), verification plans, and the ISA-assert analysis. Use when exact instruction semantics, encodings, or lowering behavior is the question. Not for TPUSH/TPOP dataflow design (npu-ptoas-tpush-tpop) or Python bindings (npu-torch-jit).
relations:
  composes_with: [npu-a5-architecture, npu-ptoas-tpush-tpop]
license: See references/LICENSE
category: npu-uarch
origin: library
owner: npu-skills
maturity: ready
metadata:
  source: npu-skills
  location: /home/ivanmang/npu_skills
  fingerprint: ea4e2691fc4ec841b57ad5a42e5f4671e9dae2494b8c2b5474b7e3c81f4eefe0
---

# npu-pto-isa-reference

## How to use

1. Check the boundary in the description below — if the task is out of scope, route to the skill named there.
2. Open the entry file named under "Start here" first; it anchors the topic.
3. Match the specific job against the Files table and open the reference it names.
4. Follow that reference; measured constants, tables, and scripts live alongside it in the same folder.

PTO-ISA reference: documented instructions (TLOAD, TASSIGN, TFILLPAD, TQUANT, TPUSH/TPOP A3+A5 guides, ISA layout), memory model, NZ format and tile slicing, A5 intrinsic IR and the VPTO specs, ST testing guides (cpu-sim, npu-sim, ascendc-st), verification plans, and the ISA-assert analysis. Use when exact instruction semantics, encodings, or lowering behavior is the question. Not for TPUSH/TPOP dataflow design (npu-ptoas-tpush-tpop) or Python bindings (npu-torch-jit).

Imported from `npu-skills` (`/home/ivanmang/npu_skills`) — reference snapshot. Run `./harness import npu-skills --sync` to refresh from source.

## Files

Match your job, then open the one file it names.

| File | Purpose |
|---|---|
| `references/pto-isa/INDEX.md` | PTO-ISA Knowledge Base |
| `references/pto-isa/instructions/INDEX.md` | PTO-ISA Instructions Index |
| `references/pto-isa/instructions/pto_isa_layout.md` | 1. Tile Types |
| `references/pto-isa/instructions/tassign.md` | TASSIGN Instruction |
| `references/pto-isa/instructions/tfillpad.md` | TFILLPAD Instruction |
| `references/pto-isa/instructions/tload.md` | TLOAD Instruction |
| `references/pto-isa/instructions/tpush_tpop_a3_guide.md` | A2A3 `TPipe` / `TPUSH` / `TPOP` User Guide |
| `references/pto-isa/instructions/tpush_tpop_a5_guide.md` | TPUSH / TPOP / TFREE Usage Guide (A5) |
| `references/pto-isa/instructions/tquant-mxfp8-dn.md` | TQUANT MXFP8 DN — Axis-0 Grouped Quantization and DN→ZZ Transformation |
| `references/pto-isa/instructions/tquant-mxfp8.md` | TQUANT MXFP8 — FP32 to Microscaling FP8 Quantization |
| `references/pto-isa/architecture/INDEX.md` | Architecture Index |
| `references/pto-isa/architecture/a2a3.md` | A2A3 Architecture (Ascend910B / Ascend910C) |
| `references/pto-isa/architecture/a5-vector-throughput.md` | A5 Vector Throughput Summary |
| `references/pto-isa/architecture/a5.md` | A5 Architecture (Ascend950) |
| `references/pto-isa/architecture/a5_vld_latency_report.md` | A5 VLD/VST Mode Latency Report |
| `references/pto-isa/architecture/mdpt-predication.md` | Multi-Dimensional Predication Tensor (MDPT) Design |
| `references/pto-isa/architecture/memory-model.md` | NPU Memory Model |
| `references/pto-isa/architecture/nz-format-and-tile-slicing.md` | NZ Format in L1 and Sub-Tile Slicing via TEXTRACT / TASSIGN |
| `references/pto-isa/architecture/pto-ir-mdpt-lowering.md` | PTO-IR to MDPT Lowering Analysis |
| `references/pto-isa/architecture/vst-out-of-order-behavior.md` | VST Out-of-Order Behavior |
| `references/pto-isa/a5_intrinsic/INDEX.md` | A5 Vector Intrinsic IR |
| `references/pto-isa/a5_intrinsic/a5_intrinsic_ir.md` | A5 Vector Intrinsics IR Reference |
| `references/pto-isa/a5_intrinsic/a5_test_coverage.md` | A5 ISA Verification Test Coverage |
| `references/pto-isa/a5_intrinsic/vpto-spec-changelog.md` | VPTO Spec — Changelog & Open Discussion |
| `references/pto-isa/a5_intrinsic/vpto-spec-draft-withusecase.md` | VPTO Spec |
| `references/pto-isa/a5_intrinsic/vpto-spec-draft.md` | VPTO Spec |
| `references/pto-isa/a5_intrinsic/vpto-use-case-plan.md` | VPTO Instruction Use Case Plan — Per-ISA Coverage & Gap Analysis |
| `references/pto-isa/a5_intrinsic/vpto-use-cases-draft.md` | VPTO Use Cases — Draft for Review |
| `references/pto-isa/a5_intrinsic/vpto-use-cases.md` | VPTO Instruction Use Cases — Tile Op ISA Decomposition Patterns |
| `references/pto-isa/a5_intrinsic/vpto_intrinsic_mapping.md` | VPTO IR ↔ A5 Intrinsic ISA Mapping |
| `references/pto-isa/vpto/01-pipeline-sync.md` | 1. Pipeline Synchronization |
| `references/pto-isa/vpto/02-dma-copy.md` | 2. DMA Copy Programming |
| `references/pto-isa/vpto/INDEX.md` | VPTO (Vector PTO) Index |
| `references/pto-isa/vpto/vpto-spec-merged-draft.md` | VPTO Spec — Merged Draft (A5) |
| `references/pto-isa/vpto/vpto_a5_merge_analysis.md` | VPTO-Spec ↔ A5 Intrinsic IR Merge Analysis |
| `references/pto-isa/testing/INDEX.md` | Testing Index |
| `references/pto-isa/testing/ascendc-st-guide.md` | AscendC ST Testing on PTO-ISA |
| `references/pto-isa/testing/cpu-sim.md` | CPU Simulator Testing |
| `references/pto-isa/testing/npu-sim.md` | NPU Simulator Testing |
| `references/pto-isa/testing/skill.md` | PTO-ISA Testing Skill |
| `references/pto-isa/testing/tadd-tutorial.md` | Tutorial: Implementing a TADD ST from Scratch |
| `references/pto-isa/testing/vpto-ca-sim-guide.md` | VPTO CA Model Simulation Guide |
| `references/pto-isa/verification/a5_verification_plan.md` | A5 ISA Verification Plan |
| `references/pto-isa/verification/camodel_isa_verification_skill.md` | CA Model ISA Verification Skill |
| `references/pto-isa/verification/load_store_verification_plan.md` | A5 VLD/VST Dist Mode Verification Plan (Updated) |
| `references/pto-isa/verification/pto-isa-throughput-st-measurement-SKILL.md` | pto-isa: throughput measurement (ST design + sim verification) |
| `references/pto-isa/verification/reports/a5_full_test_results.md` | A5 Full ISA Verification Results |
| `references/pto-isa/verification/reports/a5_isa_verification_progress.md` | A5 ISA Verification Progress |
| `references/pto-isa/verification/reports/load_store_verification_report.md` | A5 Load/Store ISA Verification Report |
| `references/pto-isa/verification/reports/vpto_isa_verification_report.md` | VPTO ISA Verification Report |
| `references/pto-isa/verification/run_all_a5_tests.sh` | — |
| `references/pto-isa/verification/static-and-runtime-checks-report.md` | Static and Runtime Checks Report — PyPTO + PTO-ISA |
| `references/isa_assert_analysis/README.md` | PTO-ISA Assert & Safety Check Analysis |

## Start here

Open `references/pto-isa/INDEX.md` first.

## Gotchas

- The reference files are snapshots; the source library is the single source of truth. Refresh with `./harness import <source> --sync`.
- Open one file per job (the library's `job → one open` rule).
