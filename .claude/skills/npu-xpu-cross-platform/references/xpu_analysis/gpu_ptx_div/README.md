# GPU PTX Division — fast reciprocal-multiply vs IEEE mode

Reproducible notes for checking how CUDA single-precision division lowers through PTX and SASS.

The specific fast path to look for is normally spelled **`MUFU.RCP`** in NVIDIA SASS. If you have notes saying `MUFU.REP`, that is likely referring to the same reciprocal special-function path: approximate reciprocal followed by multiply.

## What this project answers

| Source expression / flag | PTX shape to expect | SASS shape to inspect | Precision intent |
|--------------------------|---------------------|-----------------------|------------------|
| `a / b` with `--use_fast_math` | `div.approx.ftz.f32` or `rcp.approx.ftz.f32` + `mul` | `MUFU.RCP` + `FMUL` | fast approximate divide |
| `__fdividef(a, b)` | approximate divide path | `MUFU.RCP` + `FMUL` | fast approximate divide |
| inline `rcp.approx.ftz.f32` + multiply | explicit approximate reciprocal + multiply | `MUFU.RCP` + `FMUL` | controlled fast baseline |
| `a / b` without fast math, `-prec-div=true` | `div.rn.f32` | reciprocal seed plus refinement/correction, usually multiple `FFMA`/`FMUL` instructions and fixups | IEEE-compatible round-to-nearest divide |
| `__fdiv_rn(a, b)` | `div.rn.f32` | same precise path as above | explicit round-to-nearest divide |

Exact SASS sequences are architecture-dependent. The script records the generated PTX and SASS instead of hard-coding one sequence.

## Reproduce

```bash
cd ~/npu_skills
SKILL=xpu_analysis/gpu_ptx_div

python $SKILL/inspect_div.py --arch sm_90
python $SKILL/inspect_div.py --arch sm_90 --run-ulp
```

Use the architecture for the local GPU, for example `sm_80`, `sm_89`, `sm_90`, `sm_100`, or `sm_121`.

The script writes generated artifacts under `results/`:

- `div_fast_<arch>.ptx`
- `div_fast_<arch>.sass`
- `div_ieee_<arch>.ptx`
- `div_ieee_<arch>.sass`
- `summary_<arch>.txt`
- optional `ulp_<arch>.txt`

## Captured result: NVIDIA GB10, `sm_121`

Generated locally with CUDA `nvcc`, `nvdisasm`, and `--arch sm_121`. Full output is in `results/summary_sm_121.txt` and `results/ulp_sm_121.txt`; a human-readable switch-to-SASS report is in `results/disasm_report_sm_121.md`.

| Kernel / build mode | PTX | Key SASS lines | Observed ULP sample |
|---------------------|-----|----------------|---------------------|
| `operator_div_kernel`, `--use_fast_math` | `div.approx.ftz.f32` | `MUFU.RCP` + `FMUL.FTZ` | max 2, mean 0.297831 |
| `__fdividef`, `--use_fast_math` | `div.approx.ftz.f32` | `MUFU.RCP` + `FMUL.FTZ` | max 2, mean 0.297831 |
| explicit `rcp.approx.ftz.f32` + multiply | `rcp.approx.ftz.f32` | `MUFU.RCP` + `FMUL`/`FMUL.FTZ` | max 2, mean 0.297831 |
| `operator_div_kernel`, IEEE flags | `div.rn.f32` | `MUFU.RCP` seed, then many `FFMA` correction steps and predicates | max 0, mean 0.000000 |
| `__fdiv_rn`, IEEE flags | `div.rn.f32` | same precise divide family as operator division | max 0, mean 0.000000 |
| `refined_rcp_kernel` sketch | explicit reciprocal + `fma.rn` | `MUFU.RCP`, `FFMA`, `FMUL`, residual correction | max 0, mean 0.000000 |

Representative fast SASS:

```text
MUFU.RCP R11, R4 ;
FMUL.FTZ R9, R2, R11 ;
```

Representative IEEE SASS excerpt:

```text
MUFU.RCP R8, R3 ;
FFMA R9, -R3, R8, 1 ;
FFMA R9, R8, R9, R8 ;
FFMA R8, R0, R9, RZ ;
FFMA R10, -R3, R8, R0 ;
FFMA R9, R9, R10, R8 ;
...
FFMA.RZ R0, R10.reuse, R8.reuse, R13.reuse ;
FFMA.RM R3, R10, R8, R13 ;
FFMA.RP R0, R10, R8, R13 ;
```

The ULP sample uses 1,048,576 finite normalized-ish values with `a in [-2, 2]` and `b in [0.5, 2]`; it is a sanity check, not a formal proof over all FP32 inputs.

## Directory layout

```text
xpu_analysis/gpu_ptx_div/
├── README.md
├── SKILL.md
├── div_modes.cu
├── inspect_div.py
└── results/
    └── README.md
```

## Precision model

### Fast approximate divide

The fast path computes:

```text
q_fast = a * rcp_approx(b)
```

The reciprocal seed from `MUFU.RCP`/`rcp.approx.ftz.f32` is an approximation. A useful rule of thumb for normalized finite FP32 inputs is that the reciprocal seed is in the **2-3 ulp class** for the reciprocal value. The final multiply adds one normal FP32 rounding step, so the expected fast-division error is commonly **about 2-4 ulp** for well-scaled ordinary inputs.

That is not an IEEE guarantee. Error can be larger near overflow/underflow boundaries, with subnormals, infinities, NaNs, signed zero, or when flush-to-zero behavior is enabled. `--use_fast_math` also changes other math semantics, including FTZ behavior and approximate elementary functions.

### IEEE-compatible divide

IEEE round-to-nearest FP32 division targets a correctly rounded result, so the mathematical quotient is rounded to the nearest representable FP32 value. That means the result is within **0.5 ulp** of the exact real quotient, with the usual tie-to-even rule.

Hardware commonly reaches this by starting with an approximate reciprocal seed and refining it. A simplified Newton-Raphson reciprocal refinement is:

```text
r0 = rcp_approx(b)
e0 = 1 - b * r0
r1 = r0 + r0 * e0
e1 = 1 - b * r1
r2 = r1 + r1 * e1
q  = a * r2
```

The compiler-generated IEEE path is more careful than this sketch. It may use fused multiply-add (`FFMA`) to keep residuals accurate, add quotient correction steps, and include predicated fixups for exceptional values. This is why precise SASS usually has more iterations/instructions than the fast `MUFU.RCP` + `FMUL` sequence.

### Why refinement improves ulp

If the reciprocal seed has relative error `e`, one Newton step squares the leading error term: roughly `e -> e^2` for well-conditioned normalized inputs. A seed that is only a few ulp accurate can become accurate enough after one or two fused refinement/correction steps for the final rounded quotient to meet the 0.5 ulp IEEE target.

## Expected findings

On modern NVIDIA GPUs, the expected qualitative disassembly is:

```text
fast / __fdividef / explicit rcp.approx:
    MUFU.RCP
    FMUL

ieee / __fdiv_rn:
    MUFU.RCP or equivalent reciprocal seed
    FFMA/FMUL refinement and quotient correction
    optional predicate/control instructions for edge cases
```

The `inspect_div.py` summary prints matching instruction lines so the exact local architecture result can be pasted into future notes.