# Throughput Measurement & Verification

Run simulations, collect instruction throughput data, and verify ISA behavior on the Ascend A5/A2A3 cycle-accurate simulator.

**Workflow**: Create/Select ST testcase → Build → Run on NPU SIM → Parse logs → Collect CSV

---

## Quick Start by Agent Type

### Measurement Agent — "I need throughput numbers"
1. [A5 Throughput](a5-throughput.md) — Single-instruction EPC from A5 simulation
2. [Throughput Sweep](throughput-sweep.md) — Batch all tile sizes into CSV
3. [CA Model Verification](camodel-verification.md) — Microbenchmarks, latency parsing, hex verification

### Authoring Agent — "I need to run a test"
1. [CA Model Verification](camodel-verification.md) §1-3 — Test creation and execution workflow
2. [A5 Throughput](a5-throughput.md) §1 — Active core selection (core0, not core22-31!)
3. → [workflows/runner.md](../workflows/runner.md) for full test runner lifecycle

---

## Files

### [A5 Instruction-Level Throughput](a5-throughput.md)
**Purpose**: Extract data type, tile size, and elements-per-cycle from a completed A5 simulation run

**Use when**:
- Running `run_st.py -r sim -v a5` and needing instruction throughput from simulator logs
- Verifying a test passed on A5 (binary comparison)
- Reading tile shape and dtype from the GENERATE macro in `tests/npu/a5/src/st/testcase/.../main.cpp`
- Computing elements-per-cycle on the A5 rvec out-of-order engine

**Key skills**:
- **Active core selection (A5 gotcha)**: core22-31 sub-logs are all empty stubs. Actual executing core is always `core0`
- Key file: `core0.veccore0.rvec.EXU.dump` (not A3's `instr_log.dump`)
- Dual EXU: `exu_id:0` and `exu_id:1`, each 256 B/cycle
- Formula: `EPC = kTCols × sizeof(src) / 256`

**Key log files (A5)**:

| File | Purpose |
|------|---------|
| `core0_summary_log` | `kernal total ticks`, `rvec_veccore0_simd_busy_cycle` |
| `core0.veccore0.rvec.EXU.dump` | RV_VCVT type, tick, exu_id |
| `core0.veccore0.rvec.ISU.dump` | ISU dispatch to EXU0/EXU1 |
| `core0.veccore0.ub.rd_log.dump` | Per-row read addresses |

---

### [A2A3 Instruction-Level Throughput](a2a3-throughput.md)
**Purpose**: Extract data type, tile size, and elements-per-cycle from a completed A2A3 simulation run

**Use when**:
- Determining the throughput of a VEC instruction (e.g. VCONV) from A2A3 simulation logs
- Verifying a test passed by comparing `output_z.bin` vs `golden.bin`
- Computing elements-per-cycle using the A3 256 B/cycle VEC datapath rule

**Key log files (A2A3)**:

| File | Purpose |
|------|---------|
| `output_z.bin` + `golden.bin` | Pass/fail |
| `core0_summary_log` | Total kernel + system ticks |
| `core0.veccore0.instr_log.dump` | VCONV type, tick, address offsets |
| `ffts_verify_log0.log` | Task lifecycle |

---

### [Throughput Sweep](throughput-sweep.md)
**Purpose**: Run all tiling shapes for one or more instructions and collect elements-per-cycle vs tile size into a CSV

**Use when**:
- Measuring throughput of tcvt, tadd, tmul, texp, trowsum, tmatmul, … across multiple tile shapes
- Building a `(instruction, dtype, tile_shape) → EPC` table
- Understanding peak vs effective throughput (amortised kernel ticks vs SIMD busy cycles)
- Finding the tile-size crossover where compute dominates overhead

**Key skills**:
1. Enumerate all tile shapes from `grep "TEST_F" main.cpp`
2. Run all at once: `python3 tests/script/run_st.py -r sim -v a5 -t <testcase>` (omit `-g`)
3. Collect `core0_summary_log` metrics (always `core0`, not core22-31)
4. Three throughput metrics: Peak, Effective kernel, Effective SIMD

**CSV format**: `testcase,gtest,soc,src_dtype,dst_dtype,gRows,gCols,tRows,tCols,kernel_ticks,system_ticks,simd_busy_cycles,total_elems,peak_epc,eff_kernel_epc`

---

### [CA Model ISA Verification](camodel-verification.md)
**Purpose**: Create ST testcases, run on the CA model (cycle-accurate simulator), and analyze instruction logs for latency and correctness

**Contributor**: Lok

**Use when**:
- Creating microbenchmarks to measure instruction latency on the cycle-accurate simulator
- Verifying PTO-ISA instruction behavior and hex correctness via UB dumps
- Extracting cycle-accurate latency data from `instr_log.dump`

**Key content**:
- Complete workflow: create/select ST case → build → run on NPU SIM → parse logs → verify hex
- Hex verification via `ub.wr_log.dump` parsing with Python script
- Environment setup: `source /usr/local/Ascend/cann/set_env.sh`

**Verified latencies (A5)**:

| Instruction | Latency | Notes |
|-------------|---------|-------|
| VLD NORM | 9 cycles | Normal vector load |
| VST NORM_B32 | 9 cycles | Normal vector store |
| VADD F32 | 7 cycles | FP32 add |
| VMUL F32 | 7 cycles | FP32 multiply |
| VGATHER2 B32 | 28 cycles | Indexed gather |

---

## Cross-References

- → [architecture/](../architecture/INDEX.md) — Hardware specs, pipeline stages, instruction table
- → [performance/](../performance/INDEX.md) — Use measurement data for prediction validation
- → [performance/vf-latency.md](../performance/vf-latency.md) — Per-VF compute latency extraction
- → [benchmarks/](../benchmarks/INDEX.md) — Collected EPC reference tables (183 A2A3 cases, A5 partial)
- → [workflows/runner.md](../workflows/runner.md) — Full test runner workflow
