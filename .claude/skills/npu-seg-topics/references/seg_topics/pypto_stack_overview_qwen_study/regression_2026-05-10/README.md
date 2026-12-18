# pyPTO Qwen3-32B Decode Regression — 2026-05-10

> Fresh end-to-end regression of the latest `hw-native-sys/*` repos for the Qwen3-32B single-layer decode model on the **A5 simulator (Ascend 950)**.

## 1. Scope

End-to-end verify that the latest pyPTO compiler + PTOAS backend can:
1. Compile `qwen3_32b_decode.py` from a clean checkout.
2. Lower all incore kernels through PTOAS into runnable `.so` modules.
3. Execute on the A5 CPU simulator (`a5sim`) and produce numerical results.

## 2. Environment

| Item       | Value |
|------------|-------|
| Server     | `pto-b10` (Ubuntu 24.04 / aarch64, edgexpert-59a6) |
| Workspace  | `~/qwen-regression/` (isolated, no mixing with prior repos) |
| Date       | 2026-05-10 (HKT) |

### Repos pulled (latest `main`)

| Repo | Origin | Head |
|------|--------|------|
| `PTOAS`     | `github.com/hw-native-sys/PTOAS`     | `eeeb1f4` Merge PR #627 (fix-remove-redundant-pipepair) |
| `pypto`     | `github.com/hw-native-sys/pypto`     | `33130a4` refactor(examples): Migrate kernels and simple models to @pl.jit (#1323) |
| `pypto-lib` | `github.com/hw-native-sys/pypto-lib` | `6b2c9f6` feat: DSv4 decode moe_expert per-expert 3D layout (#242) |
| `pto-isa`   | `gitcode.com/cann/pto-isa`           | `1b40ce8` Version 9.0.0 → 9.1.0 |

### Toolchain

| Item | Version |
|------|---------|
| LLVM/MLIR | llvmorg-19.1.7 (`cd708029e`, reused from `~/llvm-workspace/llvm-project/build-shared`) |
| CMake / Ninja | system |
| Python | 3.12.3 (`~/venv`) |
| g++-15 | 15.2.0 (Ubuntu Toolchain PPA, **newly required** for sim kernels) |
| pybind11 | 2.11.1 |

## 3. Build Steps & Findings

### 3.1 PTOAS (LLVM out-of-tree backend)

- CMake `-G Ninja -S . -B build -DLLVM_DIR=… -DMLIR_DIR=… -DMLIR_ENABLE_BINDINGS_PYTHON=ON …`
- `ninja -C build -j8` → 76/76, then `ninja -C build install`.
- Build clean. `ptoas` binary at `build/tools/ptoas/ptoas`.
- ⚠️ `install/` no longer creates `bin/ptoas` automatically; pyPTO runtime expects either `$PTOAS_ROOT/ptoas` or `ptoas` on `PATH`. Fix: symlink `install/ptoas → build/tools/ptoas/ptoas` (or `export PATH=…/build/tools/ptoas:$PATH`).

### 3.2 pypto (frontend, `pip install -e .`)

- scikit-build-core editable install — succeeded after activating `~/venv` (PEP 668 blocks system-wide installs on Ubuntu 24.04).
- `pypto-0.1.0` installed.

### 3.3 simpler runtime (`pypto/runtime`)

- New requirement: `pip install -e ~/qwen-regression/pypto/runtime` to provide the `simpler` package (CANN host-side runtime / task interface).
- Without it, runtime fails at `from simpler.task_interface import …`.

### 3.4 g++-15 dependency (NEW)

- Sim kernel compilation now requires **g++-15**.
- Ubuntu noble does not ship it — installed via `ppa:ubuntu-toolchain-r/test` (`g++-15 15.2.0`).
- Source: `pypto/python/pypto/runtime/toolchain.py` `Gxx15Toolchain`, hard-coded `cxx_path = "g++-15"`.

## 4. Frontend → IR Generation

`PYTHONPATH=. python models/qwen3/32b/qwen3_32b_decode.py -p a5sim`

- Frontend compile time: **0.67 s**
- Pass dumps: **30 stages** (`00_frontend.py` … `29_after_LegalizePTOBufferReuse.py`) — same pipeline shape as April runs.
- Memory reuse warnings: many `No TileType variables found, skipping memory reuse` (info, not blocking).
- Perf hints: many `PH001 TileInnermostDimGranularity` (innermost dim = 4 B vs ≥128 B recommended for A5 L2 cache lines). Listed against decode source lines 247, 248, 259, 260, 284 — candidates for a follow-up tile-shape tune.

## 5. Backend → PTOAS Codegen

| Output | Count |
|--------|-------|
| `.pto` files (incore) | **14** |
| Generated `.cpp` kernels (AIC) | 16 |
| Generated `.cpp` kernels (AIV) | 16 |
| Compiled `.so` (AIC + AIV) | 32 |
| Orchestration `.so` | 1 (`qwen3_decode.so`) |

### Incore set (14 kernels)
```
down_proj_residual    out_proj_residual    post_rmsnorm
qwen3_decode_incore_1   _2   _4   _5   _6   _7   _10   _11   _12
rmsnorm    rope_kv_cache
```

Compared to the late-April baseline (12 incore → 17 incore after the pure-AIC/pure-AIV split), the new build settles at **14 incore .pto files** with **32 split AIC/AIV `.so` modules** — i.e. AIC/AIV split is now the default lowering path.

### Memory usage (selected kernels, after `AllocateMemoryAddr`)

| Kernel | Mat | Right | Acc | Vec |
|--------|-----|-------|-----|-----|
| `down_proj_residual_aic` | 136 / 512 KB (26.6%) | 64 / 64 KB (100%) | 16 / 256 KB | — |
| `down_proj_residual_aiv` | — | — | — | 148 / 248 KB (59.7%) |
| `out_proj_residual_aic`  | 136 / 512 KB (26.6%) | 64 / 64 KB (100%) | 16 / 256 KB | — |
| `out_proj_residual_aiv`  | — | — | — | 148 / 248 KB (59.7%) |
| `post_rmsnorm`           | — | — | — | 33.2 / 248 KB (13.4%) |

`Right` buffer at 100% on both residual AICs — worth flagging in the next perf pass.

## 6. Runtime (A5 sim)

- `[RUN] generate inputs done (10.59 s)` → `[RUN] runtime …`
- Sim launched, AICPU executor reported **PTO2 total submitted tasks = 333**, executed 67 of them in the first orchestration window (`orch_cost ≈ 648 µs`).
- Run completed without raising; this regression so far reaches the runtime path successfully end-to-end. (Final pass/fail summary line and tolerance numbers — to be confirmed; full log: `~/qwen-regression/pypto-lib/build_output/Qwen3Decode_20260510_182032/`.)

## 7. Status vs Prior Known Issues

| Issue | Prior status | Today |
|-------|--------------|-------|
| `pypto_add` correctness (max diff 1.96, tile_a/tile_c address overlap at `0x0`) | Pending workaround (manual `0x8000` patch) | ✅ **FIXED.** Re-ran `tile_add_128` (128×128 fp32, A5 sim) on the fresh build: `max_diff = 0.0`, `ok = True`. No manual patching needed. |
| A5 build crash | Fixed (`-fno-jump-tables`) | ✅ No recurrence — PTOAS builds clean. |
| Incore function count | 12 → 17 (post pure-AIC/pure-AIV split) | Settled at **14 incore** with **32 split AIC/AIV `.so`**; pipeline shape stable (30 passes). |

## 7.1 Profiling — A5 sim swimlane

- Re-ran `pypto_add` with `runtime_profiling=True` → `swimlane_data/l2_perf_records.json`.
- Converted with `python -m simpler_setup.tools.swimlane_converter l2_perf_records.json -o trace.json -k ../kernel_config.py`.
- Single AIV task (core 24): exec **590.93 µs**, latency 596.05 µs, exec/latency 99.14% — scheduler overhead negligible for this kernel.
- ⚠️ **`gen_pipeline_svg.py` (npu_skills/performance) breaks on the new Perfetto-format trace.** New trace uses integer `pid` (1/2/3/4) with metadata-defined views (`AICore View`, `AICPU View`, …); the SVG generator expects msprof-style string pids (`cubecore0`, `veccore0`). Quick fix needed: derive stage rows from `process_name`/`thread_name` metadata events instead of substring-matching `pid`.

## 8. Next Steps

1. ~~Re-run `pypto_add`~~ ✅ done — verified fixed.
2. Patch `gen_pipeline_svg.py` to consume the new Perfetto-style trace (decode `process_name` / `thread_name` metadata events to rebuild stage rows).
3. Run additional model variants (`qwen3_32b_decode_4d`, `qwen3_32b_decode_scope1/2/3`) for full coverage.
4. Address PH001 perf hints: bump tile innermost dim from 4 B → ≥128 B at the flagged sites.
5. Integrate `pto-isa` test suite (replacing the missing `pto-isa-ptoas-st`).

## 9. Artifacts

- Build dir: `~/qwen-regression/pypto-lib/build_output/Qwen3Decode_20260510_182032/`
  - `passes_dump/` — 30 IR snapshots
  - `ptoas/` — 14 `.pto` + paired `.cpp`
  - `kernels/aic/`, `kernels/aiv/` — 32 sim `.so`
  - `orchestration/qwen3_decode.so`
  - `report/memory_after_AllocateMemoryAddr.txt`, `report/perf_hints.log`
- Run log: `/tmp/qwen3_decode.log`
- tmux session: `qwen-reg` on `pto-b10`
