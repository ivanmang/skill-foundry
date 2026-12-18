# A5 ISA Verification Progress

> Updated: Mon Mar 23 09:29:27 HKT 2026
> Strategy: 1 case per dtype per instruction (not full suites)

## ✅ Verified (PASS)

| Instruction | Dtypes/Cases | Date | Time | Notes |
|-------------|--------------|------|------|-------|
| tadd | f32, f16, i32, i16 | 2026-03-23 | ~25s each | All dtypes PASS |
| tmul | f32, f16 | 2026-03-23 | ~25s each | |
| tsub | f32 | 2026-03-23 | 29s | |
| tdiv | f32 | 2026-03-23 | 29s | FP division |
| texp | case1 | 2026-03-23 | 26s | Transcendental |
| tcmp | f32 | 2026-03-23 | 19s | Predicate generation |
| tsel | case1 | 2026-03-23 | 20s | Predicated select |
| tscatter | case1 | 2026-03-23 | 18s | Scatter store (complement to tgather) |
| tassign | - | 2026-03-22 | 18s | From full run |
| tload | f32 | 2026-03-21 | - | MTE2 DMA |
| tgather | f32 | 2026-03-21 | - | VGATHER2 28cy latency |
| VLD/VST NORM | f32 | 2026-03-21 | - | VLD=9cy, VST=9cy |
| VADD | f32 | 2026-03-21 | - | 7cy latency |

## 📋 Remaining (Medium Priority)

| Instruction | Reason |
|-------------|--------|
| tlog | Transcendental (vln) |
| tsqrt, trecip, trsqrt | Math ops |
| tcvt | Type conversion modes |
| trowsum, tcolsum | Reduction (vcgadd) - 1 case each |

## ⚠️ Notes

- Use timeout 60s (30s too short for compile+run)
- Run single cases with -g filter, not full suite
- tcvt has namespace fix required (TCvt.hpp)
