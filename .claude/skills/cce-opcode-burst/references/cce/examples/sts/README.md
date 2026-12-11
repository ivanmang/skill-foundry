# STS single-op Schedules

Hand-written CCE bodies for measuring `SIMT_STS` (fp32 store to unified buffer). Playbook: `cce/techniques/op-bursts.md`. Ladder: `cce/techniques/single-opcode-burst.md`. Compile/launch: `cce/run/ascend.md`.

## Purity

Store-only body: write constants, no preload converts.

## Params

- `-DSIMT_THREADS=256|512|1024`
- `-DSIMT_WPT=32` — floats per thread; `N = WPT × threads`

## Schedules

| File | Role | What |
| --- | --- | --- |
| `schedule-1.asc` | **write** | coalesced store, 128 B/warp-issue — **92.30 @256** → **95.34 @512** → **99.60 @1024** |

Charts: one IPC + one warps figure at playbook stock (256t); multi-thread numbers in the sensitivity table. ST study: shared chart thread = the best thread from `Analysis.baseline.md`.
