# SSBUF Control Path Debug Case Study

Case study on implementing and debugging cross-core communication via SSBUF (Shared Synchronization Buffer) on Ascend A5.

**Background:** This case study is derived from FA4 (Flash Attention 4) skip-rescale optimization development. The kernel needed to pass per-tile skip decisions from Vector cores to Cube core to enable conditional PV matmul skipping.

## Overview

SSBUF enables **Cube ↔ Vector** communication within an AI Core. It's essential for:
- Skip decisions (e.g., Flash Attention freeze-max)
- Dynamic control flow (per-tile conditional execution)
- Producer-consumer coordination between compute units

## Architecture

### Hardware Layout

```
┌─────────────────────────────────────────────────────────────┐
│                        AI Core                               │
├─────────────┬─────────────┬─────────────┬──────────────────┤
│   Vec Core  │   Vec Core  │ Cube Core   │   Scalar Unit    │
│     0       │     1       │             │                  │
├─────────────┴─────────────┴─────────────┴──────────────────┤
│                      SSBUF (Shared Buffer)                  │
│  - Per-core address space (offsets)                         │
│  - Write: Vec cores write control payloads                  │
│  - Read: Cube core reads combined decisions                 │
├─────────────────────────────────────────────────────────────┤
│                     FFTS (Flag Registers)                   │
│  - 32 flags (ID 0-31)                                       │
│  - set_intra_block / wait_intra_block synchronization       │
└─────────────────────────────────────────────────────────────┘
```

### Key Constants

| Constant | Typical Value | Purpose |
|----------|---------------|---------|
| Ring Size | 6-8 | Must > pipeline depth (QK_PRELOAD) |
| FFTS Flag Base | 10 | Flags 10-15 for Vec0, 26-31 for Vec1 (+16 offset) |
| Vec0 SSBUF Base | 0x00 | Start address for Vec0 payload slots |
| Vec1 SSBUF Base | 0x40 | Start address for Vec1 payload slots |
| Sentinel | 0xDEADBEEF00000000ULL | Validity marker to detect data corruption |

## Implementation Checklist

### Producer Side (Vector Core)

1. **Write payload to SSBUF**
   ```cpp
   // Pack control data
   uint64_t payload = (sentinel_high << 32) | (tile_id << 8) | skip_flag;

   // Write to ring slot
   volatile __ssbuf__ uint64_t *slot =
       (volatile __ssbuf__ uint64_t *)(kFa4SsbufVec0Base + ring_slot * 8);
   *slot = payload;
   ```

2. **Signal completion via FFTS**
   ```cpp
   set_intra_block(PIPE_S, sync_id);  // sync_id = kFa4CtrlSyncBase + ring_slot
   ```

### Consumer Side (Cube Core)

1. **Wait for both Vec lanes**
   ```cpp
   wait_intra_block(PIPE_S, sync_id);        // Wait Vec0
   wait_intra_block(PIPE_S, sync_id + 16);   // Wait Vec1 (+16 offset)
   ```

2. **Read and combine payloads**
   ```cpp
   const uint64_t val0 = *(volatile __ssbuf__ uint64_t *)(kFa4SsbufVec0Base + ring_slot * 8);
   const uint64_t val1 = *(volatile __ssbuf__ uint64_t *)(kFa4SsbufVec1Base + ring_slot * 8);

   bool skip0 = decode_skip(val0);
   bool skip1 = decode_skip(val1);
   bool combined_skip = skip0 && skip1;  // Both must agree
   ```

3. **Validate sentinel**
   ```cpp
   assert((val0 >> 32) == 0xDEADBEEF);  // Detect corruption
   ```

### Address Space Notes

- **Vec0 sees:** addresses starting at 0x00
- **Vec1 sees:** same physical storage, addressed starting at 0x00
- **Cube sees:** Vec0 at 0x00, Vec1 at 0x40 (different offsets!)
- The +16 offset in sync_id maps Vec1's flag space (10-15 → 26-31)

## Debug Methodology

### Phase 1: Kernel Debug Buffers

Add debug output to GM for post-simulation analysis:

```cpp
// In kernel: allocate GM debug buffer
extern __gm__ uint64_t fa4_skip_dbg_vec[DEBUG_SIZE];
extern __gm__ uint64_t fa4_skip_dbg_cube[DEBUG_SIZE];

// Vec side: write trace
fa4_skip_dbg_vec[idx] = payload;

// Cube side: write trace
fa4_skip_dbg_cube[idx] = (val1 << 48) | (val0 << 32) | (combined_skip << 16) | tile_id;
```

**Register addresses in `device_addrs.toml`:**
```toml
[buffers.fa4_skip_dbg_vec]
addr = "0x..."
size = 512

[buffers.fa4_skip_dbg_cube]
addr = "0x..."
size = 384
```

### Phase 2: Log File Analysis

Key log files for SSBUF debugging:

| Log File | Content | Use Case |
|----------|---------|----------|
| `core0.ssb.wr_log.dump` | SSBUF write events | Verify Vec writes |
| `core0.ssb.rd_log.dump` | SSBUF read events | Verify Cube reads |
| `core0.biu.bwif.wr_log.dump` | GM write events | Extract debug buffers |
| `*_su_perf_summary_log` | PMU stall counters | Detect sync overhead |

### Phase 3: Data Extraction from Logs

**When host-side `WriteFile` doesn't work (A5 simulator quirk):**

1. Parse BIU write log directly:
   ```bash
   python3 scripts/analyze_fa4_dbg.py build/core0.biu.bwif.wr_log.dump
   ```

2. Use `device_addrs.toml` for buffer addresses:
   ```python
   import tomllib
   with open("build/device_addrs.toml") as f:
       addrs = tomllib.load(f)
   vec_addr = int(addrs["buffers"]["fa4_skip_dbg_vec"]["addr"], 16)
   ```

3. Reconstruct buffer from 32-bit writes:
   ```python
   # BIU log format: timestamp, address, data
   # Reconstruct 64-bit values from adjacent 32-bit writes
   def reconstruct_u64(writes, base_addr):
       low = writes[base_addr]
       high = writes[base_addr + 4]
       return (high << 32) | low
   ```

## Validation Patterns

### Expected Skip Patterns

For FA4 skip-rescale, use forced patterns for validation:

| Pattern | Expected Behavior | Command |
|---------|-------------------|---------|
| `mid` | Tiles 1..N-2 skip, tiles 0 and N-1 no-skip | `--skip-pattern mid` |
| `alt` | Odd tiles skip, even tiles no-skip | `--skip-pattern alt` |
| `dynamic` | Threshold-based decision | `FA4_FREEZE_THRESHOLD=8.0` |

### Validation Script Output

```
VEC-SIDE TRACE (fa4_skip_dbg_vec @ 0x..., 512B)
  blk=0 tile=0 Vec0: slot_addr=0x00  payload=0xdeadbeef00000000 -> tile_id=0 skip=0 [OK]
  blk=0 tile=1 Vec0: slot_addr=0x08  payload=0xdeadbeef00000101 -> tile_id=1 skip=1 [OK]
  ...

CUBE-SIDE TRACE (fa4_skip_dbg_cube @ 0x..., 384B)
  blk=0 tile=0: val0=... (tid=0,skip=0) val1=... (tid=0,skip=0) combined=0 expected=0 [OK]
  blk=0 tile=1: val0=... (tid=1,skip=1) val1=... (tid=1,skip=1) combined=1 expected=1 [OK]
  ...

RESULT: ALL TILES PASS - SSBUF control path is CORRECT
```

## Performance Analysis

### Key Metrics

| Metric | Description | Target |
|--------|-------------|--------|
| `scalar_wait_sync_stall` | Cycles waiting on sync | Minimize |
| `kernel_ticks` | Total critical path | Compare to baseline |
| `SIMD busy` | Vector compute utilization | Should decrease if skipping |
| `FIXP busy` | Cube compute utilization | Should decrease if skipping |

### Overhead vs Benefit Analysis

```
Benefits:
  - SIMD cycles saved
  - FIXP cycles saved
  - Payload queue stalls reduced

Overhead:
  + scalar_wait_sync_stall (NEW)
  + scalar_busy (control logic)
  + Ring buffer management

Net = Benefits - Overhead
```

**Rule of thumb:** If `scalar_wait_sync_stall` ≈ SIMD savings, net benefit is marginal at short sequences. Benefit scales with sequence length.

## Common Issues

### Issue 1: Deadlock

**Symptoms:** Simulation never completes, no "done++++" in logs.

**Causes:**
1. Missing `set_intra_block` / `wait_intra_block` pairing
2. Wrong sync_id (flag ID mismatch)
3. Ring buffer wrap collision

**Diagnosis:**
```bash
# Check SSBUF message sequence
diff <(grep "Address" build/core0.ssb.wr_log.dump | awk '{print $2}') \
     <(grep "Address" build/core0.ssb.rd_log.dump | awk '{print $2}')
```

**Fix:** Ensure producer writes + signals before consumer waits.

### Issue 2: Data Corruption

**Symptoms:** Sentinel mismatch, unexpected values.

**Causes:**
1. Buffer overwrite (wrong ring slot calculation)
2. Race condition (read before write completes)
3. Address collision (Vec0/Vec1 offsets confused)

**Diagnosis:** Check sentinel in debug buffer:
```python
if (val >> 32) != 0xDEADBEEF:
    print(f"CORRUPTION at slot {slot}: got {val:#x}")
```

### Issue 3: `(not written)` in Trace

**Symptoms:** Debug trace shows "(not written)" for some slots.

**Cause:** BIU log reconstruction uses "last write per address" algorithm. Adjacent 32-bit fields may be partially overwritten.

**Resolution:** This is a **reconstruction artifact**, not a functional bug. Verify using Cube-side combined values instead of Vec-side individual values.

### Issue 4: Vec0/Vec1 Disagreement

**Symptoms:** `skip0 != skip1` unexpectedly.

**Causes:**
1. Different tile_id being processed
2. Different data (shouldn't happen in correct implementation)
3. Race condition in tile_id assignment

**Resolution:** Both Vec lanes process the same tile rows; disagreement indicates algorithm bug or data issue.

### Issue 5: Unexpected Stall Increase

**Symptoms:** `scalar_wait_sync_stall` jumps from 0 to 20k+ cycles.

**Cause:** `wait_intra_block(PIPE_S, ...)` blocks the **Scalar Pipe**, serializing all pipe dispatch operations.

**Mitigation:**
1. Overlap wait with independent compute (e.g., QK matmul)
2. Use single combined flag if lanes always agree
3. Consider MTE1 pipe wait instead of PIPE_S

## Log File Quick Reference

### Extracting Specific Data

```bash
# SSBUF write sequence
grep "Address" build/core0.ssb.wr_log.dump | head -20

# PMU stall comparison
grep "scalar_wait_sync_stall" build/*_su_perf_summary_log

# Timeline extraction
python3 scripts/pipeline_log_analysis.py \
    --device-addrs build/device_addrs.toml \
    --cube-start build/core0.cubecore0.instr_popped_log.dump \
    --cube-end build/core0.cubecore0.instr_log.dump \
    --out-csv timeline.csv
```

### PMU Counter Interpretation

| Counter | High Value Indicates |
|---------|---------------------|
| `scalar_wait_sync_stall` | Control path overhead (SSBUF wait) |
| `bar_all_stall` | Cross-pipe barrier overhead |
| `vec_payloadQ_stall` | Vec→Cube data backpressure |
| `cube_payloadQ_stall` | Cube→Vec data backpressure |
| `fixp_payloadQ_stall` | FixPipe queue full |

## Best Practices

1. **Ring size > pipeline depth** — Prevents wrap collision
2. **Sentinel in every payload** — Detects corruption early
3. **Separate debug buffers per component** — Vec trace vs Cube trace
4. **Write `device_addrs.toml` before kernel launch** — Required for log extraction
5. **Keep multiple build directories** — Enable comparison (baseline, feature_x, etc.)
6. **Profile control overhead separately** — Don't assume compute savings win
