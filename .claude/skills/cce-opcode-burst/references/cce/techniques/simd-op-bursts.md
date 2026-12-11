# SIMD per-opcode registry

The registry of measured SIMD vector-opcode lines. The SIMT counterpart is `op-bursts.md`; the general ladder and purity rules are `single-opcode-burst.md`; runnable bodies are under `cce/examples/simd/`. A SIMT row and a SIMD row are different rows for the same mathematical operation and are never compared.

Inside an ST study, the SIMD single-opcode study (`simd-uarch/simd-uarch.md`) and the SIMD theoretical file (`<case-name>-theoretical-simd.md`) draw their lines from here. The cycle term a study uses is:

```text
ceil(issues / popped per cycle) + latency − 1
```

The long-burst capacity line is `popped per cycle × bytes or elements per issue`. A short burst sits under capacity by its latency tail — that is the term, not the capacity.

## The registry

Look up in this order: the opcode, then the dtype, then the pop pattern. A row that matches is cited — the study does not re-run it (`analyze/st-analysis/procedure.md`). A climb that beats a row updates the row; it does not open a second number. The decision table for add/replace/extend/stop-on-slower is `cce/techniques/README.md` ("Adding or updating a playbook row") — it applies to this table exactly as to the SIMT table.

| Op | Opcode | Dtype | Pops/cycle | Latency | Capacity / line | Body |
| --- | --- | --- | ---: | ---: | --- | --- |
| VLD | `RV_VLDI` | fp32 or fp16 | 2 | 9 | **512 B/cyc** | `cce/examples/simd/pure-burst.asc` (`-DOP=0`) |
| VSTI | `RV_VSTI` | fp32 or fp16 | 1 | 9 | **256 B/cyc** | `cce/examples/simd/pure-burst.asc` (`-DOP=1`) |
| VCVT | `RV_VCVT_F2F` | fp16→fp32 | 2 | 7 | **128 el/cyc** | `cce/examples/simd/pure-burst.asc` (`-DOP=4`) |
| VADD | `RV_VADD` | fp32 / fp16 | 2 | 7 | 128 / 256 el/cyc | `cce/examples/simd/pure-burst.asc` (`-DOP=2`) |
| VMUL | `RV_VMUL` | fp32 / fp16 | 2 | 8 | 128 / 256 el/cyc | `cce/examples/simd/pure-burst.asc` (`-DOP=3`) |
| VMULA | `RV_VMULA` | fp32 / fp16 | 1 (pair + skip) | 9 | 64 / 128 el/cyc | `cce/examples/simd/pure-burst.asc` (`-DOP=5`) |

Short-burst cells that were run (fp32 / fp16): VLD 256.00 / 170.67 B/cyc, VSTI 240.94 / 204.80 B/cyc, VCVT 73.14 el/cyc, VADD 51.20 / 102.40 el/cyc, VMUL 46.55 / 93.09 el/cyc, VMULA 34.13 / 68.27 el/cyc. A study that needs the burst term uses the formula, not these cells.

### Variants that count as different rows

- **`RV_VCVT_F2F` direction.** fp16→fp32 (the row above) and fp32→fp16 are different rows. Only the fp16→fp32 direction is held.
- **Load flavor.** `NORM` (256 B/issue) and `UNPK_B16` (128 B, half the elements) are different rows. Only `NORM` is held here; the PTO lowering of a 128-lane VMI load issues two `UNPK_B16` — that is a VMI-surface row, not this one.
- **Gather/scatter.** `RV_VGATHER2_BC` and `RV_VSCATTER` are opcodes of their own with their own rows when they are climbed. A gather row names its index pattern; the pattern is part of the key.

## Environment of a line

Same toolchain block as the SIMT registry (`op-bursts.md`): Ascend950PR (`dav-3510`), npusim, bisheng (clang 15.0.5) `--npu-arch=dav-3510`, CANN 9.2.0-beta.2. A toolchain change means re-run the rows a study uses and update them; lines from two toolchains never share one table.

A SIMD row additionally names the vector length it assumes (256 B register; fp32 VL 64, fp16 VL 128). A different vector length is a different row.

## How to take advantage

- **VLD pops twice per cycle** — two 256 B loads per cycle. A schedule that halves its load issues at the same byte count is free; a schedule that cannot fill 256 B per issue pays twice.
- **VMULA is the one-per-cycle arithmetic** — the fused multiply-add is slower per issue than the split `VMUL`/`VADD`, but one op for two products wins on issue count. Splitting a fused mac into two ops is a refuse (`techniques/schedules/simd-vmula.md`).
- **The latency tail is fixed** — a longer burst amortizes it; the term, not the short-burst B/cyc, is what a model uses.
- **Preload outside the band** — the second operand of VADD/VMUL/VMULA loads in the preload, so the band holds only the target op. A band that mixes loads with arithmetic measures a blend, not a line.

## Adding or updating a SIMD row

Follow `cce/techniques/README.md` ("Adding or updating a playbook row") — the decision table, the stop-and-investigate rule for a slower same-cell number, and the delivery list apply unchanged. SIMD specifics on top:

- The row's key is opcode, dtype, pop pattern, vector length — no thread count. There is no thread sweep.
- The delivery list's rate table is the (pop rate, latency) pair plus the burst term at the band that ran.
- The body is one `.asc` under `cce/examples/simd/` with `-DOP`, `-DDTYPE`, `-DNVEC` as arguments. A body frozen to one shape is refused.
