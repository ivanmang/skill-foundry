# Schedule patterns (TileLang SIMT)

How to **write** the schedule classes that `stage-model.md` names, for a class that does not yet have a row in `techniques/schedules/INDEX.md`. A new schedule, and any class once it has a row, is added and read through `techniques/schedules/ADDING.md`. This file does not grow a second copy of a schedule that index already holds.

That file is the note shape and accounting; this file is the TileLang spelling. Cross-formula: any body that stages load → convert → compute → store through UB can use these patterns. Compile with `tilelang/run/ascend.md`.

Use only when the study asked for the theoretical model, or when a clear next lever exists after Base / Serial / Op-matched. Do not invent every optional class for every kernel.

Notation below: `slab` = rows in one VF launch; `threads` = launch size; a **strip** = `threads` consecutive rows (one row per thread). Fragments are thread-private registers.

## Ladder (order to climb)

```text
Base (focus shape + best thread from Analysis.baseline.md)
  →  Serial  →  Op-matched  →  Warp-pipeline  →  Prefetch (dbl / deeper)  →  Multi-acc  →  Pair-cast
     ↑ first two climb directions (procedure.md) ↑         ↑ optional ↑
```

This ladder is not a run list. Open `techniques/schedules/INDEX.md` first. A class that already has a row is read from that row. A class that has no row is tried one at a time, and only when its write section names a gain for this kernel. Stop when the next class does not apply (no strip structure, live set spills, bank floor unchanged). Moving a class into the index follows `techniques/schedules/ADDING.md`, including Background and the match test, and this file then cites that row instead of keeping a second spelling.

---

## 1. Base — the baseline body at the stock cell

The first body from `Analysis.baseline.md`, on the focus shape at the best thread. Carried into the theoretical note as the reference. The climb may replace it when a later schedule's full-case window is shorter. Measure it; use it as the reference VF in `stage-model.md` §2–§3.

## 2. Serial — one stage at a time

Run one instruction band, then the next: load+convert, then multiply, then store — each stage a dense band. Answers whether the base spelling's interleaving was the cost. Closest to the serial model by construction.

```text
write:
    xf[K]  = Cast(x_ub[…])                 # once
    af[slab, K] = Cast(a_ub[…])            # all load+convert first
    acc[…] = 0
    for k:  acc += af[:, k] * xf[k]        # pure multiply band
    out_ub[…] = acc                        # store band

refuse:
    LDS → F2F → FFMA → STS per element     # Base interleave; holes between groups
```

Live set ≈ `slab×K + K + slab` fp32/thread-scale fragments. If it spills, shrink to the largest spill-free tile and name that ceiling in Limitations (`stage-model.md`).

## 3. Op-matched — the uarch winners at TileLang level

Try to implement, in the DSL, the per-opcode techniques that won in `simt-uarch/simt-uarch.md` (the CCE instruction schedules), where TileLang can emit them. Record what was **emitted**, not what was asked for.

```text
write:
    convert x once into xf[K]          # packed convert if dtype allows
    keep accumulators in fragments
    pack stores when pairs are ready   # float2 STS when producer holds pairs

refuse:
    convert x again on every product
    force packed A loads the DSL cannot emit  # then claim "op-matched LDS"
```

If live state grows (`acc` + `xf` + …) and spills appear (`LDK`/`STK`), that is a **register ceiling** — go to Serial (or shrink the tile), not more packing.

## 4. Warp-pipeline — stages per strip

Same stage order as Serial, but one strip of `threads` rows at a time. Later strips are not gated on a whole-slab LDS→F2F drain.

```text
write:
    xf[K] = Cast(x_ub[…])                  # once per VF
    for t in strips:                       # strip = threads rows
        af[threads, K] = Cast(a_ub[t*threads + …])
        mac strip t into acc
        store strip t

refuse:
    wait for entire slab af before any multiply   # Serial whole-slab drain
```

Scratch is strip-sized (`af[threads, K]`), so register pressure drops vs Serial at the same `N`.

## 5. Double-buffer — prefetch strip `t+1`

Keep the next strip’s loads in flight while multiplying the current strip.

```text
write:
    prolog:   load strip 0 → af0
    steady:   prefetch strip t+1 → idle half
              mac+store strip t from ready half
    epilog:   mac+store last strip

refuse:
    load strip t, wait, convert, mac, store, then start t+1   # no overlap
```

Needs ≥ 2 strips. Prefetch depth of one strip may still leave **LDS holes** between bursts — deepen prefetch next.

## 6. Deeper prefetch (quad-buffer class)

Put several strips in flight so the slab’s `A` loads issue as **one** band instead of short bursts separated by drain holes.

```text
write:
    prolog:   load strips 0 .. D-2 into af0 .. af(D-2)
    steady:   prefetch strip t+(D-1); mac+store strip t
    epilog:   mac+store remaining strips
    # D = prefetch depth (e.g. 4 strips → 4 af halves)

refuse:
    deepen prefetch when the mid-band issue rate is already bank-replay bound
    # more in-flight loads do not fix a bad lane stride
```

Needs `n_strips ≥ D`. If the merged band still sits far below the pure LDS line, name an **in-kernel bandwidth floor** (lane stride / bank replay) in Limitations — do not keep deepening.

## 7. Multi-acc / ILP

When independent strips (or half-fragments) wait on a long serial `acc += …` chain, split into several accumulators advanced in the **same** `k` loop. Straight-line control (no modular `t`-loop) keeps that VF's instruction stream shorter (`i-cache-stall.md`).

```text
write:
    split independent work into acc0, acc1, … (or half-fragments af*a / af*b)
    for k:
        acc0 += …; acc1 += …; …            # several chains per iteration
    store combined results

refuse:
    even/odd indexing inside one Parallel body when the Ascend
    structural-equal check rejects it — split fragments instead
    claim LDS improved when only the FFMA tail shortened
```

Fragment-half split: each buffer sees **one** index expression per `Parallel` body (e.g. cols `0..3` and `4..7` in separate fragments). That is a compile workaround, not a math change.

## 8. Drop auto thread-storage sync (optional lever)

Codegen may insert `asc_syncthreads` via the thread-storage-sync pass. When every `out_ub` write is **thread-private**, UB inputs are ordered by MTE2 pipe syncs, and VF→MTE3 uses notify/wait in the host wrapper, those barriers can gate the store on the slowest warp’s FFMA for no correctness reason.

```python
# tilelang.compile(..., pass_configs={
#     "tl.disable_data_race_check": True,
#     "tl.disable_thread_storage_sync": True,  # opt-in
# })
```

```text
write (opt-in):  disable_thread_storage_sync when the family has no cross-thread UB writes
refuse:          disable it on bodies that share UB cells across threads
```

See `tilelang/run/ascend.md`. Re-check correctness (`PASS`) after enabling.

## 9. Packed pair — cast, do not take the address

Use this when the tile is fp16 pairs in a 32-bit word and lanes are 4 B apart (`cce/techniques/op-bursts.md`, lane stride). The load can be fast and the kernel still slow if the unpack spills.

```text
write:
    load the uint32 word
    Cast the packed float16x2 / half2 to float2
        # codegen emits __half22float2 only for a vectorized cast
        # (source has 2, 4, or 8 float16 lanes)
    one accumulator per half of the pair, updated in the same k step

refuse:
    *(half*)(&word)          # address of a register
    shift the high half, store both halves, load them back
```

The refuse lowers to **2 `STK` + 2 `LDK` per extracted half**. The live set can be small and still spill, because the compiler treated the pun as memory. How to tell: stack ops sit between the loads, one pair per half, and the LDS busy-union looks bandwidth-bound. It is not. Fix the cast before shrinking the tile or deepening prefetch.

Rank the kernel by full VF / el/cyc (`stage-model.md`), not by the LDS band. A burst of every load, then a long unpack and compute tail, can post a higher B/cyc and a slower kernel than computing after each load.

A scalar that every lane multiplies (the reduction vector) is not a broadcast. Each thread loads and converts its own copy. The matrix axis coalesces when lanes are 4 B apart (`cce/techniques/op-bursts.md`). Those scalar loads do not become one shared register. A high matrix-load rate is not a broadcast of the scalar.

---

## Refuse as a class

| Idea | Why refuse as headline |
| --- | --- |
| Unequal VF pieces cut to hide an I-cache gap | Each piece is a different program. Split into equal pieces and measure any one (`i-cache-stall.md`) |
| Relayout that does not compile | Record as Limitations / Exploration; do not ship a broken builder |
| Reorder that sinks stores / leaves LDS trickle unchanged | Overlap without shortening the busy band is not a win |
| Copying a microbench barrier convert into a fused kernel | F2F Schedule 4 does not transfer (`op-bursts.md`, stage-model Limitations) |
| Unpacking a packed word by taking its address | Spills each half (`STK`/`LDK`); the LDS band is then not the memory line. Cast the pair (§9) |

## Definition of done

- Base exists as a runnable TileLang body at the stock cell. Serial and Op-matched were tried in that order (or the user's skip is recorded); Serial’s spill-free ceiling is named when it spills.
- Each optional pattern that was run has a short write spelling in the note (cite this file) plus charts/rates per `stage-model.md`.
- Nosync, if used, is called out and correctness still passes.
- No path outside this library is required to re-implement the pattern.

## Where this sits

| File | Role |
| --- | --- |
| `stage-model.md` | Note order, work/line model, which schedules to run, Conclusion tables |
| **this file** | TileLang write/refuse for those schedules |
| `i-cache-stall.md` | All-warp I-cache gap: equal pieces, measure any one piece |
| `cce/techniques/op-bursts.md` / `simd-op-bursts.md` | Pure opcode lines the model uses (cite first; do not re-run a matching cell) |
| `tilelang/examples/contiguous-load.md` | Address shape only (not a stage schedule) |
| `techniques/schedules/INDEX.md` | Rows already entered: SIMD broadcast, fused multiply-add, packed fp16 load; SIMT warp-collective reduce (`warp-reduce-max`) |
