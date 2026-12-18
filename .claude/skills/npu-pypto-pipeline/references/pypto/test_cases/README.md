# Cube Matmul Preload Test Cases

This directory contains test cases for analyzing event ID allocation in cube matmul kernels with multi-buffer software pipelining.

## Test Case: 4-Buffer Baseline (`cube_matmul_4buf_baseline.pto`)

### Problem Statement

For cube matmul with K-loop tiling, the B (right) matrix tiles need to be preloaded from GM → L1 → L0B. With small tiles, memory latency dominates, requiring multi-buffer pipelining to hide the latency.

### Configuration

| Parameter | Value | Notes |
|-----------|-------|-------|
| A shape | [32, 1024] | M=32, K_total=1024 |
| B shape | [1024, 256] | K_total=1024, N=256 |
| C shape | [32, 256] | Output |
| K tile size | 16 | Small to stress latency |
| B tile size | 16×256 f16 = **8KB** | Small tile |
| K iterations | 64 | 1024 / 16 |
| Buffer count | **4** | 4-buffer preload |

### Memory Hierarchy Flow

```
GM ──[MTE2]──► L1 (mat) ──[MTE1]──► L0B (right) ──[M]──► Matmul ──► L0C (acc)
                                    L0A (left) ◄──[MTE1]── L1 ◄──[MTE2]── GM
```

### PTOAS Compilation Results

#### Pipeline Sync Pairs

| Pipeline Pair | Direction | Purpose |
|---------------|-----------|---------|
| MTE1 → MTE2 | L1 ready → Load next | WAR: Buffer reuse |
| MTE2 → MTE1 | GM loaded → Move to L0 | RAW: Data ready |
| M → MTE1 | Matmul done → Move next | WAR: L0B reuse |
| MTE1 → M | L0 ready → Matmul | RAW: Data ready |
| M → FIX | Matmul → Store | RAW: Result ready |

#### Event ID Allocation

From `dumps/4buf_sync_debug.log`:

```
// Pre-loop priming (16 set_flags total):
set_flag[M→MTE1]: EVENT_ID0..7      // 8 IDs for M→MTE1 WAR
set_flag[MTE1→MTE2]: EVENT_ID0..7   // 8 IDs for MTE1→MTE2 WAR
```

**Key observation:** 4-buffer uses all 8 IDs per pipeline pair, fitting exactly!

#### In-Loop Sync Pattern

```cpp
// Each iteration:
wait_flag(PIPE_MTE1, PIPE_MTE2, EVENT_ID0,2,4,6);  // Wait for L1 buffer free
pipe_barrier(PIPE_MTE2);                            // Self-barrier
TLOAD(B_tile);                                      // GM → L1
set_flag(PIPE_MTE2, PIPE_MTE1, EVENT_ID0..3);      // Signal load complete

wait_flag(PIPE_MTE2, PIPE_MTE1, ...);              // Wait for GM load
wait_flag(PIPE_M, PIPE_MTE1, ...);                 // Wait for matmul done (WAR)
pipe_barrier(PIPE_MTE1);                            // Self-barrier
TMOV(B_tile);                                       // L1 → L0B
set_flag(PIPE_MTE1, PIPE_MTE2, ...);               // Signal L1 free

TLOAD(A_tile);                                      // GM → L1 (A matrix)
TMOV(A_tile);                                       // L1 → L0A
TMATMUL(C, A, B);                                   // Cube matmul
set_flag(PIPE_M, PIPE_MTE1, EVENT_ID0..7);         // Signal L0 free
```

#### ⚠️ Observations from Generated Code

1. **`pipe_barrier(PIPE_MTE2)` and `pipe_barrier(PIPE_MTE1)` inside loop**
   - PTOAS inserts self-barriers within branches
   - This is for MTE2→MTE2 and MTE1→MTE1 WAW hazard protection
   - NOT a fallback from ID exhaustion!

2. **No `pipe_barrier(PIPE_ALL)` in loop body**
   - Confirms 4-buffer fits in event ID budget
   - Only tail barrier at function end

3. **Event ID usage pattern:**
   - `EVENT_ID0,2,4,6` for even iterations
   - `EVENT_ID1,3,5,7` for odd iterations
   - Implements double-buffering within 4-buffer scheme

### Compile & Analyze

```bash
# Compile with InsertSync debug on pto-b10
ssh happybot@192.168.0.106

cd ~/test_cases
~/PTOAS-official/build/tools/ptoas/ptoas \
    --pto-arch=a5 \
    --enable-insert-sync \
    --pto-insert-sync-debug=2 \
    cube_matmul_4buf_baseline.pto 2>&1 | tee dumps/4buf_sync_debug.log

# Generate CCE C++ output
~/PTOAS-official/build/tools/ptoas/ptoas \
    --pto-arch=a5 \
    --enable-insert-sync \
    -o dumps/4buf_output.cpp \
    cube_matmul_4buf_baseline.pto
```

### Generated Files

- `dumps/4buf_sync_debug.log` — Full InsertSync pass debug output
- `dumps/4buf_output.cpp` — CCE C++ output with sync primitives

---

## Analysis: Why 4-Buffer Works

### Event ID Budget

| Pipeline Pair | Buffers | eventIdNum | IDs Needed | Available | Status |
|---------------|---------|------------|------------|-----------|--------|
| MTE1 → MTE2 | 4 | 2 | 8 | 8 | ✅ Fits |
| MTE2 → MTE1 | 4 | 2 | 8 | 8 | ✅ Fits |
| M → MTE1 | 4 | 2 | 8 | 8 | ✅ Fits |
| MTE1 → M | 1 | 1 | 1 | 8 | ✅ Fits |

**Note:** The `eventIdNum=2` doubling applies to loop-scoped dependencies with MAT/VEC address spaces.

### Self-Barriers Explained

The `pipe_barrier(PIPE_MTE2)` before each TLOAD is NOT an ID exhaustion fallback — it's a **WAW protection** for the MTE2 pipeline itself:

- Multiple B tiles going to different L1 addresses
- Each TLOAD to same pipeline must complete in order
- Self-barrier ensures previous TLOAD finishes before next

---

## Next: 5-Buffer Exhaustion Test

A 5-buffer variant will demonstrate ID exhaustion:
- 5 buffers × eventIdNum=2 = **10 IDs needed**
- Only 8 available per pair
- PTOAS will fall back to `pipe_barrier<PIPE_ALL>`

This matches the vector case analysis in Section 8.3 of `ptoas-insert-sync-analysis.md`.

---

## Why Small Tiles?

Small B tiles (8KB) have high memory latency relative to compute:
- DDR latency: ~400 cycles fixed overhead
- B tile load: ~400 + 8192/32 ≈ **656 cycles**
- Matmul compute: ~100-200 cycles for 32×16×256

**Ratio: ~4:1 memory:compute** → More buffers help hide this latency!

With large tiles (64KB+), compute dominates and extra buffers provide diminishing returns.
