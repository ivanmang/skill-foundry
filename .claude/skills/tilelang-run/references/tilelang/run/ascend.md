# Run a TileLang case on Ascend

The generic procedure for compiling, launching, and reading a TileLang kernel on Ascend hardware or its simulator. Compile and launch are the same for SIMT and SIMD; only the VF opcode and the issue opcodes differ. This file holds the mechanism, not machine paths. Read the formula's `analyze.md` for what the counters mean for that formula.

## Pieces

Three environment pieces are needed. Their locations are machine-specific and are not written here.

- **CANN** — the Ascend toolkit. Provides the compiler toolchain and `libascendcl.so`.
- **Simulator library** — the camodel runtime used when running under the simulator rather than on a device.
- **npusim** — the recorder that wraps a launch and writes the instruction trace.

## Compile

Compile the TileLang function to a loadable object. This step is identical for SIMT and SIMD; the mode is chosen inside the TileLang source (`T.SimtVF` versus `T.SimdVF`), not by a compile flag.

```text
compiled = tilelang.compile(
    build(...),
    target="ascend",
    out_idx=-1,
    execution_backend="cython",
    compile_flags=[...],
    pass_configs={"tl.disable_data_race_check": True},
)
kernel.cpp  = compiled.get_kernel_source()
kernel.so   = compiled.adapter.libpath
```

`target="ascend"` and `execution_backend="cython"` are the Ascend backend. When ask-first named PTO for this mode, pass that backend's `target` and `execution_backend` instead. The library those calls load is built by `tilelang/run/build.md`. The kernel source is written next to the object for inspection.

Optional: add `"tl.disable_thread_storage_sync": True` to `pass_configs` to drop compiler-inserted `asc_syncthreads` from the thread-storage-sync pass. **Opt-in only** when every shared-buffer write in the VF is thread-private (no cross-thread UB cells). Re-check `PASS` after enabling. When and why: `tilelang/techniques/schedule-patterns.md` §8.

## Launch

Load the runtime and run the object. Under the simulator, point `TL_CAMODEL_LIB` at the simulator library directory and preload the camodel runtime before loading `libascendcl.so`.

```text
sim = os.environ["TL_CAMODEL_LIB"]
ctypes.CDLL(os.path.join(sim, "libruntime_camodel.so"), mode=ctypes.RTLD_GLOBAL)
lib = ctypes.CDLL("libascendcl.so")
# aclInit, aclrtSetDevice, allocate, copy in, run, copy out
```

Wrap the launch in `npusim record` so the instruction trace is written:

```text
npusim record -s <soc> -g -n 0 "<the launch command>"
```

Run one launch at a time. After a PASS the recorder can return a non-zero teardown status; that is not a failure of the kernel.

### Reference harness

The ctypes surface above is assembled anew every study. Build it as one harness file copied into the case work directory — machine paths at the top, everything below them generic — rather than scattered snippets. The tested shape, as a skeleton to copy and fill in:

```python
# harness.py — machine paths sit in the first lines; a copied harness edits
# those and nothing else.
CANN = "<cann-root>"                                   # from the ask-first answers
SIM  = f"{CANN}/tools/simulator/<soc-simulator>/lib"

def _prepare_process_env():
    # Assemble the environment, then re-exec the same interpreter over the
    # same argv once, so the camodel runtime is visible to every later dlopen:
    #   LD_LIBRARY_PATH  = SIM + CANN/lib64 + CANN/devlib + (keep the rest,
    #                      but drop any /runtime/lib64 stub entry and driver paths)
    #   TL_CAMODEL_LIB   = SIM
    #   ASCEND_HOME_PATH / ASCEND_TOOLKIT_HOME / ASCEND_OPP_PATH /
    #   ASCEND_AICPU_PATH / TOOLCHAIN_HOME = CANN
    #   PATH  += the venv bin, CANN/bin, CANN/tools/ccec_compiler/bin
    #   PYTHONPATH += CANN/python/site-packages   (the recorder's decoder needs
    #                      cannsim importable — but keep that directory OUT of
    #                      sys.path for the TileLang import itself)
    #   TILELANG_DISABLE_CACHE=1; a CAMODEL_READY guard makes the re-exec run once

def _load_acl():
    # ctypes.CDLL(SIM/libruntime_camodel.so, RTLD_GLOBAL), then libascendcl.so;
    # declare argtypes for aclInit, aclFinalize, aclrtSetDevice/ResetDevice,
    # aclrtCreateStream/DestroyStream, aclrtMalloc/Free, aclrtMemcpy,
    # aclrtSynchronizeStream; check every return code (rc != 0 -> raise naming
    # the call) — a silent ACL error surfaces later as a wrong output

def compile_prim(prim, tag, target="ascend"):
    # aclInit + aclrtSetDevice(0); tilelang.compile(prim, target=..., out_idx=-1,
    # execution_backend="cython" (or "pto"), pass_configs={"tl.disable_data_race_check": True});
    # copy adapter.libpath -> <out>/<tag>/kernel.so, write get_kernel_source() ->
    # kernel.cpp; aclrtResetDevice + aclFinalize in a finally

def check_tilelang(prim, inputs, golden, *, run_dir, tag, atol, rtol):
    # compile as above; aclrtCreateStream; aclrtMalloc each contiguous input plus
    # one zeroed output; aclrtMemcpy H2D; call the compiled adapter's lib with
    # (device pointers..., stream); aclrtSynchronizeStream; D2H the output;
    # free pointers and tear down ACL in a finally. np.allclose against golden:
    # print "PASS <tag> max_abs=<diff>" — or raise SystemExit("FAIL ...").
    # Nothing downstream reads a run that did not print PASS.

def check_ptodsl(kernel, inputs, golden, *, run_dir, tag):
    # the same launch/compare shape for a @pto.jit kernel: kernel.compile(),
    # write kernel.mlir when the object offers mlir_text, launch as
    # compiled[grid, stream](out_ptr, *in_ptrs), then the same PASS/FAIL gate

def copy_kept_logs(search_root, logs_dir):
    # rglob the recorder output for the three kept names; a chip0_instr.bin is
    # stored as instr.bin; copy2 into logs_dir and return the copied names
```

`compile_prim` / `check_tilelang` / `check_ptodsl` / `copy_kept_logs` are the four calls every study uses; the log sweep of the next section is `copy_kept_logs` run in the same script as the launch.

## Keep the logs

The recorder writes dumps for every core and subcore; the study reads only veccore0 (`core == 0`, `sub == 1`). After each launch, copy three files from the recorder's output into that run's `logs/`, next to the binary (`spine.md` appendix):

```text
core0.veccore0.instr_popped_log.dump   # start ticks
core0.veccore0.instr_log.dump          # completion ticks
instr.bin                              # both flags; the chart tool reads this
```

### The log sweep

Copy the files with the recorded launch, in the same script, so a run without its logs is visible at once — not as a later manual pass. Pattern (from the reference harness):

```bash
python3 - "$RUN" <<'PY'
import sys
from pathlib import Path
import harness                      # the copied case harness
run = Path(sys.argv[1])
copied = harness.copy_kept_logs(run / "npusim", run / "logs")
missing = [n for n in ("core0.veccore0.instr_popped_log.dump",
                       "core0.veccore0.instr_log.dump")
           if n not in copied]
if missing:
    raise SystemExit(f"missing {missing}")
PY
```

Everything else the recorder wrote is the working area — disposable once `logs/` holds the three files. Deleting it is the user's call, never automatic. A multi-launch run keeps one `logs/` per launch: `logs-vf0/`, `logs-vf1/`, …

## Read the counters

Counters come from veccore0 (`core == 0`, `sub == 1`). The recorder writes two dumps per core: `*.instr_popped_log.dump` holds each instruction's **start** (issue) tick, `*.instr_log.dump` holds its **completion** tick. Pair each instruction by PC and ID across the two. `is_popped == 1` is the start tick and `0` is the completion tick.

- **VF** — `completion − start + 1` (both ticks): `VF` on SIMD, `VF_SIMT` on SIMT. That opcode is the only counter that changes name between modes.
- **el/cyc** — N/VF.
- **Issue counts** — the opcodes the body issues. SIMT uses `SIMT_LDS`, `REDUX`, `BAR`, `LDK`, `STK`. SIMD uses the `RV_*` vector opcodes. The pairing and the VF window are read the same way for both.

The pairing and busy-cycle accounting for one opcode are computed by `tools/op-busy-cycles.py`; it takes the popped log and the instruction log and refuses to run on one alone. Instr IPC and Warp IPC figures are drawn with `tools/instr-ipc-plot.py` (`visualization/instr-ipc.md`). Run the copied tools from the case work directory, never in place under the library (`tools/README.md`, "Run a copy, never the shelf").

## npusim note

The simulator maps a SoC name to a specific package revision. Check the local mapping before quoting a SoC name in a note.
