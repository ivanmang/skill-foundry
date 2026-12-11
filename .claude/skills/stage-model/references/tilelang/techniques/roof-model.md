# Roof model

Combine measured per-opcode rates into a bound, and compare a measured kernel against that bound. The method is independent of the formula being studied.

## Idea

A kernel moves input bytes, writes output bytes, and produces results. Each of those has a measured rate from a single-opcode microbenchmark (`tilelang/techniques/single-opcode-rate.md`). The three run together, and the kernel cannot be faster than the slowest of the three. That slowest pipe is the roof.

## Build it

For one tile and one thread count:

```text
load  = input bytes  / input bytes-per-cycle
store = output bytes / output bytes-per-cycle
op    = result count / results-per-cycle
roof  = max(load, store, op)
```

Input bytes, output bytes, and result count come from the formula's data movement. The rates come from the single-opcode sweep at the same thread count.

## Use it

- Identify the binding pipe. If the load is the longest on every row, the kernel is load-bound, and arithmetic tuning will not move it.
- Compare the measured kernel VF against the roof. The gap between them is the overhead the roof does not model: address math, setup, drain, and imperfect overlap.
- Keep the comparison inside one mode and one thread count. A roof built from a 1024-thread sweep is not a bound on a 256-thread launch.

## Caveats

- The roof assumes the single-opcode rates hold when the opcodes run together. Real kernels overlap imperfectly, so the measured VF is usually above the roof.
- The result rate for arithmetic assumes full occupancy. A kernel that cannot keep the lanes full will sit further above the roof.
- Do not invent a roof for a formula whose data movement you have not written down.

## Best-line variant

The roof may also be built from the fastest rate measured for each opcode across Schedules — thread counts, coalescing, packing, bursts — as long as the dtype matches the studied body. State which variant a roof uses: best-line, or a proven ceiling.

The direction is fixed, and it is stated in cycles. The roof is the fast side: the measured VF sits at or above it, and the measured rate sits at or below it.

- **Measured VF above the roof — the normal case.** The gap is what the roof does not model: address math, setup, drain, sync, and imperfect overlap. Against a best-line roof the gap reads as schedule quality, not distance to hardware; against a proven ceiling it reads as distance to hardware.
- **Measured VF below the roof — the roof is misbuilt.** A kernel faster than the combined lines means one line was not pushed hard enough, or that operator's dtype or lane width does not match the studied body. Re-run the burst ladder for the operator the kernel beat; do not record the roof as it stands.

## Source

Pipe lines for LDS, F2F, FFMA, and STS are in `cce/techniques/op-bursts.md`. In an ST study, build the roof from those lines at the **best thread from `Analysis.baseline.md`** (`analyze/st-analysis/spine.md`) and set it in the operation breakdown of `ANALYSIS.md`. Outside an ST study, use the launch thread count you are bounding.
