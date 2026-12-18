---
name: lowering-search
description: >-
  Candidate search for vector-kernel lowering and register-layout decisions on Ascend A5 / A6,
  driven by MEASURED weights per architecture and per workload bin. Use when a kernel stage has
  several legal spellings (vcvt convert+pack s0/s1/s2/s3 and unroll, group scale broadcast
  vselr/vselrv2/E2B/BRC, reduce split vcgmax vs vcgmaxv2+vpackv2, residual layout routes,
  fp4/fp8 round-trip layouts, split vs fused scale) and the question is which ones to implement.
  Gives a ranked shortlist (every candidate expected within 33% of the best, at most four), the
  expected cost and confidence of each, the predicted-vs-measured scoring of a run, and appends new
  measurements back into the weight table. Trigger keywords: merge mode, MODE_MERGING, ZEROING,
  PK_B32, unroll U, workload density W, workload bin, merge cliff, arch VREG spill, register
  layout, DAG route, candidate shortlist, expected regression, lowering decision.
---

# Lowering search

A lowering decision is a stage with several legal spellings that compute the same result. This skill
does not pick the winner on paper — instruction counting cannot rank these candidates — it returns
**the best few to build**, then scores what you measure against what was expected.

## When to apply

- A convert, pack, broadcast, reduce, layout or fusion step has more than one legal spelling on the
  target architecture.
- You are about to choose an unroll factor, a store dist mode, a scale-broadcast mechanism, or where
  a residual lives in registers.
- You have measured variants and want to know whether the model predicted them, and to keep the numbers.
- You need "which candidates should perform best for this architecture and this workload" — per bin.

Do **not** use it to compare raw ticks across architectures or simulator generations, and do not use
its DP to choose candidates (see Hazards).

## What this skill produces

| artefact | where |
|---|---|
| the formal search process (8 steps) and its hazards | [search-method.md](search-method.md) |
| measured cells, architecture parameters, DP calibration | [weights.md](weights.md), [weights.csv](weights.csv) |
| shortlists per family × architecture × workload bin | [candidates.md](candidates.md) |
| per-decision ranking and JSON prediction | `scripts/lowering_rank.py` |
| append / score / per-bin summary | `scripts/update_weights.py` |
| DAG features of a candidate or of `npu_synth` routes | `scripts/dag_features.py` |
| measured reports | [reports/](reports/) |

## Workflow

1. **Frame** the decision; list every legal spelling for the target arch (read the arch's
   `__clang_cce_vector_intrinsics.h` guards and the case-writing skills first).
   For a layout decision the spellings are **working layouts**: cost the input-side ones (`in_*`), the
   output-side ones (`out_*`) **and the intermediate ones that move both ends (`mid_*`)** —
   `lowering_rank.py --family layout_work --enumerate <archetype>`; lane algebra and derivations in
   `case-writing/intermediate-layouts.md`. Which one wins is per workload and per architecture.
   **Per architecture:** the same layout is costed with that arch's profile — legal spellings, where
   SLIDE runs, merging convert, fused multiply-add, store costs — `ARCH_PROFILES` + `LAYOUT_OPMIX` →
   `issue_bound()`; the A5 column is checked against measured cells, the A6 column is a proposal:
   [arch-paths.md](arch-paths.md). Never cost an A6 kernel with A5 weights.
2. **Features**: chain depth D, instrs per queue, destinations and whether they accumulate, stores,
   loads — from the code or from `dag_features.py`.
3. **Workload**: count W (independent EXU fill ops between producer and consumer, per window) → bin.
4. **Estimate**:
   `python3 scripts/lowering_rank.py --family convert_pack --arch a6 --w 2 --current s2,1 --json pred.json`
5. **Shortlist** = the printed `*` rows. Build all of them as variants of one kernel, same golden.
6. **Verify** on one toolchain and one box with the repo runner; golden PASS before timing; one VF per
   stage where possible; read `vf_real_execute_time`, stall taxonomy, EXQ/LNQ split, arch VREGs.
   The number must be explained by its instruction stream (`measure_variants.py` fills `instrs` / `ipc`
   and refuses a block that is not vector work); audit the output against a numpy reference, not only
   the case golden (`audit_output.py`).
7. **Document**: copy the template below into `reports/<family>__<kernel>__<arch>.md`.
8. **Update the weights**:
   `update_weights.py residuals --predictions pred.json --measured rows.csv --elements <N>`
   then `update_weights.py append --rows rows.csv --write`. A `MODEL MISS` is a result: record what
   the model lacked before touching a coefficient, and re-run `python3 -m pytest tests -q`.

## Output template

```markdown
## <family> — <kernel>, <arch>, <shape>
**Winner:** <strategy U> — <measured> (<metric>, <simulator>, <date>)   **Predicted best:** <strategy U> — <verdict>

| candidate | predicted | measured | Δ predicted | Δ measured | residual | in shortlist |
|---|---:|---:|---:|---:|---:|---|
| <s,u> | <n> | <n> | <n> | <n> | <±%> | yes/no |

- **Workload:** W = <n> (bin <b>: <what lives there>); context: <fill FU, P0, LSU pressure>
- **Why the winner wins:** <stall taxonomy / issue split / instruction count — from the dumps>
- **Model score:** top-1 <hit/MISS>, shortlist <hit/MISS>, regret <±%>, order inversions <n>/<pairs>
- **What the model missed:** <or "nothing inside the band">
- **Weights updated:** <rows appended, cells added>
```

## Automation

```
python3 scripts/lowering_rank.py --family convert_pack --arch a6 --w 2 [--current s2,1] [--p0 20] [--u-max 4] [--json p.json]
python3 scripts/lowering_rank.py --family convert_pack --arch a5 --pick s2,1          # expected regression under the bin mix
python3 scripts/lowering_rank.py --family broadcast  --arch a6                        # lists contexts
python3 scripts/lowering_rank.py --family layout_residual --arch a5 --context 256x256 --metric vf_real
python3 scripts/lowering_rank.py --family layout_work --arch a5 --enumerate roundtrip_residual    # working layouts to build
python3 scripts/lowering_rank.py --family layout_work --arch a5 --context msd_panel_256x256_total    # rank measured ones
python3 scripts/lowering_rank.py --family layout_work --arch a6 --enumerate dequant_widen --model     # A6 path: legal layouts, op mix, bounds
python3 scripts/lowering_rank.py --family layout_model --arch a6 --context quant_narrow_per_256     # the A6 proposal, ranked (model rows)
python3 scripts/lowering_rank.py --family layout_work --arch a5 --model-check                       # issue bound vs the measured A5 cells
python3 scripts/audit_output.py <build dir> <case dir> e8m0_f32 16384                                # numpy reference audit of a run
python3 scripts/update_weights.py bins --arch a6                                      # per-bin best + every fixed pick
python3 scripts/update_weights.py residuals --predictions p.json --measured rows.csv --elements 16384
python3 scripts/update_weights.py append --rows rows.csv [--write]
python3 scripts/dag_features.py ops.json
python3 scripts/kernel_decisions.py --decisions decisions_pto_vmi_quant.csv      # a whole kernel set, ranked
python3 -m pytest tests -q
```
→ [HOW_TO_RUN.md](HOW_TO_RUN.md) for end-to-end commands and the measured-row format.

## Reading the output

` * ` marks a shortlisted candidate. Tags: `measured` (a cell exists), `interp` (between grid
points), `model` (cell × DP ratio — ordering only), `-` (nothing to anchor on). Rows in `[...]` are
excluded by policy (the merge-at-U=8 cliff). The reference baseline is listed, never shortlisted.

## Hazards (short list — the full set is search-method.md §10)

- The measured grid picks; the DP only anchors off-grid cases (4/5 top-1, but it ranks the W=4
  optimum 13th of 16).
- A5: s2·U1 at every W — not "U=4" as `merge_mode_timeline.md` says.
- No EXQ:LNQ ratio target; an idle LNQ is frequently optimal.
- The cliff is live-range overlap over 32 *architectural* VREGs, not the 68 physical ones.
- Store dist modes are LSU, not EXU. Never average a strategy across scenarios.
- Every number carries its stack and box; a box without the `dav_9201` model cannot verify A6 cells.
- Numbers do not transfer between boxes: the ranker uses this box's cells when it has them.
- A variant that runs and prints a number can still be the wrong kernel — run the control first.
- Report SIMD cycles, never total ticks.

## Further reading

- [search-method.md](search-method.md) · [weights.md](weights.md) · [candidates.md](candidates.md)
- [arch-paths.md](arch-paths.md) — per-architecture paths (A5 / A6 / next), the issue-bound model, the fused
  multiply-add sign table, the A6 weights proposal and what to measure on an A6 box
- [reports/convert_pack_merge_mode.md](reports/convert_pack_merge_mode.md) · [reports/msd_p1e_pass2_a5.md](reports/msd_p1e_pass2_a5.md)
- [reports/pto-vmi_quant_dequant.md](reports/pto-vmi_quant_dequant.md) — the search run over pto-vmi's Quant kernels
- [../prediction.md](../prediction.md) · [../log-analysis.md](../log-analysis.md) · [../a6-analysis.md](../a6-analysis.md)
- [../../case-writing/convert-patterns.md](../../case-writing/convert-patterns.md) Part II · [../../case-writing/a6-case-writing-notes.md](../../case-writing/a6-case-writing-notes.md)
- [../../architecture/a6-vector-pipeline.md](../../architecture/a6-vector-pipeline.md) · [../../architecture/simt-perf-cases.md](../../architecture/simt-perf-cases.md)
- Source explorations: `csjlchen/pto-vmi/docs/merge_mode_*.md|txt|csv`, `A6_vector_changes_v2.md`,
  `vselr_broadcast_marp.md`, `vselrv2_vcgmaxv2_marp_v2.md`; `JieonYoon/pto-isa/npu_synth`.
