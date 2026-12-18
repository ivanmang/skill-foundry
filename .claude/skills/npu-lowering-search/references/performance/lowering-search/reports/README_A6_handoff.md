# A6 handoff — running the A6 shortlists where the `dav_9201` CA model exists

Every A6 number in this skill comes from the `dav_9201` CA model on the box where the merge-mode,
broadcast and A6-vector studies were run. **On the box this skill was written on the A6 simulator
cannot run** (the model initialises but needs `./etc/davidV121_cloud_config.toml`, which is not
installed) — so A6 candidates are ranked, implemented and compile-checked there, and nothing more.
This page is what to do on a box that has the model.

## What is unverified on A6

| family | candidates | where the code is |
|---|---|---|
| `layout_residual` (MSD) | intermediate, opt, intermediate_selr, route2 | `JieonYoon/pto-isa` `tests/npu/a5/src/st/testcase/msd_p1e_pass2_vf` (A5 source; needs an `a6` ST) |
| `convert_pack` on real quant kernels | the per-bin shortlists in [../candidates.md](../candidates.md) §1 | `csjlchen/pto-vmi` `cce/a6/Quant*Kernel` (variants added by the search pass) |
| `broadcast` on real quant kernels | E2B vs vselrv2 vs vselr per stage-2 site | same |
| `reduce_split`: deferred pack | `vcgmaxv2` in-loop + one `vpackv2` after | `cce/a6/AbsReduceMaxKernel`, `ReductionShapeKernel` case16/17 |

## How to run (from the A6 vector study's own recipe, `A6_vector_changes_v2.md` "How these numbers were produced")

```
cd pto-vmi/cce/a6/<KernelDir> && bash run.sh -r sim -v dav_9201 -c <case>
```
- One camodel run per case (~90 s); ticks from `0.core0.veccore0.perf_pmu_per_vf.log: kernel total ticks`.
- Keep the full dump archive per case (EXU / STALL / PMU / UB) — every table in the source decks is
  reproducible from it: `rvec.EXU.dump` for routing, `isu.STALL.dump` for stall reasons,
  `perf_pmu_per_vf.log` for busy/IPC.
- Verify routing from the dumps, not from the source: the OOO engine and the header wrappers both
  decide things the CCE text does not show.
- Re-baseline: rerun the A5 twin on the same box before quoting any A5→A6 delta (646 vs 1025 cycles
  for the same BF16→MXFP4 kernel came from two harnesses).

## What to record

For each variant, one row in [../weights.csv](../weights.csv) with `arch=a6`, `stack=A6-sim`,
`measured_on=dav_9201 CA model (<box>)`, `metric=vf_real` (or `simd_cycles`), plus `instrs`, `ipc`
and `stall_top`. Then:

```
python3 scripts/lowering_rank.py --family layout_residual --arch a6 --context 256x256 --metric vf_real --json pred.json
python3 scripts/update_weights.py residuals --predictions pred.json --measured rows.csv --elements 65536
python3 scripts/update_weights.py append --rows rows.csv --write
```

## Predictions to test (all `predicted (cost model)`, none measured)

1. MSD residual layout on A6: `opt` ≈ `intermediate` (issue lower bound 14 vs 14 per 512 elements),
   both ahead of `baseline_fused`. On A5 the gap is 16 % in favour of `intermediate`.
2. Convert+pack on the real quant kernels follows the synthetic per-bin shortlists
   ([../candidates.md](../candidates.md) §1) — in particular that `s3`/`s0` spellings win once the
   kernel has fill work (W ≥ 2), and that nothing at U=8 is worth building.
3. Every A6 broadcast site that PTOAS lowers to `vselr` should move to `vselrv2` / `E2B` / `BRC`
   by legality (2.1–3.9× per site) — but the quant kernels' scale broadcasts already use `E2B`.
