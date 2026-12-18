# msprof `trace.json` Notes

Read this when adjusting the converter for a new trace variant.

## Useful Fields

| Field | Meaning |
| --- | --- |
| `name` | Engine active event name or `MarkStamp<ID>` |
| `ph` | Chrome trace phase. Engine active spans normally use `X`. |
| `pid` | Core lane group, for example `core1.cubecore` or `core1.veccore0` |
| `tid` | Engine or stamp source, for example `MTE2`, `CUBE`, `VECTOR`, `MTE3`, `SCALAR` |
| `ts` | Timestamp in microseconds |
| `dur` | Duration in microseconds for `ph=X` events |

## Known Quirks

- A single active engine event can contain multiple `MarkStamp<ID>` events. Split that active block at the native mark timestamps.
- Some marks can be missing on one physical core. Audit native marks per `(core, tid, stage)` and choose a complete core for the demo plot.
- Independent pipes overlap. Infer logical blocks from each native stamp stream independently, not by mixing all pipe stamps together.
- Scalar stamps should not hard-split data movement lanes.
- Use sampled panels by default. Full traces are usually too dense for human or agent review.
