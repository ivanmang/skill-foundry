# FP32 division disassembly report — GB10 `sm_121`

Generated on NVIDIA GB10, compute capability 12.1, with CUDA 13.1 (`nvcc` release 13.1, PTX ISA 9.1 target `sm_121`).

## Source kernels

The source is `../div_modes.cu` and contains five kernels:

| Kernel | Source operation |
|--------|------------------|
| `operator_div_kernel` | `out[i] = a[i] / b[i]` |
| `fdividef_kernel` | `out[i] = __fdividef(a[i], b[i])` |
| `fdiv_rn_kernel` | `out[i] = __fdiv_rn(a[i], b[i])` |
| `explicit_rcp_mul_kernel` | inline PTX `rcp.approx.ftz.f32` then multiply |
| `refined_rcp_kernel` | inline PTX reciprocal plus software Newton/residual refinement sketch |

## Compile switches

### Fast-math build

```bash
nvcc -std=c++17 -O3 -arch=sm_121 -lineinfo ../div_modes.cu \
  --use_fast_math -ptx -o div_fast_sm_121.ptx

nvcc -std=c++17 -O3 -arch=sm_121 -lineinfo ../div_modes.cu \
  --use_fast_math -cubin -o div_fast_sm_121.cubin

nvdisasm --print-line-info div_fast_sm_121.cubin > div_fast_sm_121.sass
```

### IEEE-compatible build

```bash
nvcc -std=c++17 -O3 -arch=sm_121 -lineinfo ../div_modes.cu \
  -prec-div=true -prec-sqrt=true -ftz=false -fmad=true \
  -ptx -o div_ieee_sm_121.ptx

nvcc -std=c++17 -O3 -arch=sm_121 -lineinfo ../div_modes.cu \
  -prec-div=true -prec-sqrt=true -ftz=false -fmad=true \
  -cubin -o div_ieee_sm_121.cubin

nvdisasm --print-line-info div_ieee_sm_121.cubin > div_ieee_sm_121.sass
```

## Compile switch to SASS mapping

| Build | Kernel | PTX op | Key SASS |
|-------|--------|--------|----------|
| `--use_fast_math` | `operator_div_kernel` | `div.approx.ftz.f32` | `MUFU.RCP` + `FMUL.FTZ` |
| `--use_fast_math` | `fdividef_kernel` | `div.approx.ftz.f32` | `MUFU.RCP` + `FMUL.FTZ` |
| `--use_fast_math` | `fdiv_rn_kernel` | `div.rn.ftz.f32` | reciprocal seed plus `FFMA` correction |
| `--use_fast_math` | `explicit_rcp_mul_kernel` | `rcp.approx.ftz.f32`, `mul.ftz.f32` | `MUFU.RCP` + `FMUL.FTZ` |
| IEEE flags | `operator_div_kernel` | `div.rn.f32` | reciprocal seed plus longer `FFMA`/predicate correction path |
| IEEE flags | `fdividef_kernel` | `div.approx.f32` | approximate reciprocal multiply, with subnormal scaling checks |
| IEEE flags | `fdiv_rn_kernel` | `div.rn.f32` | same precise divide family as operator division |
| IEEE flags | `explicit_rcp_mul_kernel` | `rcp.approx.ftz.f32`, `mul.f32` | `MUFU.RCP` + `FMUL` |

## Fast math: `a / b`

PTX:

```ptx
div.approx.ftz.f32 %r8, %r6, %r7;
```

SASS excerpt from `operator_div_kernel`:

```text
/*0110*/                   MUFU.RCP R11, R4 ;
/*0120*/                   FMUL.FTZ R9, R2, R11 ;
```

This is the expected fast division implementation:

```text
r0 = approx_reciprocal(b)
q  = a * r0
```

The local ULP sample for finite values with `a in [-2, 2]` and `b in [0.5, 2]` reported:

```text
operator_div             max_ulp=2 mean_ulp=0.297831
__fdividef               max_ulp=2 mean_ulp=0.297831
explicit_rcp_mul         max_ulp=2 mean_ulp=0.297831
```

So on this GB10 sample, the fast reciprocal-multiply path landed at max 2 ulp. That matches the expected approximate reciprocal class: usually about 2-4 ulp for ordinary normalized inputs, not an IEEE guarantee.

## IEEE mode: `a / b`

PTX:

```ptx
div.rn.f32 %r8, %r6, %r7;
```

SASS excerpt from `operator_div_kernel`:

```text
/*0100*/                   MUFU.RCP R8, R3 ;
/*0120*/                   FFMA R9, -R3, R8, 1 ;
/*0130*/                   FFMA R9, R8, R9, R8 ;
/*0140*/                   FFMA R8, R0, R9, RZ ;
/*0150*/                   FFMA R10, -R3, R8, R0 ;
/*0160*/                   FFMA R9, R9, R10, R8 ;
```

That first straight-line part is the core reciprocal refinement and quotient residual correction. Using `a = R0` and `b = R3`, the algorithm is approximately:

```text
r0 = rcp_approx(b)             // MUFU.RCP
e0 = 1 - b * r0                // FFMA -b, r0, 1
r1 = r0 + r0 * e0              // one Newton reciprocal refinement
q0 = a * r1                    // provisional quotient
residual = a - b * q0          // exact-ish residual via FFMA
q1 = q0 + r1 * residual        // quotient correction
```

For normal finite values this is already enough to get very close to the correctly rounded quotient. The full IEEE lowering contains more code because it must also handle subnormals, zeros, infinities, NaNs, sign rules, and exact rounding decisions.

Later in the same SASS block, the compiler emits predicate checks and a more guarded correction path:

```text
/*02d0*/                   FSETP.GTU.FTZ.AND P0, PT, |R0|, +INF , PT ;
/*02e0*/                   FSETP.GTU.FTZ.AND P1, PT, |R3|, +INF , PT ;
/*0330*/                   FSETP.NEU.FTZ.AND P2, PT, |R0|.reuse, +INF , PT ;
/*0340*/                   FSETP.NEU.FTZ.AND P1, PT, |R3|, +INF , PT ;
/*0350*/                   FSETP.NEU.FTZ.AND P0, PT, |R0|, +INF , PT ;
/*0410*/              @!P0 FFMA R7, R0, 1.84467440737095516160e+19, RZ ;
/*0420*/              @!P1 FFMA R8, R3, 1.84467440737095516160e+19, RZ ;
/*04a0*/                   MUFU.RCP R8, R3 ;
/*04b0*/                   FADD.FTZ R11, -R3, -RZ ;
/*04d0*/                   FFMA R13, R8, R11, 1 ;
/*04e0*/                   FFMA R10, R8, R13, R8 ;
/*04f0*/                   FFMA R7, R0, R10, RZ ;
/*0500*/                   FFMA R8, R11, R7, R0 ;
/*0510*/                   FFMA R13, R10, R8, R7 ;
/*0520*/                   FFMA R8, R11, R13, R0 ;
/*0530*/                   FFMA R7, R10, R8, R13 ;
/*0610*/                   FFMA.RZ R0, R10.reuse, R8.reuse, R13.reuse ;
/*0630*/                   FFMA.RM R3, R10, R8, R13 ;
/*0680*/                   FFMA.RP R0, R10, R8, R13 ;
/*06b0*/                   FSETP.NEU.FTZ.AND P0, PT, R0, R3, PT ;
```

This second section does three important things:

1. It detects exceptional or hard cases using predicate compares (`FSETP`).
2. It rescales very small operands by `2^64` (`1.84467440737095516160e+19`) so subnormal-sensitive cases can be processed with more useful significand bits.
3. It evaluates correction candidates with directed rounding forms (`FFMA.RZ`, `FFMA.RM`, `FFMA.RP`) and compares them, which is part of deciding the correctly rounded round-to-nearest FP32 result.

The local ULP sample reported:

```text
operator_div             max_ulp=0 mean_ulp=0.000000
__fdiv_rn                max_ulp=0 mean_ulp=0.000000
refined_rcp              max_ulp=0 mean_ulp=0.000000
```

This means the IEEE compiler path matched the host-side correctly rounded FP32 reference for this sample. The contract is correctly rounded round-to-nearest FP32, i.e. within 0.5 ulp of the exact real quotient with tie-to-even behavior.

## `__fdividef` under IEEE flags

`__fdividef` remains an approximate divide request even when the translation unit is compiled with `-prec-div=true`:

```ptx
div.approx.f32 %r8, %r6, %r7;
```

SASS excerpt:

```text
/*0110*/                   FSETP.GEU.AND P0, PT, |R8|, 1.175494350822287508e-38, PT ;
/*0120*/              @!P0 FMUL R8, R8, 16777216 ;
/*0130*/              @!P0 FMUL R0, R0, 16777216 ;
/*0140*/                   MUFU.RCP R11, R8 ;
/*0150*/                   FMUL R11, R11, R0 ;
```

So `__fdividef` is not the IEEE-compatible path. It asks for a fast approximate divide and gets reciprocal-multiply, with a little extra scaling logic when FTZ is disabled.

## Full generated files

- `summary_sm_121.txt`: compact extracted PTX/SASS lines.
- `div_fast_sm_121.ptx`: full fast-math PTX.
- `div_fast_sm_121.sass`: full fast-math SASS.
- `div_ieee_sm_121.ptx`: full IEEE-mode PTX.
- `div_ieee_sm_121.sass`: full IEEE-mode SASS.
- `ulp_sm_121.txt`: local finite-sample ULP check.