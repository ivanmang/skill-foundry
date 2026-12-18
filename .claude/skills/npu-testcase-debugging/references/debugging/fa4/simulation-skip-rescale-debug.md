---
name: fa4-debug-rescale-simulation
description: >-
  Debugs FA4 A5 MXFP8 when skip-rescale and rescale interleave across tiles (e.g.
  threshold 8.0 vs 1.5). First compares skip_rescale / ssbuf writes (ssb.wr_log.dump)
  to gen_data.py need_rescale ground truth; then CA logs (rvec_pv.dump delta_max,
  hex-to-float vs golden) and TSUB destination Tile valid shape. Use for ssbuf,
  skip_rescale, conditional rescale, pto_macro_fa_dn_softmax, or FA correctness
  that passes only when one branch dominates.
---

# FA4 correctness: interleaved skip-rescale / rescale (ssbuf first, then CA, then Tile shape)

## When to use this skill

- Cases **pass** if the kernel **always** enters **skip-rescale** in the middle of the tile sequence, but **fail** when **skip-rescale and rescale interleave** (e.g. threshold **8.0 → 1.5** so `|global_max - local_max|` crosses the threshold on some tiles only).
- FA4 softmax compares **local max** vs **running global max**; if the difference is **below** threshold, the implementation **skips** the rescale path. That decision must be written consistently to **ssbuf** as the **skip_rescale** signal consumed by later stages (e.g. cube PV / GU). Wrong signal → wrong accumulators when branches **mix**.

## FA4 logic (reference)

1. Compute whether rescale is needed from **max delta** vs **threshold**.
2. Update **`skip_rescale`** (or equivalent skip status) to **ssbuf** so other cores / stages see the same branch.
3. If **`skip_rescale` is wrong** for any tile, correctness fails under **interleaving**; a single dominant branch can hide the bug.

## Debug workflow — order matters

### Step 1: Ground truth from `gen_data.py` (`need_rescale`)

- Open `kernels/manual/a5/flash_atten_mxfp8/scripts/gen_data.py`. For conditional rescale, golden builds **`needs_rescale`** (and **`rescale_triggered`** / per-vec decisions) from the same threshold rule as the kernel should use (`vec_max_delta >= rescale_threshold`, expanded to rows; see comments around `needs_rescale`, `rescale_triggered`, `curr_skip_per_vec = ~needs_rescale_per_vec`).
- If **`DEBUG`** and conditional rescale are on, **`rescale_events.bin`** may be emitted — use it as a compact per-tile / per-vec reference when present.

**Agent task**: Know the **expected skip/rescale pattern per tile and vec core** from Python before trusting hardware.

### Step 2: Compare **ssbuf** hardware log to golden (`ssb.wr_log.dump`)

- Inspect **`ssb.wr_log.dump`** (SSBUF write log from CA simulation) for the **`skip_rescale` / skip-status** writes that should mirror the golden **`need_rescale`** (and vec pairing: two vec subblocks vs `needs_rescale` row ranges).
- If **ssbuf sequence does not match** the **`need_rescale`-derived expectation** (invert/sign convention as in `gen_data.py`: kernel “skip” vs “needs rescale”), the branch machinery is wrong — **stop** and debug **why** the wrong bit was written, not only final `o.bin`.

This is the **first** hardware check: wrong ssbuf **proves** downstream PV/GU will diverge under interleaving.

### Step 3: CA vec dump — **`delta_max`** in `core0.veccore0.rvec_pv.dump`

- If ssbuf is wrong (or to find root cause), open **`core0.veccore0.rvec_pv.dump`** and locate the UB region for **`delta_max`** (difference used before threshold compare), mapping addresses from **`pto_macro_fa_dn_softmax.hpp`** and **`fa_performance_dn_kernel.cpp`** (`TSUB`, `delta`, `threshold`, `write_skip_status_slot`, etc.).
- Convert **hexadecimal** words to **float** (**float32**, 4-byte **little-endian**, unless the tile is another dtype).
- Recompute the same quantity from golden tensors / **`gen_data.py`** formulas for the **same tile, row slice, and vec subblock** (`Cube_S0 / VEC_CORES`).

If **`delta_max` in dump ≠ golden**, the bug is **before** the threshold write to ssbuf.

### Step 4: Isolate **`TSUB`** and **`Tile` valid shape**

- Wrong **`delta_max`** often traces to **`TSUB`** (tile subtract) when the **`Tile<...>`** template **Rows / Cols / layout** — especially the **destination** tile — do not match the **valid** logical shape of the data.
- **Wrong destination shape** → **wrong element mask / predicate behavior** for the subtract → **wrong delta** → **wrong rescale decision** → **wrong `skip_rescale` in ssbuf** → case fails under interleaving.

**Fix**: Align **`Tile`** struct parameters with true layout; be **careful with valid shape** on **all** operands and the **destination**; use a dedicated small scratch tile if needed.

### Step 5: Re-verify end-to-end

1. **`delta_max`** dump matches golden for representative interleaved tiles.
2. **`ssb.wr_log.dump`** matches **`need_rescale`** / **`rescale_events.bin`** expectations.
3. Full FA case passes.

Do **not** only change the threshold to force one branch; that hides **`delta_max` / Tile** bugs.

## Code locations (pto-isa)

| Area | Path |
|------|------|
| Softmax, delta, threshold, ssbuf skip write | `kernels/manual/a5/flash_atten_mxfp8/pto_macro_fa_dn_softmax.hpp` |
| Vec pipeline, `compute_p`, UB tiles | `kernels/manual/a5/flash_atten_mxfp8/fa_performance_dn_kernel.cpp` |
| Tile subtract | `include/pto/npu/a5/TSub.hpp`, `include/pto/npu/a5/TBinOp.hpp` |
| Golden `need_rescale`, threshold | `kernels/manual/a5/flash_atten_mxfp8/scripts/gen_data.py` (`RESCALE_THRESHOLD`, `needs_rescale`, `rescale_triggered`) |

## Related docs in-repo

- `kernels/manual/a5/flash_atten_mxfp8/doc/AGENT_DEBUG_FA4_RESCALE_DELTA_MAX.md`
- `kernels/manual/a5/flash_atten_mxfp8/doc/AGENT_DEBUG_FA4_SIMULATION.md`

## Checklist

1. Extract **expected** branch pattern from **`gen_data.py`** (`need_rescale` / per-vec / `rescale_events.bin` if present).
2. Compare **`ssb.wr_log.dump`** to that expectation (**first** hardware check).
3. If wrong: **`rvec_pv.dump`** → **`delta_max`**, **hex → float**, vs golden recomputation.
4. Wrong delta → **`TSUB`** + **`Tile<...>` valid shape** (especially **destination**).
5. Re-check ssbuf log, then full test.

## Pitfalls

- Mixing up **skip** vs **needs_rescale** (often **logical inverse** per vec); align with `gen_data.py` comments.
- Comparing CA values without matching **tile index**, **row**, and **vec subblock**.
- Reading **fp8** as **float32** without conversion where applicable.
- Ignoring **`Tile`** **Rows/Cols** — invalid shape is a common root cause for wrong **`TSUB`** and thus wrong **ssbuf**.
