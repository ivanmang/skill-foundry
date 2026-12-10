# LDS single-op Schedules

Hand-written CCE bodies for measuring `SIMT_LDS`. Playbook: `cce/techniques/op-bursts.md`. Ladder: `cce/techniques/single-opcode-burst.md`. Compile/launch: `cce/run/ascend.md`.

## Purity

Checksum sink only (1 word/thread). No `F2F` / convert in the sink. Target opcode + address helpers only.

## Index

Always `tid + i * threads` (strided; warp coalesces). Refuse contiguous `tid * WPT + i` and per-lane float4 — severe UB bank conflict (~4 B/cyc).

A 2D tile has a second choice: bytes between lane `t` and lane `t+1`. A packed fp16 pair at **4 B** is **79.92 B/cyc** loads-only at 256t; **16 B** between lanes is **29.36**. That is layout, not this index. See `cce/techniques/op-bursts.md`.

## Schedules

### Pack / typed width (fp16 GEMV-style half-tile, fixed `N=8192`)

| File | Role | What |
| --- | --- | --- |
| `schedule-1.asc` | refuse (narrow) | scalar fp16, 64 B/warp-issue — 34.79 B/cyc @256t |
| `schedule-2.asc` | **write** (pack @256) | uint32 pack, 128 B — **81.11 B/cyc** @256t |
| `schedule-3.asc` | write (tied) | typed `half2` — ISA-identical to S2, 81.11 |
| `schedule-4.asc` | write (tied) | typed `bfloat16x2_t` — ISA-identical to S2, 81.11 |

Params: `-DSIMT_THREADS=256`.

### Size-scaled LDS.b32 peak (fp32)

| File | Role | What |
| --- | --- | --- |
| `schedule-fp32-size.asc` | **write** (absolute LDS.b32 peak) | fp32 scalar, push `N`/WPT — **76.38** @256 (`N=24576`), **95.95** @512 (`N=49152`), **97.72** @1024 |

Params: `-DSIMT_THREADS=256|512|1024 -DLDS_N=…` (WPT ≈ 96 at 256/512 peaks). @2048 collapses.

### Size-scaled fp16 pair (WPT=96) — unverified

`schedule-2.asc` recompiled with `-DSIMT_WPT=96` (`N = 96 × threads` fp16 elements): same uint32 pack body, work per thread held while threads grow. Measured **47.54 @128, 74.98 @256, 96.99 @512, 91.38 @1024** (WPT capped to 28 by the 248 KB UB limit). **Not in the registry.** The 256-thread cell (74.98) contradicts the fixed-`N` pack row above (81.11 @256) — same variant, same thread cell, two numbers, cause not established (harness difference is likely: fixed work/thread vs fixed `N`, but unproven). Per the decision table in `cce/techniques/README.md` ("Same cell, slower — stop and investigate") this stays out of the registry until the discrepancy is resolved. Re-run pure and matched before treating either number as the line.

At matched issues/bytes, `bfloat16x2` ties fp32 at small tile and at @1024; at @512 peak bf16x2 ≈ **94.43** (close, not SoftLib). SoftLib ~114 needs IADD-free.

Charts: one IPC + one warps figure per Schedule at playbook stock (256t for pack; peak cell for size-scaled). ST study: shared chart thread = the best thread from `Analysis.baseline.md`.
