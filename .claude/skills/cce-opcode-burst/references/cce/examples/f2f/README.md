# F2F single-op Schedules

Hand-written CCE bodies for measuring `SIMT_F2F` (fp16 → fp32). Playbook: `cce/techniques/op-bursts.md`. Ladder: `cce/techniques/single-opcode-burst.md`. Compile/launch: `cce/run/ascend.md`.

## Purity

Preload `LDS` is unavoidable; measure the convert busy-union only. No extra converts in a sink.

## Params

- `-DSIMT_THREADS=128|256|512|1024`
- `-DSIMT_WPT=32` — fp16 elements per thread (fixed work/thread). `N = WPT × threads`

Sensitivity: Schedule 4’s ceiling is **256t-only** (107.79 → 39.57 @512 → 30.65 @1024). Name the collapse when past 256t. This playbook charts at **256t** stock; multi-thread numbers live in the sensitivity table. Inside an ST study, charts lock to the best thread from `Analysis.baseline.md` (`tilelang/techniques/single-opcode-rate.md`).

## Schedules

| File | Role | What |
| --- | --- | --- |
| `schedule-1.asc` | baseline | scalar `__cvt_float` |
| `schedule-2.asc` | refuse | `__half22float2` from two `half` regs → `PRMT` in window |
| `schedule-3.asc` | step | uint32 preload, reinterpret → no `PRMT`, warps may stagger |
| `schedule-4.asc` | **write** | Schedule 3 + `asc_syncthreads` — **107.79 el/cyc @256t** (collapses past 256t) |
