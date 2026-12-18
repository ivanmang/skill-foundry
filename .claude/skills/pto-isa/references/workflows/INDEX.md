# PTO ST Testcase Workflows

Complete end-to-end workflows for PTO ST testcase development, execution, debugging, and performance comparison.

## Overview

These workflows provide structured methodologies for the complete testcase lifecycle:

**Author → Runner → Debugger → Comparator**

Each workflow is designed to be executed independently or chained together as part of a complete development cycle.

## Workflows

### [Orchestrator](orchestrator.md)
**Purpose**: Coordinate and sequence specialized testcase workflows for complex tasks

**Use when**: You have a multi-step task that requires creating, running, debugging, or comparing testcases

**Key features**:
- Intelligent task decomposition and agent selection
- Handles missing inputs with targeted clarifying questions
- Sequences workflows in the correct order

---

### [Author](author.md)
**Purpose**: Create complete PTO ST testcases end-to-end

**Use when**: Writing new testcases for operators, generating kernel/golden/main files

**Produces**:
- `CMakeLists.txt` with pto_vec_st macro
- `<name>_kernel.cpp` with templates and PTO intrinsics
- `main.cpp` for host allocation and execution
- `gen_data.py` for input and golden generation
- `README.md` explaining the testcase

**Required inputs**:
- SoC target (a2a3 or a5, defaults to a5)
- Operator or composite behavior
- Global, tile, valid shapes
- Dtype and scalar constants

---

### [Runner](runner.md)
**Purpose**: Execute PTO ST testcases and collect performance metrics

**Use when**: Running tests on sim or NPU hardware, gathering performance data

**Produces**:
- CSV file at `tests/npu/<testcase>_output.csv` with metrics:
  - testcase, gtest, soc, dtype
  - global/tile/valid dimensions
  - ticks_or_cycles, inputsize, throughput

**Required inputs**:
- SoC (a2a3 or a5)
- Run mode (sim or npu)
- Testcase name and optional gtest filter

**Key features**:
- Auto-fixes common compile errors
- Extracts SoC-specific metrics (ticks for a2a3, cycles for a5)
- Appends to CSV (creates with header if doesn't exist)

---

### [Debugger](debugger.md)
**Purpose**: Debug PTO ST testcase failures by correlating golden, kernel, and runtime logs

**Use when**: Investigating golden mismatches, crashes, hangs, or unexpected output

**Debug workflow**:
1. Establish expected math from `gen_data.py` and kernel
2. Identify output region in GM from logs
3. Compare output writes against golden
4. Trace back to first bad compute
5. Verify data movement setup
6. Classify root cause

**Log files analyzed**:
- `gen_data.py` - Expected inputs and golden
- `<name>_kernel.cpp` - Kernel math and layout
- `core{n}.biu.brif.rd_log.dump` - GM to buffer reads
- `core{n}.biu.bwif.wr_log.dump` - Buffer to GM writes
- `core{n}.*.instr_log.dump` - Instruction completion
- `core{n}.*.rvec_pv.dump` - Instruction execution details

**Produces**:
- First mismatch location and values
- Instruction context around the mismatch
- Root-cause hypothesis with evidence

---

### [Comparator](comparator.md)
**Purpose**: Compare a2a3 vs a5 throughput and generate analysis report

**Use when**: Analyzing performance differences between SoC architectures

**Input**: `tests/npu/<testcase>_output.csv`

**Produces**: `tests/npu/<testcase>__comparison.md` with:
- Summary counts (where a3 wins vs a5 wins)
- Top 5 shapes for each SoC
- Per-shape comparison table with ratio and percentage difference
- Trend interpretation by global/tile/valid sizes and dtype

**Matching keys**:
- testcase, dtype
- global_rows, global_cols
- tile_rows, tile_cols
- valid_rows, valid_cols

---

## Usage Examples

### Create and run a new testcase
1. Use **Author** to generate testcase files
2. Use **Runner** to execute on a2a3 sim
3. Use **Runner** again to execute on a5 sim
4. Use **Comparator** to analyze performance differences

### Debug a failing testcase
1. Use **Runner** to reproduce the failure
2. Use **Debugger** to analyze logs and identify root cause
3. Fix the issue in kernel or gen_data
4. Use **Runner** to verify the fix

### Performance analysis
1. Ensure both a2a3 and a5 runs exist in CSV
2. Use **Comparator** to generate analysis report
3. Review trends and optimization opportunities

---

## File Locations

**Testcase root**: `tests/npu/<soc>/src/st/testcase/<name>/`

**Build logs**: `tests/npu/<soc>/src/st/build/<GTEST_FILTER>/`

**Performance CSV**: `tests/npu/<testcase>_output.csv`

**Comparison report**: `tests/npu/<testcase>__comparison.md`

---

## Related Documentation

- [Case Writing](../case-writing/INDEX.md) - Writing kernels from scratch (VF-level patterns, load/store dist modes)
- [Testing Patterns](../pto-isa/testing/INDEX.md) - General PTO testing guidance
- [A2/A3 Architecture](../pto-isa/architecture/a2a3.md) - Hardware reference for a2a3
- [Debugging Guides](../debugging/INDEX.md) - Deep-dive debugging methodologies
