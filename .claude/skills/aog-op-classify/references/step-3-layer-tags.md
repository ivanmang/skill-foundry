### Step 3 — Layer multiple tags

Tags are NOT mutually exclusive. Layer when multiple apply:
- Softmax op = `softmax + reduction + transcendental`
- Fused rmsnorm+rope+kvcache = `fused + normalization + stateful-cache` (don't add `scatter-gather` if cache-write is plumbing — see anti-pattern below)
- LayerNorm backward = `normalization + reduction + loss-bwd`

If a tag is plumbing (e.g. shape-1 broadcast inside a fused op, indexed write that's a cache-update side-effect), **omit it**. Only tag the op's defining compute character.

#### Plumbing rules (P0aak v3 — concrete cases)

- **KV cache index-write**: tag as `stateful-cache`, NOT additionally `scatter-gather`. The index-write is a side-effect of cache update, not the op's compute character.
- **cos/sin shape-1 expand inside a fused norm/rope op**: NOT `broadcast`. Plumbing inside the fused chain.
- **Pre-sorted indices consumed as input** (e.g. `sorted_edges`, `expert_offsets` from upstream counting-sort): NOT `sort-select`. The kernel reads pre-sorted data; sorting happened elsewhere.
- **Atomic-accumulation non-determinism in backward kernels**: route to `loss-bwd` + query `path a cpu truth atomic-add non-determinism` (Path-A CPU-truth methodology), NOT `reference-ub`. atomic-add order non-determinism is handled by Path-A reference, not by upper-bound matching tolerance.
- **Reshape / transpose / permute as part of layout setup before main compute**: NOT `broadcast`. Only tag `broadcast` when the broadcast/permute IS the op (e.g. `permute` op, `cat` op).

