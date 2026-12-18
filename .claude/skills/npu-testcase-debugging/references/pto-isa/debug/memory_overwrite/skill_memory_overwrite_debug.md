# Debug Memory Overwrite Issues in NPU Simulator Dump Files

This skill describes the methodology for detecting and analyzing memory overwrite issues
in Ascend NPU simulator dump files, particularly for DMA instructions like MOV_UB_TO_L1.

## Background

When running kernels on the Ascend simulator, DMA instructions (such as MOV_UB_TO_L1,
MOV_L1_TO_UB, MTE2_TO_L1, etc.) move data between memory hierarchies (UB -> L1, L1 -> UB,
GM -> L1, etc.). If a later DMA write overwrites data previously written to the same address
before the data has been consumed, this is a **memory overwrite bug** that causes incorrect
computation results.

Common causes:
- Double-buffer address overlap (buffer 1 writes to buffer 0's region)
- Incorrect buffer offset calculation (e.g. stride/alignment errors)
- Missing pipeline synchronization (`wait_flag` before next write)
- L1 buffer size misconfiguration

## Dump File Locations

After a simulator run, dump files are generated in the `build/` directory:

```
build/core{N}.{subcore}.{buffer}.wr_log.dump   # Write log
build/core{N}.{subcore}.{buffer}.rd_log.dump   # Read log
```

Key buffers for overwrite detection:

| Buffer | Write Log | Data Source | Description |
|--------|-----------|-------------|-------------|
| L1 | `core{N}.cubecore0.l1.wr_log.dump` | MOV_UB_TO_L1, MTE2_TO_L1 | L1 buffer (cube core) |
| UB | `core{N}.veccore0.ub.wr_log.dump` | MOV_L1_TO_UB, MTE3_TO_UB | UB buffer (vec core) |
| L0A/L0B | `core{N}.cubecore0.l0a/l0b.wr_log.dump` | MOV_L1_TO_L0A/B | L0 buffer (matrix input) |
| L0C | `core{N}.cubecore0.l0c.wr_log.dump` | Cube output | L0 buffer (matrix output) |

## Log File Format

Each write/read log has this structure:

```
[info] [TIMESTAMP] INSTRUCTION_NAME, pc: 0xPCADDR, id: ID_NUMBER
[info] Address XXXXXXXX = [YYYYYYYY]	Address XXXXXXXX+4 = [YYYYYYYY]	...
       Address XXXXXXXX+8 = [YYYYYYYY]	Address XXXXXXXX+12 = [YYYYYYYY]	...
```

- Instruction header: contains instruction name, PC address, and `id` field identifying the source buffer/operation
- Address lines: consecutive `Address HEXADDR = [HEXDATA]` pairs, 8 entries per instruction (32 bytes)

## Step-by-Step Debugging Methodology

### Step 1: Identify the Target Instruction and Dump File

Determine which memory buffer has potential overwrite issues:

```bash
# For L1 overwrite (MOV_UB_TO_L1)
WR_LOG=build/core0.cubecore0.l1.wr_log.dump
RD_LOG=build/core0.cubecore0.l1.rd_log.dump

# For UB overwrite (MOV_L1_TO_UB)
WR_LOG=build/core0.veccore0.ub.wr_log.dump
RD_LOG=build/core0.veccore0.ub.rd_log.dump
```

### Step 2: Parse the Write Log and Detect Duplicate Address Writes

Run the `check_memory_overwrite.py` script:

```bash
python3 check_memory_overwrite.py <wr_log_file> [--instr INSTR_NAME] [--rd_log <rd_log_file>]
```

Example:
```bash
python3 check_memory_overwrite.py build/core0.cubecore0.l1.wr_log.dump --instr MOV_UB_TO_L1 --rd_log build/core0.cubecore0.l1.rd_log.dump
```

The script reports:
- Total instructions and unique addresses written
- Addresses with multiple writes (potential overwrites)
- Addresses overwritten with **different data** (real bugs vs benign same-value writes)
- Instruction IDs and names involved in first-write vs overwrite
- Timing (instruction number range of first write vs overwrite)
- Whether all overwrites are zero (likely intentional buffer clearing)
- Contiguous region analysis with overwrite sub-range offsets

### Step 3: Cross-Reference with Read Log

The `--rd_log` flag cross-references the write log with the read log to determine
if overwritten data was **consumed before being overwritten**:

- **CONSUMED**: Data was read between first write and second write -> likely intentional (double buffering)
- **NOT CONSUMED**: Data was NOT read before overwrite -> **this is a real bug**
- **NO READ LOG**: No read exists for this address -> data may never have been used

If the report shows "NOT CONSUMED" addresses, this confirms a memory overwrite bug.

### Step 4: Analyze the Overwrite Pattern

Examine the report output to understand the pattern:

1. **Which instruction IDs overwrite which?**
   - e.g. `id=530` writes data, `id=539` overwrites with zeros
   - Different `id` values typically correspond to different buffer slots in double buffering

2. **What is the overwrite address pattern?**
   - Overwrites at start of region (offset +0): buffer base address overlap
   - Overwrites at offset +2KiB within each region: stride/alignment issue
   - Overwrites at end of region: buffer size calculation error

3. **Are all overwrites zero?**
   - If yes: likely intentional buffer clearing before reuse (common in double buffering)
   - If no: real data corruption bug

4. **Timing gap between first-write and overwrite**
   - Small gap (< 10 instructions): pipeline synchronization issue, missing `wait_flag`
   - Large gap (> 100 instructions): double-buffer turnover, check if `set_flag/wait_flag` is correct

### Step 5: Trace Back to Kernel Source Code

Use the PC address from the instruction header to locate the source:

```python
# From the dump file:
# [info] [7423] MOV_UB_TO_L1, pc: 0x1bb55f90, id: 530
# The PC address 0x1bb55f90 maps to a specific kernel code line
```

Check the kernel implementation for:

1. **Double-buffer address calculation**: Verify that buffer 0 and buffer 1 base addresses
   don't overlap in the target memory (L1/UB)
2. **Buffer offset/stride**: Check `gmOffset`, buffer stride, and alignment calculations
3. **Pipeline synchronization**: Ensure `set_flag(PIPE_MTE2, PIPE_V, EVENT_ID0)` and
   `wait_flag(PIPE_MTE2, PIPE_V, EVENT_ID0)` are correctly placed between buffer swaps
4. **Buffer size**: Ensure L1/UB buffer allocation size matches the actual data size being transferred

### Step 6: Common Fix Patterns

| Issue | Fix |
|-------|-----|
| Buffer base address overlap | Increase buffer base offset so buffer 0 and buffer 1 regions don't overlap |
| Missing synchronization | Add `wait_flag` before the next `TLOAD`/DMA operation |
| Incorrect stride | Fix `Stride` template parameter or runtime stride calculation |
| Buffer too small | Increase buffer allocation size or reduce tile size |
| Overwrite with zeros (benign) | Verify data is consumed before clearing; if not, add `wait_flag` |

## Quick-Start Script

```bash
# Full overwrite check with read-log cross-reference for core0 L1 buffer
python3 check_memory_overwrite.py build/core0.cubecore0.l1.wr_log.dump --instr MOV_UB_TO_L1 --rd_log build/core0.cubecore0.l1.rd_log.dump

# Check overwrite for all cores (bash loop)
for i in $(seq 0 31); do
    wr="build/core${i}.cubecore0.l1.wr_log.dump"
    rd="build/core${i}.cubecore0.l1.rd_log.dump"
    if [ -s "$wr" ]; then
        echo "=== Core $i ==="
        python3 check_memory_overwrite.py "$wr" --instr MOV_UB_TO_L1 --rd_log "$rd" 2>&1 | grep -E "(NOT consumed|BUG|overwrite)"
    fi
done
```

## Data Extraction

To extract MOV_UB_TO_L1 data into a binary file for offline comparison:

```bash
python3 extract_mov_ub_to_l1.py <wr_log_file> [output_file]
```

Example:
```bash
python3 extract_mov_ub_to_l1.py build/core0.cubecore0.l1.wr_log.dump core0_l1_data.bin
```

Output is a single `.bin` file with data from contiguous address ranges concatenated
sequentially (little-endian 4-byte integers, no zero-padding for gaps).

## Script Files

| Script | Location | Purpose |
|--------|----------|---------|
| `check_memory_overwrite.py` | `flash_atten4/` | Detect and analyze memory overwrite issues |
| `extract_mov_ub_to_l1.py` | `flash_atten4/` | Extract MOV_UB_TO_L1 data to binary file |