# Shape-Sweep Harness for VMI/VF Baseline

Baseline-with-shape-variation harness for the DV121 PTO-ISA schedule-exploration
work. Pairs measured A5-sim data with the analytical theory model
([`theory_predict.py`](theory_predict.py)) so next week's schedule search can
compare a candidate schedule against the default VMI lowering across shapes.

Theory source: Omar's `pto-vmi/docs/vf_perf_estimation.md`

## Files

| File | Purpose |
|---|---|
| `theory_predict.py` | Omar's analytical VF cycle model. `--json` validates against real A5-sim CCE data; `--mix VLD:1,...` estimates one shape. |
| `gen_cases.py` | Templated DSL case generator: emits one `.py` per (rows, cols, dtype) cell by substituting shape constants + the jit function name into an existing case file. |
| `run_sweep_b10.sh` | Run a list of cases on b10 and aggregate status / total_tick / dump_size / vf_ticks into `results/<ts>.json`. Flags truncated (4096 B) runs. |

## Kernel scope (this week)

| Kernel | Op | Role |
|---|---|---|
| `BlkScaleMulKernel` | f16 element-wise mul | control (theory matches exact) |
| `B4ToB2CastKernel` | f32→f16 / f32→bf16 cast | calibration target (f16 anomaly) |
| `Fa2VsstbNzStoreKernel` | deintlv nz-store | schedule-search target (next week) |

Shape grid: `Rows ∈ {1,2,4,8}`, `Cols ∈ {32,48,64,96,128,256,512,1024}`, dtypes `{f32→f16, f32→bf16}`.

## How to run

```bash
# 1. Generate Cols-sweep cases at Rows=1 (works now; see report §7.2 Finding 3 for Rows)
python3 gen_cases.py --kernel B4ToB2CastKernel \
  --template B4ToB2CastKernel_case1_float_half_Rows_1_Cols_64.py \
  --rows 1 --cols 32,48,64,96,128 --dtype-tag float_half \
  --out-dir $HOME/pto-vmi/dsl/B4ToB2CastKernel

# 2. Sync to b10 + apply the ptodsl compat fix (report §7.1) + run
rsync -az $HOME/pto-vmi/dsl/B4ToB2CastKernel/B4ToB2CastKernel_sweep_*.py b10:$HOME/pto-vmi/dsl/B4ToB2CastKernel/
ssh b10 'cd $HOME/pto-vmi/dsl && for f in B4ToB2CastKernel/B4ToB2CastKernel_sweep_*.py; do sed -i "/\"pto_level\": \"level3\",/d" "$f"; done'
./run_sweep_b10.sh B4ToB2CastKernel B4ToB2CastKernel.sweep_R1_C32_float_half B4ToB2CastKernel.sweep_R1_C48_float_half

# 3. Theory for the same shapes
python3 theory_predict.py --mix VLDI:1,VCVT_F2F:1,VSTI:1 --dtype fp32 --rows 1 --cols 32
```

## Constraints (see report §7)

- **b10 is aarch64** → DSL `instr_log.dump` truncates at 4096 B for *some* shapes (page-alignment bug), losing `vf_ticks`/RVEC. Smaller scalar-setup shapes (C32, C48) give full logs; full-vector (C64) often truncates. Clean `vf_ticks` across the full grid needs an **x86_64 sim host** (machine 144 — not currently reachable).
- **Rows sweep needs a row-looping kernel template** — the checked-in case files are hand-unrolled per row count; `gen_cases.py` on a `Rows=1` template only sweeps `Cols` correctly.
- **Cost-model proxy without sim:** `--emit-mlir` (compile-only) gives MI-IR instruction counts per shape → feeds `theory_predict.py` with no simulator dependency.

## Validated results (2026-07-29, b10)

B4ToB2Cast f32→f16, Rows=1, DSL/VMI on A5 sim: C32 vf_ticks=80, C48 vf_ticks=53
(full dumps); C64 truncated. Non-monotonic (C32>C48) reproduces the f16 cast
anomaly — confirming the sweep exposes the data-dependent noise the single-point
baseline hid. Full table + analysis in the report §7.2.
