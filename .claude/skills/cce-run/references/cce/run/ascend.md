# Run a CCE body on Ascend

How to compile, launch, record, and decode a hand-written CCE body on Ascend hardware or its simulator. This file holds the mechanism and the recipe. It does not hold machine paths: replace `<cann-set_env.sh>`, `<tilelang-repo>`, `<python>`, and `<plot-python>` with the values for the machine.

A CCE body is a `.asc` compiled with `bisheng` from the CANN toolkit, not with `tilelang.compile`. The `.asc` suffix is what makes `bisheng` treat the file as CCE. One shared library holds the device kernel and the host `call`.

## Environment

Source the CANN environment so `bisheng` and the headers resolve.

```bash
source <cann-set_env.sh>
```

The simulator library is not on the default library path. `launch.py` loads it through `TL_CAMODEL_LIB`. Point it at the simulator tree for the target, and prepend it to the library path.

```bash
SIM_LIB="${ASCEND_HOME_PATH}/tools/simulator/<soc-simulator>/lib"
export TL_CAMODEL_LIB="${SIM_LIB}"
export LD_LIBRARY_PATH="${SIM_LIB}:${ASCEND_HOME_PATH}/runtime/lib64/stub:${ASCEND_HOME_PATH}/lib64${LD_LIBRARY_PATH:+:${LD_LIBRARY_PATH}}"
```

The record command uses `-s Ascend950`. The stub can report a different soc revision than the simulator tree; `TL_CAMODEL_LIB` stays on the tree that contains `libruntime_camodel.so`.

Use the TileLang python for the launch and the decode. Charts need `node` (`visualization/instr-ipc.md`).

## Compile

Compile the `.asc` into one shared library. The example body is the GEMV hand-written kernel; substitute its name.

```bash
cd <the .asc directory>

bisheng -O2 -fPIC -std=c++20 -shared --npu-arch=dav-3510 \
  -I <tilelang-repo>/src \
  -Wl,--no-mmap-output-file \
  body.asc -o body.so
```

| Flag | Role |
|---|---|
| `-O2` | Same optimization level as the TileLang Ascend object compile |
| `-fPIC -shared` | Host `.so` with `init`, `call`, and `get_last_error` |
| `-std=c++20` | Matches the TileLang bisheng wrapper |
| `--npu-arch=dav-3510` | Ascend 950 vector arch. This is the flag `bisheng` takes. It is not `--cce-aicore-arch=dav-c310-vec` |
| `-I <tilelang-repo>/src` | `tl_templates/ascend/common.h` and `debug.h` |
| `-Wl,--no-mmap-output-file` | Avoids an mmap write of the `.so` on some filesystems |

The headers pulled in by `common.h` (`acl/acl.h`, `simt_api/asc_simt.h`) resolve from the CANN tree after `set_env.sh`. No extra `-I` is required for those.

The compile can print warnings of `'cce_global' attribute ignored` for the `__gm__` casts inside `call()`. The `.so` is still produced.

Do not set `CPLUS_INCLUDE_PATH` to the gcc headers for this compile. That variable is for TileLang kernel builds that mix the bisheng device compile with the host gcc, and it breaks a normal host compile.

## Record

Wrap the launch in `npusim record`, one launch at a time.

```bash
npusim record -s Ascend950 -o ./npusim -g -n 0 \
  "<python> launch.py ./body.so 4096 32"
```

The launcher builds the inputs with a fixed seed, computes the fp32 reference, and prints `PASS maxabs=<value>`. `-n 0` turns on core 0 logs. `-g` writes the report when the simulation ends.

`npusim record` returns after the child exits. A later teardown message is not a failed kernel. Trust the `PASS` line. Each run writes a timestamped directory; decode the newest `instr.bin` under it.

## Keep the logs

The recorder writes dumps for every core and subcore; the study reads only veccore0 (`core == 0`, `sub == 1`). After the run, copy three files from the newest timestamped directory into the run's `logs/` next to the `.so`:

```bash
NEW=$(ls -t ./npusim | head -1)
mkdir -p ./logs
cp ./npusim/$NEW/core0.veccore0.instr_popped_log.dump ./logs/
cp ./npusim/$NEW/core0.veccore0.instr_log.dump ./logs/
cp ./npusim/$NEW/instr.bin ./logs/
```

Everything else under `npusim/` is the working area. It is disposable once `logs/` holds the three files; deleting it is the user's call, never automatic. For an I-cache split, keep one `logs/` per launch: `logs-vf0/`, `logs-vf1/`, … and name the index in the note.

## Decode

The VF, el/cyc, mac/cyc, IPC, and spill counts of one recorded launch are read with the copy of `tools/instr-ipc/trace.py` in the case work directory. It finds the CANN decoder itself (`CANN_PYTHON`, `ASCEND_TOOLKIT_HOME`, or `ASCEND_HOME`), reads veccore0 (`core == 0`, `sub == 1`), and pairs the two window markers (`VF_SIMT` on SIMT, `VF` on SIMD):

```python
from trace import vf_spans, veccore_rows
from pathlib import Path
rows = veccore_rows(Path("./logs/instr.bin"))
spans = vf_spans(rows, "VF_SIMT")     # [(start, completion)] per launch, both ticks inclusive
vf = spans[0]; print("VF", vf[1] - vf[0] + 1)
```

For one opcode's busy cycles, `tools/op-busy-cycles.py` pairs the popped log (starts) with the instruction log (completions) and reports the span, the busy union, and the per-instruction active times — both end ticks included, overlap counted once. Run the copy in the case work directory, never the shelf file (`tools/README.md`, "Run a copy, never the shelf"):

```bash
<python> ./tools/op-busy-cycles.py SIMT_LDS ./logs/core0.veccore0.instr_popped_log.dump ./logs/core0.veccore0.instr_log.dump
```

VF is `completion − start + 1` for `VF_SIMT` (both ticks). One launch: that window. An I-cache split into equal pieces: any one piece (`tilelang/techniques/i-cache-stall.md`); whole-body cycles are that window times the piece count. A tile split into slabs: the sum of those launches (`analyze/st-analysis/spine.md` §4). el/cyc is output elements, `N / VF`. mac/cyc is products, `N × K / VF`.

### Reference record loop

Compile → record → PASS-gate → log triage, driven by one script per study rather than typed per cell. The tested shape is one bash script taking `name asc threads src_bytes dst_bytes` — machine paths at the top, a copied script edits those and nothing else:

```bash
# record_one.sh — one command per cell of a rate sweep
CANN="<cann-root>";  SIM="$CANN/tools/simulator/<soc-simulator>/lib"
PY="<venv-python>";  RUN="<case-run-dir>";  NAME="$1"

# environment: the same block the TileLang shelf's Reference harness assembles
export ASCEND_HOME_PATH="$CANN"  ASCEND_TOOLKIT_HOME="$CANN"  ASCEND_OPP_PATH="$CANN/opp"
export ASCEND_AICPU_PATH="$CANN" TOOLCHAIN_HOME="$CANN/toolkit"
export TL_CAMODEL_LIB="$SIM"     TILELANG_DISABLE_CACHE=1     SV_CAMODEL_READY=1
LD=$(printf '%s\n' "${LD_LIBRARY_PATH:-}" | tr ':' '\n' \
     | grep -v -E '/runtime/lib64$|/Ascend/driver/' | paste -sd: - || true)
export LD_LIBRARY_PATH="$SIM:$CANN/lib64:$CANN/devlib${LD:+:$LD}"
export PATH="$(dirname "$PY"):$CANN/bin:$CANN/tools/ccec_compiler/bin:$PATH"
export CAMODEL_LOG_PATH="$RUN/npusim" CORE_LOG_PATH="$RUN/npusim"

# compile: bisheng, thread count via -DSIMT_THREADS (see Compile above)
bisheng -O2 -fPIC -std=c++20 --npu-arch=dav-3510 -DSIMT_THREADS=<threads> \
  -I <tilelang-repo>/src -Wl,--no-mmap-output-file "$2" -o "$RUN/body.so" || exit 1

mkdir -p "$RUN/npusim" "$RUN/logs"
set +e
( cd "$RUN/npusim" && \
  npusim record -s <soc> -n 0 -o "$RUN/npusim" \
    "$PY <launcher>.py $RUN/body.so <src_bytes> <dst_bytes>" ) >"$RUN/record.log" 2>&1
set -e
grep -q "PASS " "$RUN/record.log" || { echo "FAIL $NAME" >&2; tail -n 30 "$RUN/record.log" >&2; exit 1; }
# keep the three dumps: the Keep-the-logs sweep above, in this same invocation
```

The launcher it records is a ~60-line ctypes program: load the `.so`, `init()`, allocate, H2D, `call(dst, src, stream)`, sync, D2H, free in a `finally`, print `PASS`. Its tested shape (the ACL surface is `_load_acl` from the Reference harness skeleton in `tilelang/run/ascend.md`):

```python
# launcher.py <body.so> <src_bytes> <dst_bytes> — runs under the recorder
acl = harness._load_acl()
acl.aclInit(None); acl.aclrtSetDevice(0)
lib = ctypes.CDLL(so, mode=ctypes.RTLD_GLOBAL)
lib.get_last_error.restype = ctypes.c_char_p
lib.init()                                   # rc != 0 -> raise with get_last_error()
src = <seeded random payload, reshaped to src_bytes as uint8>
dst = np.zeros(dst_bytes, dtype=np.uint8)
lib.call.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]  # dst, src, stream
# finally-guarded launch:
#   CreateStream -> Malloc src/dst -> Memcpy H2D src ->
#   rc = lib.call(dst_ptr, src_ptr, stream)   (rc != 0 -> get_last_error(), raise)
#   -> SynchronizeStream -> Memcpy D2H dst ->
#   Free src/dst -> DestroyStream -> ResetDevice + Finalize
print(f"PASS {Path(so).name} src={src_n} dst={dst_n}")   # the gate greps this line
```

## Charts

Draw Instr IPC and Warp IPC with `visualization/instr-ipc.md` (`tools/instr-ipc-plot.py`), reading the kept `instr.bin` from `logs/`. Run the tool from the copy in the case work directory, never in place under the library (`tools/README.md`, "Run a copy, never the shelf"). It needs `node` and a one-time `npm install` in the copied `tools/instr-ipc/`. For a VF body pass `--pipes RVEC`. Omit an opcode only when the note says so (`--omit`): the row is hidden, and the issue stays in the module IPC line.

## Sync that the source depends on

A staged body copies `A` for a slab into the buffer, then signals and waits on the copy before calling the VF. The measured GEMV body uses `asc_sync_notify(PIPE_MTE2, PIPE_V, ev)` and `asc_sync_wait` on that event, and only then calls the VF. A later slab also waits before reusing the buffer, and the store to GM waits on its own pipe event. A run that skipped the first wait left the first slab wrong. The sync is part of the body, not an optimization.
