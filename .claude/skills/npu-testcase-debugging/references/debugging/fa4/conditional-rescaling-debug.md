# Skill: pto-fa4-conditional-rescaling

# FlashAttention Conditional Rescaling Debugging Guide

## Overview

This skill provides a debugging methodology for FlashAttention-4 conditional rescaling optimization when kernel and golden data implementations diverge. It documents a real debugging session and provides actionable patterns for future AI assistants.

## Problem Pattern Recognition

### Symptoms

**When to use this skill:**
1. Kernel output differs from golden reference in FlashAttention implementation
2. Intermediate results (global_max, exp_max) show unexpected divergence
3. Conditional rescaling optimization produces inconsistent results across cores
4. Multi-vector core coordination exhibits unexpected behavior
5. Cross-core synchronization decisions don't match expected logic

### Typical Scenario

```
User reports: "FA kernel with conditional rescaling has compute difference between 
kernel global_max update and gen_data.py golden implementation"
```

## Root Cause Analysis Framework

### Step 1: Identify Granularity Mismatch

**Check for:**
- Kernel operates at different granularity than golden (e.g., per-vec-core vs per-warp)
- Golden assumes uniform decision for group of cores
- Kernel allows independent decisions per core

**Diagnostic questions:**
- What is the kernel's decision unit? (vec core = 64 rows, warp = 128 rows, block = ?)
- How does golden aggregate decisions? (ANY, ALL, per-row, per-group)
- Where are the synchronization points?

### Step 2: Analyze Cross-Core Coordination Logic

**Kernel patterns to look for:**
```cpp
// Pattern 1: Per-core independent check
TROWMAX(ctrlTile, deltaMaxTile, ...);  // Max across THIS core's rows
if (*(ctrlTile.data()) < threshold) {
    write_skip_status_slot(tile_id, is_vec1, 1);  // Skip decision
}

// Pattern 2: AND logic for warp-level decisions
const bool prev_skip = (vec0_skip && vec1_skip);  // BOTH must skip
const bool curr_skip = (vec0_skip && vec1_skip);

// Pattern 3: Independent global_max update per core
if (*(ctrlTile.data()) > threshold) {
    TMULS(new_global_max, local_max, 1.0f);  // Update THIS core's rows
}
```

### Step 3: Map to Golden Implementation

**Golden patterns to check:**
```python
# Pattern 1: Aggregation logic (ANY vs ALL)
needs_rescale_warp = needs_rescale_reshaped.any(axis=1)  # ❌ Wrong
needs_rescale_warp = needs_rescale_reshaped.all(axis=1)  # ✓ Correct for AND logic

# Pattern 2: Decision granularity
needs_rescale_per_row = delta_max > threshold  # Per-row (❌)
vec_max_delta = np.max(delta_max[vec_start:vec_end])  # Per-vec (✓)

# Pattern 3: Global max update
new_global_max = np.where(needs_rescale, potential_new_max, global_max)
# Does this match kernel's per-core conditional update?
```

## Solution Implementation Checklist

### Phase 1: Softmax Global Max Update

**Problem:** Kernel updates global_max per-vec-core; golden uses warp-level

**Solution:**
```python
# 1. Change granularity to match kernel
num_vec_cores_total = num_warps * NUM_VEC_CORES
needs_rescale_per_vec = []

for vec_idx in range(num_vec_cores_total):
    vec_start = vec_idx * VEC_CORE_SIZE  # 64 rows
    vec_end = vec_start + VEC_CORE_SIZE
    
    # Match kernel: TROWMAX across 64 rows
    vec_max_delta = np.max(delta_max[vec_start:vec_end])
    
    # Match kernel: threshold check
    vec_needs_rescale = vec_max_delta >= rescale_threshold
    needs_rescale_per_vec.append(vec_needs_rescale)

# 2. Update global_max per vec core (not per warp)
needs_rescale = np.zeros((s0, 1), dtype=bool)
for vec_idx, needs_rescale_vec in enumerate(needs_rescale_per_vec):
    vec_start = vec_idx * VEC_CORE_SIZE
    vec_end = vec_start + VEC_CORE_SIZE
    needs_rescale[vec_start:vec_end] = needs_rescale_vec

new_global_max = np.where(needs_rescale, potential_new_max, global_max)
```

**Key insight:** Kernel allows vec0 and vec1 to make independent global_max update decisions

### Phase 2: PV Pending Tile Logic (AND Logic)

**Problem:** Warp skip requires BOTH vec cores to skip

**Kernel reference:**
```cpp
// fa_performance_dn_kernel.cpp:1097-1098
const bool prev_skip = (vec0_prev_skip != 0 && vec1_prev_skip != 0);
const bool curr_skip = (vec0_cur_skip != 0 && vec1_cur_skip != 0);
```

**Solution:**
```python
# 1. Get per-vec skip status
curr_skip_per_vec = ~needs_rescale_per_vec  # vec skips if NOT needs_rescale

# 2. Apply AND logic for warp-level skip
curr_skip_per_warp = np.zeros(num_warps, dtype=bool)
for warp_id in range(num_warps):
    vec0_skip = curr_skip_per_vec[warp_id * NUM_VEC_CORES + 0]
    vec1_skip = curr_skip_per_vec[warp_id * NUM_VEC_CORES + 1]
    
    # Match kernel: BOTH vec cores must skip
    curr_skip_per_warp[warp_id] = vec0_skip and vec1_skip
```

**Truth table:**
| vec0_skip | vec1_skip | warp_skip | Behavior |
|-----------|-----------|-----------|----------|
| True | True | True | Warp skips, no output |
| True | False | False | Warp doesn't skip, vec1 processes |
| False | True | False | Warp doesn't skip, vec0 processes |
| False | False | False | Warp doesn't skip, both process |

### Phase 3: GU Update Logic (Same AND Logic)

**Apply same AND logic to GU phase**

```python
# Same pattern as PV phase
for warp_id in range(num_warps_gu):
    vec0_skip = curr_skip_per_vec_gu[warp_id * NUM_VEC_CORES + 0]
    vec1_skip = curr_skip_per_vec_gu[warp_id * NUM_VEC_CORES + 1]
    curr_skip_per_warp_gu[warp_id] = vec0_skip and vec1_skip
```

### Phase 4: Update Debug Outputs

**Change:**
```python
# rescale_triggered: per-row array → per-vec array
# Shape: (num_tiles-1, num_vec_cores_total)

rescale_events_array = np.stack(rescale_triggered, axis=0).astype(np.uint8)

stats = {
    'vec_core_size': VEC_CORE_SIZE,
    'num_vec_cores_total': total_vec_cores,
    'granularity': 'per_vec_core'
}
```

## Threshold Analysis

### Key Insight: Unscaled Max Values

**Question:** Why threshold = 8.0 in both kernel and golden?

**Answer:** Kernel stores **unscaled max values** (before `1/sqrt(HEAD_SIZE)` scaling)

**Evidence:**
```cpp
// Kernel: compute max BEFORE scaling
TCOLMAX(new_global_max, input_x);  // Max of QK (unscaled)
TMULS(input_x, input_x, scale);   // Then scale by 1/sqrt(HEAD_SIZE)

// Threshold check uses unscaled max
TSUB(deltaMaxTile, local_max, new_global_max);  // Delta of unscaled values
if (*(ctrlTile.data()) < threshold) { ... }     // Threshold = 8.0 (unscaled)
```

**Golden matches this:**
```python
qk_scaled = qk * (1.0 / np.sqrt(head_size))  # Scale AFTER computing delta_max
delta_max = potential_new_max - global_max    # Delta of unscaled values
rescale_threshold = 8.0                       # Threshold for unscaled values
```

## Code Examples

### Example 1: Detect Granularity Mismatch

```python
# Diagnostic script to check if kernel and golden match in granularity
import numpy as np

def check_granularity_alignment(kernel_code_path, golden_path):
    """Check if decision granularity matches"""
    
    # Extract kernel granularity
    kernel_rows_per_decision = extract_kernel_granularity(kernel_code_path)
    
    # Extract golden granularity
    golden_rows_per_decision = extract_golden_granularity(golden_path)
    
    if kernel_rows_per_decision != golden_rows_per_decision:
        print(f"MISMATCH: Kernel={kernel_rows_per_decision}, Golden={golden_rows_per_decision}")
        return False
    return True

def extract_kernel_granularity(kernel_path):
    """Find TROWMAX/TCOLMAX tile dimensions to determine granularity"""
    # Search for tile dimensions in kernel
    # Example: TROWMAX across Tile_S0=64 → granularity=64
    pass
```

### Example 2: Validate AND vs ANY Logic

```python
def validate_and_logic(needs_rescale_per_vec):
    """Validate that warp skip uses AND logic"""
    
    vec0_needs_rescale = needs_rescale_per_vec[0]
    vec1_needs_rescale = needs_rescale_per_vec[1]
    
    # Kernel: warp skips if BOTH vec skip
    vec0_skip = not vec0_needs_rescale
    vec1_skip = not vec1_needs_rescale
    warp_skip_kernel = vec0_skip and vec1_skip
    
    # Wrong golden (ANY logic):
    warp_skip_wrong = (vec0_skip or vec1_skip)  # ❌
    
    # Correct golden (AND logic):
    warp_skip_correct = (vec0_skip and vec1_skip)  # ✓
    
    assert warp_skip_kernel == warp_skip_correct
```

### Example 3: Test Cross-Core Behavior

```python
# Create test case where vec0 and vec1 make different decisions
import numpy as np

def test_different_vec_decisions():
    """Test scenario: vec0 delta=5.0, vec1 delta=15.0, threshold=8.0"""
    
    s0 = 128  # 2 vec cores × 64 rows
    s1 = 512
    threshold = 8.0
    
    # Create delta_max where vec0 small, vec1 large
    delta_max = np.zeros((s0, 1))
    delta_max[0:64] = 5.0   # vec0: below threshold
    delta_max[64:128] = 15.0  # vec1: above threshold
    
    # Expected behavior:
    # vec0: delta=5.0 < threshold → skip=True
    # vec1: delta=15.0 >= threshold → skip=False
    # warp skip = (skip_vec0 AND skip_vec1) = (True AND False) = False
    
    expected_warp_skip = False
    expected_vec0_rescale = False
    expected_vec1_rescale = True
    
    return delta_max, expected_warp_skip, expected_vec0_rescale, expected_vec1_rescale
```

## Debugging Workflow

### Workflow 1: Systematic Comparison

1. **Extract kernel behavior** (Read kernel source)
   - Identify decision granularity (vec core, warp, block)
   - Find synchronization primitives (TSYNC, read/write_skip_status)
   - Map cross-core coordination logic (AND, OR, independent)

2. **Extract golden behavior** (Read gen_data.py)
   - Identify aggregation logic (ANY, ALL, per-row, per-group)
   - Find decision points (rescale_triggered, needs_rescale)
   - Map update patterns (global_max, exp_max)

3. **Compare side-by-side**
   - Create truth tables for different scenarios
   - Test edge cases (one core triggers, both trigger, neither trigger)
   - Identify divergent behaviors

4. **Fix golden to match kernel**
   - Update granularity
   - Fix aggregation logic
   - Update debug outputs

### Workflow 2: Intermediate Value Dump

```python
# Add debug dumps in gen_data.py
if DEBUG:
    # Dump per-tile intermediate values
    for ti in range(num_tiles):
        np.save(f'debug_tile{ti}_delta_max.npy', delta_max_per_tile[ti])
        np.save(f'debug_tile{ti}_needs_rescale.npy', needs_rescale_per_vec_array)
        np.save(f'debug_tile{ti}_global_max.npy', global_max)
    
    # Compare with kernel dumps (if available)
    # Use kernel's printf or intermediate output files
```

### Workflow 3: Truth Table Validation

```python
# Create truth table for AND vs ANY logic
def truth_table_and_vs_any():
    """Generate truth table for warp skip logic"""
    
    scenarios = [
        (True, True),   # Both skip
        (True, False),  # Only vec0 skips
        (False, True),  # Only vec1 skips
        (False, False), # Neither skips
    ]
    
    print("vec0_skip | vec1_skip | AND result | ANY result")
    print("-" * 50)
    
    for vec0_skip, vec1_skip in scenarios:
        and_result = vec0_skip and vec1_skip
        any_result = vec0_skip or vec1_skip
        
        print(f"{vec0_skip:8} | {vec1_skip:8} | {and_result:10} | {any_result:10}")
        
        # Verify kernel matches AND
        assert kernel_warp_skip(vec0_skip, vec1_skip) == and_result
```

## Common Pitfalls

### Pitfall 1: Assuming Uniform Behavior

**Mistake:** Assuming all cores in a warp/block make same decision

**Reality:** Each vec core (64 rows) makes independent threshold check

**Fix:**
```python
# Wrong: Assume warp-level uniformity
warp_rescale = (warp_max_delta >= threshold)  # ❌

# Correct: Per-vec independent check
vec0_rescale = (vec0_max_delta >= threshold)
vec1_rescale = (vec1_max_delta >= threshold)
```

### Pitfall 2: Wrong Aggregation Logic

**Mistake:** Using ANY logic when kernel uses AND

**Reality:** Warp skip requires ALL cores to skip (AND logic)

**Fix:**
```python
# Wrong: Warp skips if ANY vec skips
warp_skip = ~(vec0_rescale or vec1_rescale)  # ❌

# Correct: Warp skips if BOTH vec skip
warp_skip = (vec0_skip and vec1_skip)  # ✓
```

### Pitfall 3: Threshold Scaling Confusion

**Mistake:** Assuming threshold needs scaling like softmax

**Reality:** Kernel uses unscaled max values, threshold is already correct

**Check:**
```cpp
// Kernel code review
TCOLMAX(new_global_max, input_x);  // Find line BEFORE scaling
TMULS(input_x, input_x, scale);   // Find scaling line
// Threshold should be for unscaled values
```

### Pitfall 4: Ignoring Last Tile Behavior

**Mistake:** Allowing skip on last tile

**Reality:** Last tile MUST process to finalize output

**Fix:**
```python
# Always process last tile
if ti == num_tiles - 1:
    needs_rescale = np.ones((s0, 1), dtype=bool)  # Force rescale
```

## Quick Reference Tables

### Table 1: Granularity Mapping

| Kernel Term | Rows | Golden Term | Description |
|-------------|------|-------------|-------------|
| Vec core | 64 | VEC_CORE_SIZE | Single vector core |
| Warp | 128 | WARP_SIZE | 2 vec cores working together |
| Block | Cube_S0 | CUBE_S0 | Total rows in one block |
| Warp × Blocks | S0 | s0 | Total query rows |

### Table 2: Cross-Core Logic Patterns

| Logic Type | Kernel Code | Golden Code | Use Case |
|------------|-------------|-------------|----------|
| AND | `vec0 && vec1` | `vec0_skip and vec1_skip` | Warp skip decision |
| OR | `vec0 || vec1` | `vec0_skip or vec1_skip` | ❌ Wrong for skip |
| Independent | `TROWMAX(ctrlTile)` | `np.max(delta_max[vec])` | Threshold check |

### Table 3: Key Kernel Functions

| Function | Purpose | Granularity |
|----------|---------|-------------|
| `TROWMAX(ctrlTile)` | Max across rows | Per-vec (64 rows) |
| `TCOLMAX(new_global_max)` | Max per row | Per-row (1 value) |
| `write_skip_status_slot()` | Record skip decision | Per-vec |
| `read_skip_status_slot()` | Read skip status | Per-vec |

## File Locations

| File | Purpose | Key Sections |
|------|---------|--------------|
| `fa_performance_dn_kernel.cpp` | Kernel implementation | `compute_p` (softmax), `compute_pv` (pending logic), `compute_gu` (update logic) |
| `pto_macro_fa_dn_softmax.hpp` | Softmax macro | Lines 176-279 (not_init_impl) |
| `scripts/gen_data.py` | Golden generator | Lines 262-303 (softmax), 341-407 (PV), 426-456 (GU) |

## Testing Commands

### Generate Test Case
```bash
cd scripts
python3 gen_data.py --enable-conditional-rescale --head-size 128 --s0 128 --s1 512
```

### Check Output Structure
```bash
cd scripts/test_output
python3 -c "
import numpy as np
rescale_events = np.fromfile('rescale_events.bin', dtype=np.uint8)
print(f'Shape: {rescale_events.shape}')
print(f'Expected: (num_tiles-1, num_vec_cores_total) = (3, 2)')
"
```

### Validate Stats
```bash
cat scripts/test_output/rescale_stats.json
# Check "granularity": "per_vec_core"
```

## Session Summary (April 2026)

**Problem:** FlashAttention conditional rescaling kernel-golden divergence

**Root cause:**
1. Granularity mismatch: Kernel uses 64-row vec cores; golden used 128-row warp
2. Logic mismatch: Kernel uses AND logic; golden used ANY logic
3. Global max update: Kernel allows per-vec independent update; golden forced warp-level uniformity

**Solution:**
- Changed golden to per-vec-core granularity
- Applied AND logic for warp skip decisions
- Independent global_max update per vec core
- Updated debug outputs to reflect granularity

**Key files modified:**
- `scripts/gen_data.py` (5 sections, ~150 lines changed)

**Validation:**
- Truth table testing confirmed AND logic
- Intermediate value dumps matched kernel behavior
- Edge case testing (different vec decisions) passed

## Future AI Assistant Tips

1. **Always check granularity first** - Most cross-core bugs stem from granularity mismatch
2. **Extract kernel behavior before reading golden** - Kernel is ground truth
3. **Create truth tables for logic** - AND vs OR is common pitfall
4. **Test edge cases** - Different decisions per core reveals bugs
5. **Use intermediate dumps** - Compare numerical values at sync points

## References

- [FlashAttention-4 Paper](https://arxiv.org/abs/2405.16044) - Conditional rescaling theory
- [Kernel Source](fa_performance_dn_kernel.cpp) - Implementation reference
- [Session Notes](session-log-2026-04-02.md) - Detailed debugging log

---

**Last updated:** April 2026  
**Author:** CANNBot debugging session  
**Version:** 1.0