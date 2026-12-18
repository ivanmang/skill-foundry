# regression_skill.md — PyPTO Qwen3 E2E Regression Workflow

This document describes the full workflow for another agent/model to:
1. Pull the latest code onto `pto-b10` server
2. Fix known outstanding issues
3. Run PyPTO → PTOAS → .pto IR dumps for Qwen3
4. Run regression tests on A5 CPU sim
5. Profile with msprof and collect `trace.json`
6. Generate pipeline SVG

---

## Server Access

```
Server:   happybot@192.168.0.106   (pto-b10)
SSH port: 8022  (from outside: ssh -p 8022 happybot@pto-b10.ddns.net)
Alt:      ssh happybot@192.168.0.106   (from LAN)
```

---

## Repository Layout

| Repo | Local Path | Remote |
|------|-----------|--------|
| pypto (compiler) | `~/pypto` | (internal) |
| pypto-lib (models) | `~/pypto-lib` | (internal) |
| PTOAS (compiler backend) | `~/PTOAS-official` | branch `feature-vpto-backend` |
| PTO-ISA test repo | `~/pto-isa-ptoas-st` | `https://gitcode.com/ChanKaLok/pto-isa` branch `ptoas-small-tile-st` |
| npu_skills (scripts, docs) | `~/npu_skills` | `https://gitcode.com/ChanKaLok/npu_skills` branch `master` |

---

## Step 1: Pull Latest Code

```bash
# Activate venv first
source ~/venv/bin/activate
export PTOAS_ROOT=/home/happybot/PTOAS-official/build/tools/ptoas

# Pull all repos
cd ~/pypto && git pull
cd ~/pypto-lib && git pull
cd ~/PTOAS-official && git pull
cd ~/pto-isa-ptoas-st && git pull
cd ~/npu_skills && git pull
```

### Rebuild pypto_core after pulling pypto

Always rebuild after a `pypto` pull (the Python bindings `.so` must match source):

```bash
cd ~/pypto/build
cmake .. && ninja -j8 pypto_core

# Copy the rebuilt .so into the venv
cp ~/pypto/build/python/pypto/pypto_core*.so \
   ~/venv/lib/python3.12/site-packages/pypto/
```

If the `build/` directory doesn't exist yet:
```bash
mkdir -p ~/pypto/build && cd ~/pypto/build
cmake .. -G Ninja
ninja -j8 pypto_core
cp python/pypto/pypto_core*.so \
   ~/venv/lib/python3.12/site-packages/pypto/
```

> **Note:** Use system cmake (`/usr/bin/cmake`), not pip-installed cmake — the pip version may be missing on some installs.

---

## Step 2: Fix Known Issues

### Issue 1 — pypto_add correctness failure (`max diff: 1.96`)

**Status:** Still failing as of 2026-04-17.

**Root cause:** PyPTO memory allocation reuses tile addresses — `tile_a` and `tile_c` are both
allocated at UB address `0x0`. The PTOAS-generated code has:

```mlir
%tile_a = pto.alloc_tile addr = %c0i      # addr = 0
%tile_b = pto.alloc_tile addr = %c16384
%tile_c = pto.alloc_tile addr = %c0i      # addr = 0  ← same as tile_a!
```

The CCE result:
- `TASSIGN(v12, v8=0)` — tile_a @ UB[0]
- `TASSIGN(v20, v8=0)` — tile_c @ UB[0]  ← overlap!
- No explicit sync between TADD consuming tile_a and TASSIGN assigning tile_c

**Fix options (investigate in order):**
1. Check if new pypto (post 2026-04-22 pull) still generates overlapping allocs — may already be fixed.
2. If not: run `compile_program(..., dump_passes=True)` and inspect the last pass dump for
   `pto.alloc_tile` addresses. If `tile_c` shares addr=0 with `tile_a`, file issue on PTOAS.
3. Workaround: Manually edit the generated `.pto` to assign `tile_c` a non-overlapping address
   (e.g., `%c32768` = 128KB) and rerun ptoas.

**Test location:** `~/pto-isa-ptoas-st/tests/npu/a5/src/st/testcase/pypto_add/`

```bash
# Run after fix attempt
source /usr/local/Ascend/cann_9b2/cann-9.0.0-beta.2/set_env.sh
cd ~/pto-isa-ptoas-st
python3 tests/script/run_st.py -r sim -v a5 -t pypto_add
# Expected: max diff ~0 (currently 1.96)
```

### Issue 2 — A5 build requires `-fno-jump-tables`

**Status:** Fixed (applied 2026-04-25). Verify it's still in CMake config:

```bash
grep "fno-jump-tables" ~/pto-isa-ptoas-st/CMakeLists.txt
# Should appear in CMAKE_CCE_COMPILE_OPTIONS
```

If missing, add it:

```cmake
# In the A5 section of the top-level CMakeLists.txt
set(CMAKE_CCE_COMPILE_OPTIONS "${CMAKE_CCE_COMPILE_OPTIONS} -fno-jump-tables")
```

### Issue 3 — Old pypto: `initialize_pipe` missing for incore_1/2/6, incore_5 codegen crash

**Status:** Fixed after 2026-04-22 pypto pull. The new pypto generates 17 incore functions
(instead of 12) and uses pure-AIC / pure-AIV split (no Group TPUSH/TPOP in the base model).
After rebuilding `pypto_core`, all 17 incore functions should compile cleanly.

**Verify:**
```bash
source ~/venv/bin/activate
cd /tmp
python3 /home/happybot/npu_skills/seg_topics/pypto_stack_overview_qwen_study/test_qwen3_split_updown.py
# Should produce: 15 incore functions, all compiled, no PartialCodegenError
```

---

## Step 3: Generate .pto and IR Dumps

### 3.1 Environment

```bash
source ~/venv/bin/activate
export PTOAS_ROOT=/home/happybot/PTOAS-official/build/tools/ptoas
export PATH=$PTOAS_ROOT:$PATH
```

### 3.2 PyPTO import boilerplate

```python
import sys
sys.path.insert(0, '/home/happybot/pypto/python')
sys.path.insert(0, '/home/happybot/pypto-lib')

import pypto.language as pl
from pypto.runtime import compile_program, BackendType, OptimizationStrategy
```

### 3.3 Compile Qwen3 model (no split — base 17-function version)

```bash
python3 /home/happybot/pypto-lib/examples/models/qwen3/qwen3_32b_decode.py
```

Or use the existing test script:

```bash
python3 /home/happybot/npu_skills/seg_topics/pypto_stack_overview_qwen_study/test_qwen3_split_updown.py
```

This writes:
- `passes_dump/00_frontend.py` … `29_after_Simplify.py` — 30 pass IR dumps
- `ptoas/` — one `.pto` file per incore function
- `cce/` — one `.cpp` CCE C++ file per incore function

### 3.4 Compile Qwen3 (split=UP_DOWN — TPUSH/TPOP version)

Reference model: `~/pypto-lib/examples/models/qwen3/qwen3_32b_decode_scope3.py`

Key compile call:
```python
results = compile_program(
    program,
    work_dir='~/npu_skills/seg_topics/pypto_stack_overview_qwen_study/qwen3_a5_split_updown',
    strategy=OptimizationStrategy.Default,
    backend_type=BackendType.Ascend950,   # A5
    dump_passes=True
)
```

### 3.5 Run ptoas manually on a single .pto file

```bash
$PTOAS_ROOT/ptoas <incore_N>.pto \
    --pto-arch=a5 \
    --pto-level=level3 \
    --enable-insert-sync \
    -o <incore_N>.cpp
```

**Required flags:**
- `--pto-level=level3` — Qwen3 kernels require level3 (uses addr operands)
- `--enable-insert-sync` — inserts pipeline sync flags; without it output is unusable

### 3.6 Key pass checkpoints (what to look for in dumps)

| Pass | File | What to check |
|------|------|---------------|
| 00 | `00_frontend.py` | Original DSL ops: `tensor.matmul`, `pl.auto_incore` |
| 10 | `10_after_OutlineIncoreScopes.py` | `@pl.function(InCore)` extracted; 12 or 17 functions? |
| 12 | `12_after_ConvertTensorToTileOps.py` | `tile.load(transpose=True)` for K cache |
| 15 | `15_after_InferTileMemorySpace.py` | `target_memory=Left/Right/Mat/Vec/Acc` assigned |
| 19 | `19_after_ExpandMixedKernel.py` | `AIC`/`AIV` assigned; `TPUSH`/`TPOP` inserted if split=UP_DOWN |
| 29 | `29_after_Simplify.py` | Final IR before ptoas |

---

## Step 4: Run Regression on A5 Sim

### 4.1 Set environment

```bash
source /usr/local/Ascend/cann_9b2/cann-9.0.0-beta.2/set_env.sh
cd ~/pto-isa-ptoas-st
```

### 4.2 Run a single test

```bash
python3 tests/script/run_st.py -r sim -v a5 -t <testname> \
    -g '<TestSuite>.<case_name>'
```

### 4.3 Key existing regression tests

| Testname | Suite | What it tests |
|----------|-------|---------------|
| `qk_attn_incore5` | `QKAttnIncore5Test.case_qk_incore5` | Qwen3 Q@K^T, split=UP_DOWN, TPUSH/TPOP |
| `pypto_add` | `PYPTOAddTest.*` | PyPTO simple add kernel (correctness check) |
| `cube_matmul_nbuf` | `CubeMatmulNBufTest.*` | N-buffer GEMM (GM→L1→L0A/B) |
| `tadd` | `TADDTest.*` | Basic vector add (smoke test) |

```bash
# Qwen3 QK attention case
python3 tests/script/run_st.py -r sim -v a5 -t qk_attn_incore5 \
    -g 'QKAttnIncore5Test.case_qk_incore5'

# Smoke test
python3 tests/script/run_st.py -r sim -v a5 -t tadd \
    -g 'TADDTest.case_float_64x64_64x64'

# Run all A5 tests
python3 tests/script/build_st.py -r sim -v a5 -t all
```

### 4.4 Common failure modes

| Symptom | Likely cause | Fix |
|---------|-------------|-----|
| `std::out_of_range` at runtime | Wrong `-v` flag | Use `-v a5`, NOT `-v dav_3510` |
| `std::filesystem` error | Run from wrong dir | Run from `~/pto-isa-ptoas-st/` root, NOT `build/` |
| Build fails on A5 | Missing `-fno-jump-tables` | See Issue 2 above |
| max diff > 0 on pypto_add | Memory addr overlap | See Issue 1 above |

---

## Step 5: Profile with msprof → collect trace.json

### 5.1 Build the test binary first

```bash
source /usr/local/Ascend/cann_9b2/cann-9.0.0-beta.2/set_env.sh
cd ~/pto-isa-ptoas-st
python3 tests/script/build_st.py -r sim -v a5 -t <testname>
# Binary: tests/npu/a5/src/st/build/bin/<testname>
```

### 5.2 Run msprof

```bash
TESTBIN=~/pto-isa-ptoas-st/tests/npu/a5/src/st/build/bin/<testname>
OUTDIR=/tmp/msprof_<testname>
mkdir -p $OUTDIR && chmod 700 $OUTDIR   # chmod 700 is REQUIRED

source /usr/local/Ascend/cann_9b2/cann-9.0.0-beta.2/set_env.sh

SIMLIB=$ASCEND_HOME_PATH/tools/simulator/Ascend950PR_9599/lib
export LD_LIBRARY_PATH="$SIMLIB:$LD_LIBRARY_PATH"

msprof op simulator \
    --soc-version=Ascend950PR_9599 \
    --output=$OUTDIR \
    $TESTBIN --gtest_filter='<TestSuite>.<case_name>'
```

**Gotchas:**
- Profile the raw binary, NOT `bash run.sh`
- `chmod 700` the output dir — msprof rejects group/world-writable dirs
- A5 sim profiling is ~200x slower than hardware (small kernel ≈ 3–5 min)

### 5.3 Find trace.json

```bash
# trace.json is inside simulator/ subdirectory (NOT the OPPROF root)
find $OUTDIR -name "trace.json"
# Typical: $OUTDIR/OPPROF_<timestamp>/simulator/trace.json
```

Per-core traces also available:
```
simulator/core0.cubecore0/trace.json     ← AIC only
simulator/core0.veccore0/trace.json      ← AIV-0 only
simulator/core0.veccore1/trace.json      ← AIV-1 only
simulator/core0.cubecore0/core0.cubecore0_instr_exe.csv
simulator/core0.veccore0/core0.veccore0_instr_exe.csv
```

### 5.4 Copy profiling data to repo

```bash
TESTNAME=qk_attn_incore5
PROFDIR=~/pto-isa-ptoas-st/tests/npu/a5/src/st/testcase/$TESTNAME/profiling
mkdir -p $PROFDIR

OPPROF=$(ls -d $OUTDIR/OPPROF_*)
cp $OPPROF/simulator/trace.json $PROFDIR/
cp $OPPROF/simulator/core0.cubecore0/core0.cubecore0_instr_exe.csv $PROFDIR/
cp $OPPROF/simulator/core0.veccore0/core0.veccore0_instr_exe.csv   $PROFDIR/
```

---

## Step 6: Generate Pipeline SVG

```bash
TRACE=~/pto-isa-ptoas-st/tests/npu/a5/src/st/testcase/<testname>/profiling/trace.json
SCRIPT=~/npu_skills/performance/gen_pipeline_svg.py

# Startup window (0–10µs — most informative for seeing pipeline stalls)
python3 $SCRIPT $TRACE \
    --out .../profiling/pipeline_startup.svg \
    --title "<testname> Pipeline (startup 0-10µs)" \
    --tmin 0.0 --tmax 10.0

# Full run
python3 $SCRIPT $TRACE \
    --out .../profiling/pipeline_full.svg \
    --title "<testname> Full Run" \
    --tmin 0.0 --tmax 44.0
```

**SVG colour key:**

| Colour | Stage | Description |
|--------|-------|-------------|
| Orange | MTE2 ND2NZ | GM→L1 DMA load |
| Green | MTE1 LOAD | L1→L0A/B move |
| Red | MMAD | TMATMUL cube compute |
| Dark orange | FIXP | FIX_L0C→DST / TPUSH drain |
| Steel blue | SCALAR | Control flow, address calc |
| Amber | TPUSH | C2V push (AIC side) |
| Yellow | TPOP | C2V pop (AIV side) |
| Light blue | VEC | TMULS / vector ALU |
| Teal | TSTORE | AIV→GM output |

> **Important:** Never write the gen_pipeline_svg.py script inline over SSH heredoc — double
> quotes get stripped. Always use the committed copy at `~/npu_skills/performance/gen_pipeline_svg.py`.

---

## Step 7: Commit Results

### npu_skills repo

```bash
cd ~/npu_skills
git add seg_topics/pypto_stack_overview_qwen_study/
git commit -m "feat(qwen3): update passes_dump + CCE kernels after pypto pull"
git push origin master
git push github master   # ← GitCode remote; both must be pushed explicitly!
```

### pto-isa-ptoas-st repo

```bash
cd ~/pto-isa-ptoas-st
git add tests/npu/a5/src/st/testcase/<testname>/profiling/
git commit -m "feat(<testname>): add profiling data, trace.json, pipeline SVGs"
git push origin ptoas-small-tile-st
git push github ptoas-small-tile-st   # ← GitCode remote
```

> **Remote push pattern:**
> `origin` = local bare repo (`/home/happybot/pto-isa`)
> `github` = GitCode (`https://gitcode.com/ChanKaLok/pto-isa.git`)
> Both must be pushed explicitly — they are NOT the same.

---

## Quick Reference

```
Server:         happybot@192.168.0.106  (SSH port 8022)
CANN env:       source /usr/local/Ascend/cann_9b2/cann-9.0.0-beta.2/set_env.sh
venv:           source ~/venv/bin/activate
pypto source:   ~/pypto/python
pypto-lib:      ~/pypto-lib
PTOAS_ROOT:     /home/happybot/PTOAS-official/build/tools/ptoas
ptoas flags:    --pto-arch=a5 --pto-level=level3 --enable-insert-sync
A5 target:      BackendType.Ascend950  (Ascend950PR_9599, dav-c310)
sim SOC:        Ascend950PR_9599
run_st cmd:     python3 tests/script/run_st.py -r sim -v a5 -t <name>
build_st cmd:   python3 tests/script/build_st.py -r sim -v a5 -t <name>
gen_svg:        ~/npu_skills/performance/gen_pipeline_svg.py
Qwen3 model:    ~/pypto-lib/examples/models/qwen3/qwen3_32b_decode.py
Study dir:      ~/npu_skills/seg_topics/pypto_stack_overview_qwen_study/
```

---

## Known Good Baseline (2026-04-23)

After 2026-04-22 pypto pull + rebuild:
- `test_qwen3_split_updown.py` compiles 15 InCore functions cleanly
- `qk_attn_incore5` passes on A5 sim; profiling: AIC=42.86µs, AIV=43.16µs
- `cube_matmul_nbuf` passes with buf4_K32 fastest (~213K cycles, MTE2-bound)
- Profiling data committed to `pto-isa` branch `ptoas-small-tile-st` at commit `4ea315bc`
- Pipeline SVG tool: `npu_skills` commit `208d4ff`

---

## Related Memory Files

| File | Content |
|------|---------|
| `memory/2026-04-22.md` | Full Qwen3 compile sessions, architecture change notes, TPUSH/TPOP details |
| `memory/2026-04-17.md` | Original pypto_add e2e test (correctness bug details) |
| `memory/2026-04-23.md` | qk_attn_incore5 profiling session, gen_pipeline_svg, SKILLS.md |
| `memory/daily/2026-04-25-pto-nbuffer-gemm.md` | nbuffer GEMM, `-fno-jump-tables` fix |
| `MEMORY.md` | Server access, repo paths, project status |
