# How to run

All scripts are stdlib Python 3. Run them from this directory (or with the path to `scripts/`).
`NPU_SYNTH` below is JieonYoon's synthesiser directory, e.g.
`/home/omarzohir/huawei/JieonYoon/pto-isa/npu_synth` — it is imported in place, never modified.

## 1. Tests — the ranker reproduces what was measured

```bash
python3 -m pytest tests -q
```
Pins: the A6 and A5 per-bin shortlists of the merge grid, the pruning edges, the cliff policy, the
DP's 4/5 and where it fails, the MSD four-candidate shortlist, the broadcast winners, the schema.

## 2. Rank one decision

```bash
# convert+pack: A6 at workload density 2, with the kernel's present choice for the expected gain
python3 scripts/lowering_rank.py --family convert_pack --arch a6 --w 2 --current s2,1 --json pred.json

# A5 at W=6; with baseline register pressure; with a latency-aware fill profile; off-grid W
python3 scripts/lowering_rank.py --family convert_pack --arch a5 --w 6
python3 scripts/lowering_rank.py --family convert_pack --arch a6 --w 4 --p0 20
python3 scripts/lowering_rank.py --family convert_pack --arch a6 --w 4 --profile VMUL,VMUL,VADD_f32,VABS_FP,VADD_f32
python3 scripts/lowering_rank.py --family convert_pack --arch a6 --w 3

# a fixed pick's expected regression under the workload-bin mix; all bins at once
python3 scripts/lowering_rank.py --family convert_pack --arch a6 --pick s3,2
python3 scripts/update_weights.py bins --arch a6

# measured families: list contexts first, then rank inside one
python3 scripts/lowering_rank.py --family broadcast --arch a6
python3 scripts/lowering_rank.py --family broadcast --arch a6 --context B16_real_256x256
python3 scripts/lowering_rank.py --family layout_residual --arch a5 --context 256x256 --metric vf_real
python3 scripts/lowering_rank.py --family layout_convert --arch a5 --context roundtrip_fp4 --metric simd
python3 scripts/lowering_rank.py --family layout_work --arch a6 --enumerate quant_narrow         # working layouts to build (in_ / out_ / mid_)
python3 scripts/lowering_rank.py --family layout_work --arch a5                            # measured problems
python3 scripts/lowering_rank.py --family layout_work --arch a5                               # list problems + the measured tally
python3 scripts/lowering_rank.py --family layout_work --arch a5 --context bf16_to_fp8_128x128   # rank one; prints SEARCH INCOMPLETE if only one end was moved

# per-architecture paths (arch-paths.md)
python3 scripts/lowering_rank.py --family layout_work --arch a6 --enumerate dequant_widen   # legal on A6 + op mix + issue bound per arch
python3 scripts/lowering_rank.py --family layout_model --arch a6 --context dequant_widen_per_256   # the A6 proposal, ranked (provenance=model)
python3 scripts/lowering_rank.py --family layout_work --arch a5 --model-check                # bound vs the measured A5 cells
python3 scripts/lowering_rank.py --family layout_work --arch a6 --dump-model-rows /tmp/model_rows.csv   # regenerate the model rows

# after a run: is the number vector work, and is the output right?
python3 scripts/measure_variants.py --mix <kernel>/build91                     # cycles per issued vector instruction per VF block (exit 2 if not vector work)
python3 scripts/audit_output.py cce/a5/DequantMXFp8Kernel/build91 DequantMXFp8Test.case0_fp8_fp32_128x128 e8m0_f32 16384
```

`*` = shortlisted. Tags: `measured` / `interp` / `model` / `-`. `[excluded: …]` = policy.

## 3. Features from a DAG

```bash
python3 scripts/dag_features.py ops.json                       # your own op sequence
python3 scripts/dag_features.py --npu-synth-path "$NPU_SYNTH" --n-q-reg 1,2 --companions --top 6 --json routes.json
```

## 4. The loop on real kernels (A5 simulator)

1. Write each shortlisted candidate as a variant of the kernel (own gtest case per variant), same golden.
2. Plan file (`plan.csv`): `kernel,case,strategy,U,family,context,W,elements,note` — one line per variant.
3. Predict + measure + score + append:

```bash
python3 scripts/lowering_rank.py --family convert_pack --arch a5 --w 2 --json pred.json
python3 scripts/measure_variants.py --plan plan.csv --dry-run
python3 scripts/measure_variants.py --plan plan.csv --out rows.csv \
    --cann /path/to/cann-9.1.0-beta.3 --build-dir build91
python3 scripts/update_weights.py residuals --predictions pred.json --measured rows.csv --elements 16384
python3 scripts/update_weights.py append --rows rows.csv            # dry run
python3 scripts/update_weights.py append --rows rows.csv --write
python3 -m pytest tests -q
```

`measure_variants.py` drives `cce/run_st.py` (sources the CANN env, builds once per kernel, then
`-w`), so the standing rules for running cases apply: A5 fast model = the simulator `lib` folder,
`CAMODEL_LOG_PATH` absolute, golden PASS before any timing is read.

### Measured rows by hand

```csv
arch,stack,family,kernel,case_id,context,W,strategy,U,metric,value,source,measured_on,date
a5,A5-sim,convert_pack,QuantBf16toMXFp4Kernel,QuantBf16toMXFp4Kernel.var_s2u1.128x128.s2u1,128x128,2,s2,1,vf_real,649,measure_variants.py,Ascend950PR_9599 lib CANN 9.1.0-beta.3,2026-11-24
```
`case_id` must be unique; `append` refuses a duplicate `case_id+metric+strategy+U` unless `--replace`.

### A whole kernel set

```bash
python3 scripts/kernel_decisions.py --decisions decisions_pto_vmi_quant.csv [--arch a5] [--kernel <dir>] [--json out.json]
```
One row per (kernel, decision): what the kernel does today, its workload density, the family. Prints
every decision with its shortlist and the expected gain of the shortlist's best over today's choice,
best gain first. `LS_BOX=published` ranks against the transcribed table instead of this box's cells.

## 5. A6

Rank and build, but do not expect to measure outside a box that has the `dav_9201` CA model:
→ [reports/README_A6_handoff.md](reports/README_A6_handoff.md).

## Reading the residual report

```
predicted best s0u4 / measured best s3u2: top-1 MISS, shortlist hit, regret of the predicted best +1.56%, ...
verdict: accurate within tol (tol 33%)
```
`top-1` = did the predicted best win; `shortlist` = is the measured winner inside the predicted band;
`regret` = what picking the predicted best would have cost. A `MODEL MISS` (winner outside the band,
or regret above tol) must be written up before any coefficient is changed.
