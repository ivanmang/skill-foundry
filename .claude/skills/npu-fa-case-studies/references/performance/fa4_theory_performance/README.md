# FA4 theory performance

Upper-bound and theory estimates for Flash Attention 4 (FA4) on Ascend A5, aligned with `fa_performance_dn_kernel` **FIFO_MODE** (0/1/2) and a simple pipeline scheduler. Outputs are **not** cycle-accurate.

## Folder structure

| Path | Purpose |
|------|---------|
| [scripts/theory_estimate.py](scripts/theory_estimate.py) | CLI: single-point cycles, utilization, `--plot_timeline`, mode / skip-rescale / utilization comparison plots (writes PNGs next to the script unless paths are changed). |
| [doc/](doc/) | Slide deck and exported figures (timelines, mode comparison, skip-rescale, utilization), when present in your checkout. |
| [SKILL.md](SKILL.md) | Cursor agent skill: when to use this pack, AIC/AIV scheduling assumptions, FIFO_MODE table, command templates. |
| [reference.md](reference.md) | FLOPs, FIFO_MODE flags vs kernel, S1 tiling, fp8 vs fp16 byte / roofline notes. |

Generated artifacts (typical): `timeline.png`, `mode_comparison.png`, `mode_utilization_comparison.png`, `skip_rescale_comparison.png` under `scripts/` when you run the matching flags.

## Quick start

```bash
cd /path/to/npu_skills/performance/fa4_theory_performance
python3 scripts/theory_estimate.py --help
python3 scripts/theory_estimate.py --h 128 --s0 128 --s1 512 --mode 1
python3 scripts/theory_estimate.py --h 128 --s0 128 --s1 512 --mode 1 --compare_modes_utilization
python3 scripts/theory_estimate.py --h 128 --s0 128 --s1 512 --mode 1  --compare_skip_rescale
python3 scripts/theory_estimate.py --h 128 --s0 128 --s1 512 --mode 1 --plot_timeline
```

The script currently assumes a **single-core, S0=128** theory scope for the main path (see assertion in `main()`); keep that in mind when varying `--s0` or `--cores`.

## Conclusions from the theory slide deck (when packaged under `doc/`)

Summary of the narrative in the deck (slide text extracted from the packaged report):

1. **Data paths (FIFO_MODE)**  
   - **Mode 0:** all-GM path for QK / P / PV intermediates.  
   - **Mode 1:** L0C→UB and UB→L1 (TMOV-style) for the stages that avoid GM in the kernel model.  
   - **Mode 2:** QK and PV use L0C→UB; **P still uses GM** (UB→GM→L1).  
   - **Skip rescale:** when enabled, PV can stay in L0C and **compute_gu** can be skipped; control involves vec cores and SS buffer / L0C bookkeeping (e.g. pending tile state).

2. **Vector / softmax side**  
   VF fusion (TSoftmax + TQuant + TMOV) is broken down into rough cycle budgets (on the order of **~700–800** cycles for the fused softmax path in the theory notes, with substages for LD/ST vs EXU and TQUANT stages). Treat these as **order-of-magnitude** building blocks, not measured latencies.

3. **Bound type**  
   The deck states this FA4 configuration is **MTE2-bound**: further vector micro-optimizations (e.g. keeping fused softmax under ~800 cycles) **do not** materially raise **cube utilization** in this model; the same qualitative conclusion is claimed to align with **CA model** real tests.

   ![Mode 0 timeline](doc/timeline_mode0.png)

4. **Utilization across modes**  
   **Mode 1** shows the **best cube utilization**. Raising **S1** after 8192 does not fix utilization in the theory picture because the pipeline remains **MTE2-limited**—the cube is often idle while memory catches up.

   ![Utilization](doc/utilization_comparison.png)

5. **Total cycles across modes**  
   **Mode 1** is best in **theory** and matches the **preferred real implementation on A5**; the team focuses **Mode 1** optimization.

   ![Mode Comparison](doc/mode_comparison.png)

6. **Theory vs “current status” (example table, S1=512)**  
   The deck compares theory vs a “current status” column : **MTE2 time is longer than compute time**.

| S1=512      | theory      | current status  |
| ----------- | ----------- | --------------  |
| mode 0      | 23589       |  52463          |
| mode 1      | 10668       |  13549          |
| mode 2      | 14594       |  17907          |

7. **Skip rescale**  
   With a random skip mask (`np.random` in the script), enabling skip-rescale logic yields on the order of **~10%** gain in mode 0, but not much improvement in modes 1 and 2. In modes 1 and 2, the reduced P-stage work is often not enough to change total cycles because the GU stage remains dominant.

   Key reasons:
   - Each stage is modeled as **load → compute → store**.
   - GU uses **MTE3 for UB→GM stores**, and MTE3 is shared hardware across tiles. That means GU stores are serialized and cannot overlap tile-to-tile.
   - In the theory pipeline, the final wall-clock time is often driven by `gu_end`, so shortening P compute alone does not free the shared GU store resource sooner.
   - CUBE compute can still overlap with vector execution if there is no VEC conflict, but if GU store serialization remains the critical path, skip-rescale has limited effect.

   ![Skip-rescale Comparison](doc/skip_rescale_comparison.png)

## Suggestion for FA4 improvement

1. **Larger Cube Tiling and make full use of vsstb**
2. **Pipeline Scheduling**
3. **Alternate dtype / utilization (e.g. fp16 instead of mxfp8)**
4. **When use multi-core, bw can be bigger because of l2 hit**

## See also

- Kernel source (paths vary by checkout): `fa_performance_dn_kernel.cpp` — `FIFO_MODE`, `UF_ENABLE`.  
- Architecture context: `npu_skills/architecture/a5-core.md` (from SKILL cross-links).
