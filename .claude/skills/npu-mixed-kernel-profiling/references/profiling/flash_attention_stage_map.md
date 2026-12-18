# FlashAttention Profiling Stage Map

Use this file only as a concrete example. The profiling workflow is kernel-agnostic; for another mixed kernel, build the same table from its own dataflow and dependency boundaries.

## Stage Order

The default converter stage order for the FA example is:

| Stage index | Stage name | Stamp ID range | Main meaning | Expected engines |
| --- | --- | --- | --- | --- |
| 0 | `qk` | `0..999` | Load Q/K, stage operands, compute QK, drain L0C result | `MTE2`, `MTE1`, `CUBE`, `Fixpipe` |
| 1 | `p` | `1000..1999` | Vector-side probability or softmax-related work | `VECTOR`, `MTE3` |
| 2 | `pv` | `2000..2999` | Load P/V, stage operands, compute PV, drain L0C result | `MTE2`, `MTE1`, `CUBE`, `Fixpipe` |
| 3 | `gu` | `3000..3999` | Vector update / output publish or store stage | `VECTOR`, `MTE3` |

Keep this order in `--stage-names qk,p,pv,gu`; the CSV sorts rows by this configured order.

## Converter Arguments

```bash
--stage-names qk,p,pv,gu \
--stage-engines 'qk:MTE2,MTE1,CUBE,Fixpipe;p:VECTOR,MTE3;pv:MTE2,MTE1,CUBE,Fixpipe;gu:VECTOR,MTE3' \
--engine-stamp-tids 'MTE2:MTE2;MTE1:MTE1;CUBE:CUBE;Fixpipe:Fixpipe;VECTOR:VECTOR;MTE3:MTE3'
```

## FA-Specific Notes

- A first `MTE2` prefetch may load Q/K/V to cache or L2 before the normal tile pipeline. Do not label it as `p0` or `p1` only because vector stamps overlap it.
- `MTE3/gu` may appear only at tail if the kernel stores the final output once at the end. Do not treat that as a missing mark unless the source says every tile should store or publish on `MTE3`.
- For the observed full-stamp trace, `core1` and `core3` had complete native marks for the main cube/data lanes, while `core0` missed an early native data-pipe mark. Always audit cores before choosing the demo core.
