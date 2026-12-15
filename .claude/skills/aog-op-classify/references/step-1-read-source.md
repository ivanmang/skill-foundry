### Step 1 — Read source files

Glob and Read these (in priority order):
1. `<workspace>/kernel/*.h` — AscendC kernel header (highest signal: explicit `AscendC::*` / `Tanh(` / `Mul(` primitive calls + comments)
2. `<workspace>/kernel/*.cpp` — AscendC kernel main (entry + dispatch)
3. `<workspace>/model.py` — PyTorch reference (signature + call graph)
4. `<workspace>/model_new_ascendc.py` — AscendC ref if Python-driven path
5. `<workspace>/analysis.md` — prior worker's analysis (secondary, may bias — read last)
6. `<workspace>/spec.py` — multirank op spec (port_a3_to_a5 multirank extension). The workspace's model.py EXISTS but is an O2.5-generated thin shell importing the spec's `expected` — the algorithm semantics (inputs, shard, expected, cases) live in the spec; read it for classification signal.

#### Migration / backward workspace layout (P0aak v3)

The two supported workflows may stage source outside a generated `kernel/` directory:

- **No `kernel/` subdir** — kernel files (`*_kernel.h`, `*_kernels.cpp`, `*_simd.h` etc.) sit flat in the workspace dir. Treat the workspace dir itself as the kernel dir; glob `<workspace>/*.h` and `<workspace>/*.cpp`.
- **No `model.py`** — read the staged source-architecture AscendC code and its operator-host metadata. If the caller provides `<workspace>/REFERENCE_PATH`, restrict it to the source operator tree.
- **No `analysis.md`** is fine; skip silently.
- **Project root inference**: walk up `<workspace>/../` until a dir with `docs/`, `src/`, or `tests/` siblings is found; that's the project root for sibling-tree references.

If the workspace fits neither migration nor backward-generation shape (for example, a truly bare directory), classify from whatever source files exist and emit a `layout_note` in the rationale field describing what was found and what was missing.

**File size sampling for fused / large kernels**: if any single file exceeds 50 KB, read `head 30 KB + grep results for primitive-call regex (AscendC::|Tanh\(|Sigmoid\(|Erf\(|Reduce|Cast<|DataCopy|cos\b|sin\b|softmax|atomic|cooperative_groups|__shfl) + tail 10 KB`. Cap total concatenated text at 200 KB.

#### Multi-implementation workspaces (P0aak v3)

Workspaces sometimes contain multiple kernel implementation strategies for the SAME op (e.g. sparse_gather has SIMT-scalar + SIMT-vec4 + SIMT-persistent + SIMD-pingpong + SIMD-expert-major + SIMD/SIMT-hybrid in one workspace). Treat them as ONE op for classification — the op-class character is union-of-all-implementations, not per-file. The `source_signatures_observed` field can cite per-file evidence; tags are aggregated.

**`source_sha256` (the output cache key) MUST come from the engine — never
compute it yourself.** Run:

```bash
PYTHONPATH=src/scripts python3 -m orchestrator --classify-sha <workspace_path>
```

(Your cwd IS the engine root; if it is not, cd to the engine root first and
use `PYTHONPATH=<engine_root>/src/scripts`.) The reading list above (which
includes `architecture.md`, `spec.py`, etc.) is NOT the hash manifest —
the hash contract (file set, per-file 200KB truncation, `b"\n".join`) is
defined solely by that command's output. A self-computed sha inevitably
disagrees with the engine's `_read_cached` check, and your classification
is then clobbered as "not produced" (observed on moe_fused_a8w8, 2026-08-21).

