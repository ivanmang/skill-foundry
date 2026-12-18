# Lowering search — measured weights, candidate shortlists, measure-and-update

A **lowering decision** is a kernel stage with several legal spellings that compute the same result:
how a narrow convert re-packs (MERGING / ZEROING / PK2), how a scale reaches every lane
(`vselr` / `vselrv2` / `E2B` / `BRC`), how a reduce is spelled, where a residual lives in registers,
how far to unroll. This skill does not guess the winner. It

1. frames the decision and lists every legal spelling for the target architecture,
2. pulls the **measured** cost of each candidate for that architecture and workload bin,
3. returns **the best few to build** — every candidate expected within 33 % of the best, at most four,
4. scores what you measure against what was expected, and appends the measurement to the weights.

The reference exploration is the VCVT merge-mode study (4 spellings × 5 workload densities × 4
unrolls, 80 A6 + 40 A5 cycle-accurate cells) and its DP cost model; the same process covers group
broadcast, the A6 reduce split, fp4/fp8 layout round trips, the MSD residual-layout routes
(JieonYoon's `npu_synth` register-layout DAG search) and the working-layout family (`layout_work`:
input-side, output-side and **intermediate** layouts — `case-writing/intermediate-layouts.md`), and the
per-architecture paths (`arch-paths.md`: A5 / A6 / next profile, the fused multiply-add sign table, the A6
weights proposal as `layout_model` rows).

| file | what |
|---|---|
| [SKILL.md](SKILL.md) | entry point: when to apply, workflow, report template, hazards |
| [search-method.md](search-method.md) | the formal process in 8 steps, worked examples, hazards |
| [weights.md](weights.md) · [weights.csv](weights.csv) | measured cells (266 rows), architecture parameters, DP calibration, per-bin picks |
| [candidates.md](candidates.md) | shortlists per family × architecture × workload bin |
| [HOW_TO_RUN.md](HOW_TO_RUN.md) | commands end to end |
| `scripts/lowering_rank.py` | rank + shortlist + JSON prediction for one decision |
| `scripts/update_weights.py` | append rows · score a prediction against measurements · per-bin summary |
| `scripts/dag_features.py` | chain depth and per-queue counts of a candidate; `npu_synth` route adapter |
| `scripts/measure_variants.py` | run a plan of variants on the A5 simulator, emit rows |
| `tests/` | the ranker must reproduce every measured shortlist (`python3 -m pytest tests -q`) |
| [reports/](reports/) | merge-mode grids · MSD layouts (A5) · A6 handoff |

Start with [SKILL.md](SKILL.md).
