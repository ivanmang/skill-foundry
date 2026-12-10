# FFMA single-op Schedules

Hand-written CCE bodies for measuring `SIMT_FFMA` (fp32 FMA on registers). Playbook: `cce/techniques/op-bursts.md`. Ladder: `cce/techniques/single-opcode-burst.md`. Compile/launch: `cce/run/ascend.md`.

## Purity

Preload+convert (`LDS`+`F2F`) is unavoidable; measure the multiply busy-union only.

## Params

- `-DSIMT_THREADS=128|256|512|1024` (playbook stock charts @256; ST study sweeps all four); fixed `N=8192`
- Host copies two fp16 tiles (operands A and B)

## Schedules

| File | Role | What |
| --- | --- | --- |
| `schedule-1.asc` | baseline | scalar `va*vb+va` after preload+convert |
| `schedule-2.asc` | refuse (width) | float2 sources — ISA still emits scalar `FFMA` |
| `schedule-3.asc` | **write** | barrier around mul band — **20.90 @256** → **24.67 @512** → **26.01 @1024** (lower bound; serial fused **32.38**) |

Charts: one IPC + one warps figure per Schedule at playbook stock (256t). ST study: shared chart thread = the best thread from `Analysis.baseline.md`. No packed FFMA on this ISA.
