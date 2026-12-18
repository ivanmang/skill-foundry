---
name: npu-ca-instruction-breakdown
description: >
  CA instruction-level breakdown for CCE vs VMI: EX/SU/predicate subcategories, MTE2 wait, dual-issue, stalls, IPC — with the explorer, reports, and the ca_instr_analysis scripts. Use when explaining a DSL-vs-CCE performance gap at instruction level. Not for roofline-level budgeting (skill:npu-perf-method); the pto-vmi regression skill refreshes its CA metrics from this material.
relations:
  composes_with: [pto-vmi, npu-vmi-performance]
license: See references/LICENSE
category: npu-perf
origin: library
owner: npu-skills
maturity: ready
metadata:
  source: npu-skills
  location: /home/ivanmang/npu_skills
  fingerprint: 8a8dffbd083b1e57ba2172ff0b0e35bb73b2d961ae016053d988d3fc9b6f52c2
---

# npu-ca-instruction-breakdown

## How to use

1. Check the boundary in the description below — if the task is out of scope, route to the skill named there.
2. Open the entry file named under "Start here" first; it anchors the topic.
3. Match the specific job against the Files table and open the reference it names.
4. Follow that reference; measured constants, tables, and scripts live alongside it in the same folder.

CA instruction-level breakdown for CCE vs VMI: EX/SU/predicate subcategories, MTE2 wait, dual-issue, stalls, IPC — with the explorer, reports, and the ca_instr_analysis scripts. Use when explaining a DSL-vs-CCE performance gap at instruction level. Not for roofline-level budgeting (skill:npu-perf-method); the pto-vmi regression skill refreshes its CA metrics from this material.

Imported from `npu-skills` (`/home/ivanmang/npu_skills`) — reference snapshot. Run `./harness import npu-skills --sync` to refresh from source.

## Files

Match your job, then open the one file it names.

| File | Purpose |
|---|---|
| `references/pto-as/ca-instruction-breakdown/HOW_TO_RUN.md` | How to Run the 30-Kernel CA Instruction Report |
| `references/pto-as/ca-instruction-breakdown/README.md` | CA Instruction Breakdown — CCE vs VMI |
| `references/pto-as/ca-instruction-breakdown/SKILL.md` | CA-Model Instruction Breakdown: CCE vs VMI |
| `references/pto-as/ca-instruction-breakdown/explorer/bundles/AmaxPerBlockKernel.AmaxPerBlockKernel.case0_bf16_fp32_32_128.json` | — |
| `references/pto-as/ca-instruction-breakdown/explorer/bundles/AntiMxQuantDequantKernel.AntiMxQuantDequantKernel.case0_fp8_fp32_32_256.json` | — |
| `references/pto-as/ca-instruction-breakdown/explorer/bundles/AntiQuantComputeNKMxNz.AntiQuantComputeNKMxNz.case0_u8_u8_32_512.json` | — |
| `references/pto-as/ca-instruction-breakdown/explorer/bundles/AntiQuantPerChannelKernel.AntiQuantPerChannelKernel.case0_fp32_fp16_32_64.json` | — |
| `references/pto-as/ca-instruction-breakdown/explorer/bundles/AntiquantVFImplW8D64Kernel.AntiquantVFImplW8D64Kernel.case0_i8_bf16_64_256.json` | — |
| `references/pto-as/ca-instruction-breakdown/explorer/bundles/B2ToB1CastKernel.B2ToB1CastKernel.case0_fp16_i8_64_64.json` | — |
| `references/pto-as/ca-instruction-breakdown/explorer/bundles/B4ToB1CastKernel.B4ToB1CastKernel.case0_fp32_i8_32_64.json` | — |
| `references/pto-as/ca-instruction-breakdown/explorer/bundles/B4ToB2CastKernel.B4ToB2CastKernel.case0_fp32_fp16_32_128.json` | — |
| `references/pto-as/ca-instruction-breakdown/explorer/bundles/Bf16ToF32Cast128In.Bf16ToF32Cast128In.case0_bf16_fp32_64_128.json` | — |
| `references/pto-as/ca-instruction-breakdown/explorer/bundles/Bf16ToFp32Cast64In.Bf16ToFp32Cast64In.case0_bf16_fp32_64_64.json` | — |
| `references/pto-as/ca-instruction-breakdown/explorer/bundles/CastNd2nzKernel.CastNd2nzKernel.case0_fp32_fp16_64_128.json` | — |
| `references/pto-as/ca-instruction-breakdown/explorer/bundles/ComputeGeluTanhKernel.ComputeGeluTanhKernel.case0_fp16_fp32_32_128.json` | — |
| `references/pto-as/ca-instruction-breakdown/explorer/bundles/CrossEntropyLossFullLoadKernel.CrossEntropyLossFullLoadKernel.case0_fp32_fp32_32_64.json` | — |
| `references/pto-as/ca-instruction-breakdown/explorer/bundles/DintlvCmpHistVfKernel.DintlvCmpHistVfKernel.case0_u8_u16_256.json` | — |
| `references/pto-as/ca-instruction-breakdown/explorer/bundles/DynamicBlockMxQuantGatherVfKernel.DynamicBlockMxQuantGatherVfKernel.case0_fp16_u8_2.json` | — |
| `references/pto-as/ca-instruction-breakdown/explorer/bundles/ExpertTokenHistVfKernel.ExpertTokenHistVfKernel.case0_u8_u32_256.json` | — |
| `references/pto-as/ca-instruction-breakdown/explorer/bundles/Fa4VsstbNzStoreKernel.Fa4VsstbNzStoreKernel.case0_fp32_fp16_128_64.json` | — |
| `references/pto-as/ca-instruction-breakdown/explorer/bundles/FaNdSoftmaxNotInitKernel.FaNdSoftmaxNotInitKernel.case0_fp32_fp16_64_128.json` | — |
| `references/pto-as/ca-instruction-breakdown/explorer/bundles/FakeQuantMinMaxArgsKernel.FakeQuantMinMaxArgsKernel.case0_fp32_fp32_32_64.json` | — |
| `references/pto-as/ca-instruction-breakdown/explorer/bundles/Fp32ToFp16Cast128In.Fp32ToFp16Cast128In.case0_fp32_fp16_64_128.json` | — |
| `references/pto-as/ca-instruction-breakdown/explorer/bundles/Fp32ToFp8Cast256In.Fp32ToFp8Cast256In.case0_fp32_fp8_32_256.json` | — |
| `references/pto-as/ca-instruction-breakdown/explorer/bundles/GeluDynamicQuantWorkspaceKernel.GeluDynamicQuantWorkspaceKernel.case0_fp32_fp32_32_64.json` | — |
| `references/pto-as/ca-instruction-breakdown/explorer/bundles/GroupNormSwishGradUnalignVfKernel.GroupNormSwishGradUnalignVfKernel.case0_fp32_fp32_128.json` | — |
| `references/pto-as/ca-instruction-breakdown/explorer/bundles/KFanoutVaddKernel.KFanoutVaddKernel.case0_fp32_fp32_64_128.json` | — |
| `references/pto-as/ca-instruction-breakdown/explorer/bundles/MergeModeKernel.MergeModeKernel.case0_fp32_fp32_15_1020.json` | — |
| `references/pto-as/ca-instruction-breakdown/explorer/bundles/QuantBf16toMXFp4Kernel.QuantBf16toMXFp4Kernel.case0_bf16_fp4_128_128.json` | — |
| `references/pto-as/ca-instruction-breakdown/explorer/bundles/QuantFP32toMXFp4Kernel.QuantFP32toMXFp4Kernel.case0_fp32_fp4_128_128.json` | — |
| `references/pto-as/ca-instruction-breakdown/explorer/bundles/QuantMaxVfKernel.QuantMaxVfKernel.case0_fp32_fp8_2048.json` | — |
| `references/pto-as/ca-instruction-breakdown/explorer/bundles/RowExpandMulKernel.RowExpandMulKernel.case0_fp32_fp32_16_64.json` | — |
| `references/pto-as/ca-instruction-breakdown/explorer/bundles/RowExpandMulKernel.RowExpandMulKernel.case0_fp32_fp32_32_128.json` | — |
| `references/pto-as/ca-instruction-breakdown/explorer/bundles/RowMaxKernel.RowMaxKernel.case0_fp32_fp32_128_64.json` | — |
| `references/pto-as/ca-instruction-breakdown/explorer/bundles/S8ToS32Cast256In.S8ToS32Cast256In.case0_si8_si32_32_256.json` | — |
| `references/pto-as/ca-instruction-breakdown/explorer/bundles/S8ToS32Cast64In.S8ToS32Cast64In.case0_si8_si32_32_64.json` | — |
| `references/pto-as/ca-instruction-breakdown/explorer/bundles/SigmoidGradKernel.SigmoidGradKernel.case0_fp16_fp16_128_64.json` | — |
| `references/pto-as/ca-instruction-breakdown/explorer/bundles/SigmoidHalfKernel.SigmoidHalfKernel.case0_fp16_fp16_128_128.json` | — |
| `references/pto-as/ca-instruction-breakdown/explorer/bundles/SiluGradKernel.SiluGradKernel.case0_fp16_fp16_128_64.json` | — |
| `references/pto-as/ca-instruction-breakdown/explorer/bundles/SoftmaxGradKernel.SoftmaxGradKernel.case0_fp16_fp16_64_128.json` | — |
| `references/pto-as/ca-instruction-breakdown/explorer/bundles/SwishHalfKernel.SwishHalfKernel.case0_fp16_fp16_128_128.json` | — |
| `references/pto-as/ca-instruction-breakdown/explorer/bundles/VFProcessSwigluVfKernel.VFProcessSwigluVfKernel.case0_fp16_fp16_128_64.json` | — |
| `references/pto-as/ca-instruction-breakdown/explorer/bundles/VFSwiGluKernel.VFSwiGluKernel.case0_fp32_fp32_128_64.json` | — |
| `references/pto-as/ca-instruction-breakdown/explorer/bundles/clippedSwigluKernel.clippedSwigluKernel.case0_fp16_fp16_32_128.json` | — |
| `references/pto-as/ca-instruction-breakdown/explorer/bundles/confusionSoftmaxGradArKernel.confusionSoftmaxGradArKernel.case0_fp16_fp16_32_64.json` | — |
| `references/pto-as/ca-instruction-breakdown/explorer/bundles/manifest.json` | — |
| `references/pto-as/ca-instruction-breakdown/explorer/explorer_build.log` | — |
| `references/pto-as/ca-instruction-breakdown/explorer/scripts/build_bundle.py` | --------------------------------------------------------------------------- |
| `references/pto-as/ca-instruction-breakdown/explorer/scripts/compute_wipc.py` | Unit classification |
| `references/pto-as/ca-instruction-breakdown/explorer/scripts/corr_map.json` | — |
| `references/pto-as/ca-instruction-breakdown/explorer/scripts/instr_ipc.py` | The opcode is the last token of `dec`:  (ID: 123) OPCODE |
| `references/pto-as/ca-instruction-breakdown/explorer/scripts/opcode_info.json` | — |
| `references/pto-as/ca-instruction-breakdown/explorer/scripts/parse_features.py` | --------------------------------------------------------------------------- |
| `references/pto-as/ca-instruction-breakdown/explorer/scripts/run_explorer_build.sh` | run_explorer_build.sh — build CCE-VMI Explorer bundles for all matched pairs. |
| `references/pto-as/ca-instruction-breakdown/explorer/scripts/theory_estimator.py` | --- latency/throughput table from vf_perf_estimation.md §3.1 --- |
| `references/pto-as/ca-instruction-breakdown/explorer/skips.log` | — |
| `references/pto-as/ca-instruction-breakdown/reports/cce_ca_instr_analysis.json` | — |
| `references/pto-as/ca-instruction-breakdown/reports/cce_ca_instr_analysis.md` | CA Instruction Analysis (per-case raw) |
| `references/pto-as/ca-instruction-breakdown/reports/cce_ca_instr_analysis_real.json` | — |
| `references/pto-as/ca-instruction-breakdown/reports/cce_ca_instr_analysis_real.md` | CA Instruction Analysis (per-case raw) |
| `references/pto-as/ca-instruction-breakdown/reports/cce_vmi_ca_report.json` | — |
| `references/pto-as/ca-instruction-breakdown/reports/cce_vmi_ca_report.md` | CCE vs VMI — CA-Model Instruction & IPC Report |
| `references/pto-as/ca-instruction-breakdown/reports/cce_vmi_ca_report_real.json` | — |
| `references/pto-as/ca-instruction-breakdown/reports/cce_vmi_ca_report_real.md` | CCE vs VMI — CA-Model Instruction & IPC Report |
| `references/pto-as/ca-instruction-breakdown/reports/cce_vmi_instruction_breakdown.json` | — |
| `references/pto-as/ca-instruction-breakdown/reports/cce_vmi_instruction_breakdown.md` | CCE vs VMI Instruction Breakdown — Full Per-Kernel Comparison |
| `references/pto-as/ca-instruction-breakdown/reports/vmi_ca_instr_analysis.json` | — |
| `references/pto-as/ca-instruction-breakdown/reports/vmi_ca_instr_analysis.md` | CA Instruction Analysis (per-case raw) |
| `references/pto-as/ca-instruction-breakdown/reports/vmi_ca_instr_analysis_real.json` | — |
| `references/pto-as/ca-instruction-breakdown/reports/vmi_ca_instr_analysis_real.md` | CA Instruction Analysis (per-case raw) |
| `references/pto-as/ca-instruction-breakdown/scripts/adopt_baseline.sh` | adopt_baseline.sh --whl <file> — install a ptoas whl into the BASELINE venv |
| `references/pto-as/ca-instruction-breakdown/scripts/ca_instr_analysis.py` | line: [info] [tick] (PC: 0x...) UNIT: (Binary: 0x...) (ID: N) INSTR ... |
| `references/pto-as/ca-instruction-breakdown/scripts/cce_vmi_breakdown.py` | --------------------------------------------------------------------------- |
| `references/pto-as/ca-instruction-breakdown/scripts/cce_vmi_ca_report.py` | Public source browser for kernel dirs (cce/<Kernel>/, dsl/<Kernel>/). Used to make |
| `references/pto-as/ca-instruction-breakdown/scripts/daily_refresh.sh` | ============================================================================= |
| `references/pto-as/ca-instruction-breakdown/scripts/daily_status.sh` | daily_status.sh — emit a JSON status of the daily refresh for the dashboard. |
| `references/pto-as/ca-instruction-breakdown/scripts/gen_vmi_cases.py` | breakdown JSON may live in pto-vmi/docs/ (generated by run_ca.sh) or in the |
| `references/pto-as/ca-instruction-breakdown/scripts/gen_vmi_real_cases.py` | breakdown JSON may live in pto-vmi/docs/ (generated by run_ca.sh) or in the |
| `references/pto-as/ca-instruction-breakdown/scripts/ide_critical_path.sh` | ide_critical_path.sh <session> <kernel> <case_id> — compute the critical path |
| `references/pto-as/ca-instruction-breakdown/scripts/install_pto_vmi_patch.sh` | install_pto_vmi_patch.sh — install the VMI-namespace monkey-patch into a venv's |
| `references/pto-as/ca-instruction-breakdown/scripts/promote_version.sh` | promote_version.sh <tag> — make a snapshot the current daily baseline: |
| `references/pto-as/ca-instruction-breakdown/scripts/pto_version.sh` | pto_version.sh [venv] — emit a clean, single-source ptoas/ptodsl version + snapshot tag. |
| `references/pto-as/ca-instruction-breakdown/scripts/pto_vmi_patch.py` | This ptoas version's native vmi_vload/vmi_vstore lost |
| `references/pto-as/ca-instruction-breakdown/scripts/run_ca.sh` | ============================================================================= |
| `references/pto-as/ca-instruction-breakdown/scripts/run_cce_part1.sh` | Copyright (c) 2026 Huawei Technologies Co., Ltd. |
| `references/pto-as/ca-instruction-breakdown/scripts/run_cce_real.sh` | run_cce_real.sh — run every CCE real-shape case (case_real_*) on the CA sim. |
| `references/pto-as/ca-instruction-breakdown/scripts/run_state.py` | mirror run_dashboard_refresh.sh read_demo_kernels: only indented |
| `references/pto-as/ca-instruction-breakdown/scripts/run_status.sh` | run_status.sh — report whether a full-kernel run (daily refresh or snapshot) |
| `references/pto-as/ca-instruction-breakdown/scripts/stop_run.sh` | stop_run.sh — stop the currently running full run (daily refresh / snapshot) |
| `references/pto-as/ca-instruction-breakdown/scripts/trigger_run.sh` | trigger_run.sh — whl-upload → install → full-kernel sim → version snapshot. |
| `references/pto-as/ca-instruction-breakdown/scripts/version_delete_ecs.sh` | version_delete_ecs.sh <tag> — remove a version snapshot dir + versions.json |
| `references/pto-as/ca-instruction-breakdown/scripts/vmi_sim_env.sh` | Environment setup to run VMI/DSL kernels on the CANN CA simulator. |

## Start here

Open `references/pto-as/ca-instruction-breakdown/SKILL.md` first.

## Gotchas

- The reference files are snapshots; the source library is the single source of truth. Refresh with `./harness import <source> --sync`.
- Open one file per job (the library's `job → one open` rule).
