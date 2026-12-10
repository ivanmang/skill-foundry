# Per-operator burst playbooks

How to drive each common SIMT opcode to its best line. `single-opcode-burst.md` is the general ladder — coalescing, fixed work/thread sweep, burst isolation, packing, purity — in the order to climb it. This file is the ladder already climbed: per operator, the Schedule that won, the spelling to refuse, what limits it, and the measured constants on this target. When a case needs one of these operators, start here instead of re-running the search; re-run the ladder only when a kernel's effective rate lands above the line here, which means the line is stale or polluted (the consistency rule in `tilelang/techniques/stage-model.md`).

## The registry

Look up in this order: the opcode, then the dtype and width, then the thread cell. A row that matches is cited — the study does not re-run it (`analyze/st-analysis/procedure.md`). A climb that beats a row updates the row; it does not open a second number.

| Op | Variant (dtype, width) | Best cell | Line |
| --- | --- | --- | --- |
| LDS | fp16 pair, 128 B/issue | 256t pack | **81.11** B/cyc |
| LDS | fp32 b32, size-scaled | 1024t | **97.72** B/cyc (76.38 @256, 95.95 @512) |
| LDS | fp16 pair, 4 B lane, loads-only | 256t | 79.92 B/cyc |
| F2F | fp16→fp32 packed, barrier | 256t only | **107.79** el/cyc (39.57 @512, 30.65 @1024) |
| FFMA | fp32, barrier | 256→1024t | 20.90 → 26.01 el/cyc; staged **32.38** |
| STS | fp32 coalesced | 256→1024t | 92.30 → **99.60** B/cyc |
| FMNMX | fp32 abs (`fmaxf(v,-v)`), drained preload | 512t | **19.07** el/cyc (18.12 @128, 18.66 @256, 15.79 @1024) |
| FDIV | fp32 reciprocal (`SIMT_FDIV_I`), drained preload | 512t | **27.63** el/cyc (17.96 @128, 24.82 @256, 11.18 @1024) |
| FMUL | fp32 register-scale multiply, drained preload | 512t | **41.37** el/cyc (33.85 @128, 40.35 @256, 22.41 @1024) |

Width and dtype are part of the key. A packed fp16 pair and a scalar fp16 are two rows for one opcode, and they do not share a line. A new opcode, or a config this table does not hold, is climbed in the study and offered back (`cce/techniques/README.md`, "Adding a new opcode's playbook").

The row is the record: body path, parameters, line, environment. Raw logs stay in the case that produced them; the body and its params reproduce the line.

## Environment of a line

A row is valid for the toolchain that measured it. Recorded: Ascend950PR (`dav-3510`), npusim, bisheng (clang 15.0.5) `--npu-arch=dav-3510`, CANN 9.2.0-beta.2. When the toolchain changes, re-run the ladder for the opcodes the new study uses and update the rows. Do not mix lines from two toolchains in one model.

Naming: **Schedule 1, Schedule 2, …** — not "Attempt" or "v3/v4". File tags may keep a version suffix; the note does not.

The constants are measured hardware facts on dav-3510, unified buffer, read per `tilelang/techniques/single-opcode-rate.md`. Runnable Schedule bodies live under `cce/examples/{lds,f2f,ffma,sts,fmnmx,fdiv,fmul}/` (each folder has a README). Pack LDS / FFMA use fixed `N=8192` unless noted. F2F uses fixed 32 el/thread (`N = 32 × threads`). These playbook charts were drawn at the playbook **stock** (usually 256t). Inside an ST study, rate tables sweep 128/256/512/1024 and charts lock to the best thread from `Analysis.baseline.md` — one shared chart thread for the whole `simt-uarch` note (`single-opcode-burst.md`). Do not attach a chart set per thread cell.

**Microbench vs case VF.** Single-launch pure Schedules chart that VF. A post-`END` blank outside the target-op busy union does not change the rate. An all-warp gap inside the body is an I-cache miss: split into equal pieces and chart any one (`tilelang/techniques/i-cache-stall.md`).

## LDS — load from unified buffer

Two lines, do not confuse them:

| Line | Cell | Rate | Use |
| --- | --- | --- | --- |
| Pack (fp16 GEMV-style) | 256t, `N=8192` pairs, 128 B/issue | **81.11 B/cyc** | stock GEMV / half-tile roof at 256t |
| Size-scaled LDS.b32 (fp32) | 256t WPT=96 → **76.38**; 512t WPT=96 → **95.95**; 1024t → **97.72** | absolute pure LDS.b32 peak | roof when LDS.b32-bound and can size-scale |

| Fact | Value |
| --- | --- |
| Active latency | 27–29 cycles per issue |
| Scalar fp16 width | 64 B (32 lanes × 2 B) |
| LDS.b32 / pack width | 128 B (32 lanes × 4 B) — fp32, uint32 pack, `half2`, `bfloat16x2_t` |
| Issue-rate with ~1 `IADD_I` / `LDS` | ~0.60–0.76/cyc at the peaks; SoftLib ~114 needs ~0.9 |

```text
Schedule 2 warp issue:  lane0→(e0,e1) … lane31→(e62,e63)   ← 32 × 4 B = 128 B
index: tid + i * threads   (strided). contiguous tid*WPT+i → ~4 B/cyc — refuse
```

**Lane stride of a 2D tile** (not the index bug above). One warp issue is 32 lanes. The bytes between lane `t` and lane `t+1` decide the bank replay.

| Layout | Bytes between lanes | 256t, loads only |
| --- | --- | --- |
| Packed pair, `A` contiguous in the lane axis. One `uint32` word holds the fp16 pair `(A[2c, n], A[2c+1, n])`. Lane `t` reads word `t`. | **4 B** — banks 0–31 once, 128 B/issue | **79.92 B/cyc** |
| Row stored with the other axis packed inside the lane step | **16 B** | **29.36 B/cyc** |

Use the 4 B layout when the kernel is LDS-bound on fp16 pairs. The 16 B layout is the in-kernel floor people mistake for the memory ceiling; it is bank replay. 79.92 is a loads-only line at 256t. It is not the 1024t size peak (**97.72**), and a fused kernel that unpacks the word by taking its address will sit far under it for a different reason (`tilelang/techniques/schedule-patterns.md`, packed pair).

- **Write (pack @256)** — Schedule 2 uint32 / Schedule 3 `half2` / Schedule 4 `bfloat16x2_t` — ISA-identical **81.11**. Checksum sink only. Bodies: `cce/examples/lds/schedule-{2,3,4}.asc`.
- **Write (LDS.b32 peak)** — size-scaled fp32, strided, WPT≈96: **76.38 @256**, **95.95 @512**, **97.72 @1024** (best measured; @2048 collapses). Body: `cce/examples/lds/schedule-fp32-size.asc`.
- **Refuse** — Schedule 1 scalar fp16; contiguous `tid * WPT + i`; per-lane float4 (also bank-conflicts); convert/`F2F` in the LDS sink; treating `bfloat16x2` as SoftLib ~114. At matched issues/bytes, bf16x2 ≡ fp32 at small tile and at @1024 peak; at @512 peak bf16x2 is slightly behind (~94.43 vs 95.95). Body: `cce/examples/lds/schedule-1.asc`.
- **Limit** — `IADD_I` 1:1 with `LDS` (pointer CSE / pre-addr / unroll do not clear it); SoftLib ~114 open. @256t past WPT=96 denser WPT drops — 8 warps cannot hide latency (76.38 is the 256t size ceiling).

## F2F — fp16 to fp32 convert

| Fact | Value |
| --- | --- |
| Active latency | 8 cycles per issue |
| Schedule 1 width | 32 values / warp-issue |
| Schedule 2+ width | 64 values (`__half22float2`) |
| Best line | **107.79 el/cyc @256t** — Schedule 4, barrier-aligned (**256t-only ceiling**) |
| Same S4 @512 / @1024 | **39.57** / **30.65** — busy inflates; warps over-fill the issue window |
| Co-issue in the pure band @256 | 4 warps per tick |

```text
preload (per warp)     BARRIER      pure F2F band
w0  ▓▓▓▓▓▓▓▓▓▓           |||          ████████████
…                        |||          ████████████     ← 4 warps / tick @256
w7           ▓▓▓▓▓▓▓▓▓▓  |||          ████████████
```

- **Write** — Schedule 4: preload `uint32`, reinterpret as `half2`, `asc_syncthreads` before and after the convert band. Body: `cce/examples/f2f/schedule-4.asc`.
- **Refuse** — Schedule 1 scalar; Schedule 2 `__half22float2` from two `half` regs (`PRMT` in the window); Schedule 3 word-preload without barrier; treating 107.79 as valid at 512/1024. Bodies: `cce/examples/f2f/schedule-{1,2,3}.asc`.
- **Limit** — 107.79 is a **dedicated-microbench ceiling at 256t**. Past 256t the barrier band collapses. In a fused kernel the consumer issues inside the convert band; practical fused rate ~47 el/cyc. A fused unpack of a packed word must be this vectorized cast, not an address pun (`tilelang/techniques/schedule-patterns.md` §9).
- **Barriers are load-bearing (measured).** The same body with both `asc_syncthreads` removed is worse at every thread count: 52.51 @128, 38.46 @256, **17.07 @512** (busy 960 vs 432), 27.35 @1024. Without the barrier each warp enters the band right after its own preload and the warps stagger apart; the barrier stacks arrivals into one issue window. Do not remove the barriers to "clean up" `SIMT_BAR_THREAD_BLOCK` — those issues buy the alignment.

## FFMA — fp32 multiply-add on registers

| Fact | Value |
| --- | --- |
| Active latency | 11 cycles per issue |
| Issue width | 32 products — no wider ISA observed |
| Best microbench line | Schedule 3 barrier: **20.90 @256** → **24.67 @512** → **26.01 @1024** (improves with warps; still lower bound) |
| Practical staged ceiling | **32.38 el/cyc** (serial fused case) |

```text
source as float2  →  still 2 × scalar FFMA emitted  (no vector FFMA ISA)
```

- **Write** — Schedule 3: preload+convert, barrier around the multiply band, scalar `FFMA`. Body: `cce/examples/ffma/schedule-3.asc`.
- **Refuse** — expecting `float2` sources to widen the issue (Schedule 2 buys schedule density only). Bodies: `cce/examples/ffma/schedule-{1,2}.asc`.
- **Limit** — issue-bound; window may leak preload → microbench lines are lower bounds below serial 32.38. An all-warp 0-IPC hole inside the body: `tilelang/techniques/i-cache-stall.md` (equal pieces, any one piece). A post-`END` blank outside the busy union leaves the single-launch rate as it is.

## STS — fp32 store to unified buffer

| Fact | Value |
| --- | --- |
| Active latency | 20 cycles per issue |
| Issue width | 128 B (32 lanes × 4 B) |
| Line | **92.30 @256** → **95.34 @512** → **99.60 @1024** (best measured; mild warp scaling) |

```text
warp issue: lane0→out[tid] … lane31→out[tid+31]   ← 32 × 4 B = 128 B
```

- **Write** — Schedule 1 coalesced; pack `float2` stores when the producer holds pairs. Body: `cce/examples/sts/schedule-1.asc`.
- **Refuse** — nothing observed that beats coalesced.
- **Limit** — none observed among the four pipes for store; strongest streaming store line ~100 B/cyc @1024t.

## FMNMX — fp32 abs on registers

| Fact | Value |
| --- | --- |
| Active latency | 9 cycles per issue |
| Issue width | 32 elements |
| Line (Schedule 2, drained) | 18.12 @128 → 18.66 @256 → **19.07 @512** → 15.79 @1024 |
| Schedule 1 (band under preload drain) | 10.75 → 12.15 → 11.92 → 12.47 |

- **Write** — Schedule 2: preload, **drain it fully** (load-bearing barrier: thread 0 publishes one preload value through UB and everyone reads it back), then the `fmaxf(v, -v)` band, integer XOR checksum to a separate sink region. Body: `cce/examples/fmnmx/schedule-2.asc`.
- **Refuse** — Schedule 1: the abs band sits under `SIMT_LDS` / `SIMT_IADD_I` drain and one all-warp gap opens at the checksum — busy 1375 vs 859 @512t. `fmaxf(v, c)` with an immediate emits `SIMT_FMNMX_I`, a different opcode; count it separately. Body: `cce/examples/fmnmx/schedule-1.asc`.
- **Limit** — past 512 the window over-fills (15.79 @1024). The drained-preload shape below applies to FDIV and FMUL the same way.

## FDIV — fp32 reciprocal (`SIMT_FDIV_I`)

| Fact | Value |
| --- | --- |
| Active latency | 19 cycles per issue |
| Issue width | 32 elements |
| Line (Schedule 2, drained) | 17.96 @128 → 24.82 @256 → **27.63 @512** → 11.18 @1024 |
| Schedule 1 (band under preload drain) | 15.46 → 16.38 → 17.37 → 18.16 |

- **Write** — Schedule 2: same drained-preload shape as FMNMX, band `1.0f / v`. Body: `cce/examples/fdiv/schedule-2.asc`.
- **Refuse** — Schedule 1 (polluted band); `a / b` two-register division, which emits a different expansion than the register-source reciprocal. Body: `cce/examples/fdiv/schedule-1.asc`.
- **Limit** — hard over-fill past 512 (11.18 @1024): the 19-cycle latency wants fewer in-flight warps. A short band stays latency-bound: `busy ≈ latency + spacing × (issues − 1)` — 16 issues cost ~280 cycles regardless of either line.

## FMUL — fp32 multiply (register scale)

| Fact | Value |
| --- | --- |
| Active latency | 10–11 cycles per issue |
| Issue width | 32 products |
| Line (Schedule 2, drained) | 33.85 @128 → 40.35 @256 → **41.37 @512** → 22.41 @1024 |
| Schedule 1 (band under preload drain) | 24.98 → 23.68 → 21.70 → 8.28 (fragmented union) |

- **Write** — Schedule 2: same drained-preload shape, band `v[i] * s` with `s` in one register. Body: `cce/examples/fmul/schedule-2.asc`.
- **Refuse** — Schedule 1 (band under drain; at 1024t the busy union fragments into short pieces); **`v * v` compiles to `SIMT_FFMA`** — a square is not an FMUL row; check the trace. Body: `cce/examples/fmul/schedule-1.asc`.
- **Limit** — the 512 cell sits near the issue limit (32 el/issue at 11-cycle latency ≈ one issue per 2 cycles ≈ 42 el/cyc); past 512 the window over-fills.

## The drained-preload shape (shared by FMNMX / FDIV / FMUL Schedule 2)

Preload-only bands are polluted by their own address and load drain: `SIMT_LDS` / `SIMT_IADD_I` issues keep landing after the first target-op issue and stretch the busy union. The fix is three body changes, measured together on all three opcodes:

1. **Separate sink region** (`buf + kN*4`, not `buf`) so nothing keeps preload values alive across the sink.
2. **Load-bearing barrier** — thread 0 stores one preload value to UB, barrier, everyone reads it. Without a consumer the compiler hoists band issues above the barrier and the drain re-mixes.
3. **Integer XOR checksum** — no convert/multiply in the tail.

Trace check: the band's first issue must come after the last preload issue, and the window must hold no ≥40-cycle all-warp gap. On dav-3510 the busy unions fell 1375→859 (FMNMX), 943→593 (FDIV), 755→396 (FMUL) at 512t.

## Reading the playbooks

- Pick the line that matches the studied launch (threads, dtype, width). Pack **81.11** is the 256t fp16 pack cell; LDS.b32 peak **97.72** is @1024 size-scaled; F2F **107.79** is **256t-only**; FMNMX / FDIV / FMUL write lines are the **512t** drained cells.
- **Thread-count tradeoff for convert-heavy kernels:** LDS / STS / FFMA improve with warps; **F2F collapses** past 256t and the drained arithmetic bands **peak at 512t** (over-fill at 1024t). A F2F-heavy GEMV serial model is strongest at **256t**; 1024t pays only for pure streaming (LDS/STS-dominated, no converts).
- Off-cell launches run their own ladder (`single-opcode-burst.md`).
- One chart set per Schedule at the note's shared chart thread (playbook stock here; ST study: the best thread from `Analysis.baseline.md`).
- A fused kernel is expected below LDS and F2F microbench lines (window pollution) and near the FFMA staged cap.
