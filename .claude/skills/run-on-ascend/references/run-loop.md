# Shared Ascend run loop

The mechanism both run backends (`skill:cce-run`, `skill:tilelang-run`) share.
Machine paths are written as `<placeholders>`; fill them for the machine. The
backend-specific parts — the compile step and the VF opcode naming — live in the
specializations, not here.

## Environment

Source the CANN environment so the compiler toolchain and headers resolve.

```bash
source <cann-set_env.sh>
```

The simulator library is not on the default library path. Point `TL_CAMODEL_LIB`
at the simulator tree for the target and prepend it to the library path, then
preload the camodel runtime **before** `libascendcl.so`:

```bash
SIM="${ASCEND_HOME_PATH}/tools/simulator/<soc-simulator>/lib"
export TL_CAMODEL_LIB="${SIM}"
export LD_LIBRARY_PATH="${SIM}:${ASCEND_HOME_PATH}/lib64:${ASCEND_HOME_PATH}/devlib${LD_LIBRARY_PATH:+:${LD_LIBRARY_PATH}}"
```

Drop any `/runtime/lib64` stub entry and driver paths from `LD_LIBRARY_PATH`
(the stub can report a different soc revision than the simulator tree). The
TileLang python runs both the launch and the decode; charts additionally need
`node`.

## Launch

Wrap one launch at a time in the recorder:

```bash
npusim record -s <soc> -g -n 0 "<launch command>"
```

- `-n 0` turns on core-0 logs; `-g` writes the report when the simulation ends.
- `npusim record` returns after the child exits. A non-zero teardown status
  **after** the `PASS` line is not a failed kernel — trust the `PASS` line.
- Each run writes a timestamped directory; decode the newest `instr.bin` under it.

## Keep the logs

The recorder writes dumps for every core and subcore; the study reads only
veccore0 (`core == 0`, `sub == 1`). After each launch, copy three files from the
newest timestamped directory into the run's `logs/` next to the binary:

```bash
NEW=$(ls -t ./npusim | head -1)
mkdir -p ./logs
cp ./npusim/$NEW/core0.veccore0.instr_popped_log.dump ./logs/   # start ticks
cp ./npusim/$NEW/core0.veccore0.instr_log.dump ./logs/          # completion ticks
cp ./npusim/$NEW/instr.bin ./logs/                              # both flags; charts read this
```

- A `chip0_instr.bin` is stored as `instr.bin`.
- Everything else under the recorder output is the working area — disposable
  once `logs/` holds the three files; deleting it is the user's call, never
  automatic.
- A multi-launch run keeps one `logs/` per launch: `logs-vf0/`, `logs-vf1/`, ….

## Read the counters

Counters come from veccore0 (`core == 0`, `sub == 1`). The two dumps per core
pair up: `*.instr_popped_log.dump` holds each instruction's **start** (issue)
tick, `*.instr_log.dump` holds its **completion** tick. Pair each instruction by
PC and ID across the two; `is_popped == 1` is the start tick and `0` the
completion tick.

- **VF** — `completion − start + 1` (both ticks inclusive). The opcode name
  differs by backend: `VF` (SIMD) vs `VF_SIMT` (SIMT).
- **el/cyc** — output elements, `N / VF`.
- **mac/cyc** — products, `N × K / VF`.
- **Issue counts** — the opcodes the body issues (backend-specific set).

Pairing and per-opcode busy-cycle accounting use `tools/op-busy-cycles.py`
(popped + instruction log; it refuses to run on one alone). Instr/Warp IPC
charts use `tools/instr-ipc-plot.py`. Run the copied tools from the case work
directory, never in place under the library ("run a copy, never the shelf").

## The launcher

The ctypes ACL surface is the same for both backends: load the runtime, then
`aclInit` → `aclrtSetDevice(0)` → `aclrtCreateStream` → `aclrtMalloc` each
input + one zeroed output → `aclrtMemcpy` H2D → call the kernel with
`(device pointers…, stream)` → `aclrtSynchronizeStream` → `aclrtMemcpy` D2H →
free pointers → `DestroyStream` → `ResetDevice` → `Finalize`, all in a
`finally`. Check every ACL return code (`rc != 0` → raise naming the call); a
silent ACL error surfaces later as a wrong output.

The gate every run ends on:

```text
PASS <tag> max_abs=<diff>      # compare against golden; raise FAIL otherwise
```

Nothing downstream reads a run that did not print `PASS`.
