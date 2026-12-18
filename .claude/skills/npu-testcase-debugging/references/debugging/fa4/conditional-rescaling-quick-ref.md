# FlashAttention Conditional Rescaling - Quick Reference

## TL;DR

**Problem:** Kernel and golden diverge in global_max update  
**Cause:** Granularity mismatch (64 vs 128 rows) + Logic mismatch (AND vs ANY)  
**Fix:** Match golden to kernel's per-vec-core granularity and AND logic  

## Decision Granularity

| Component | Rows | Description |
|-----------|------|-------------|
| Vec Core | 64 | **Independent decision unit** |
| Warp | 128 | 2 vec cores with AND coordination |
| Block | Cube_S0 | Total rows in compute block |

## AND vs ANY Logic

### Kernel (Correct)
```cpp
// Warp skips only if BOTH vec cores skip
const bool prev_skip = (vec0_skip && vec1_skip);
const bool curr_skip = (vec0_skip && vec1_skip);
```

### Golden (Fixed)
```python
# Per-vec decision
vec0_skip = (vec0_delta < threshold)
vec1_skip = (vec1_delta < threshold)

# AND logic for warp
warp_skip = vec0_skip and vec1_skip
```

### Truth Table

| vec0_delta | vec1_delta | vec0_skip | vec1_skip | warp_skip | Action |
|------------|------------|-----------|-----------|-----------|--------|
| 5.0 | 5.0 | True | True | True | Skip warp |
| 5.0 | 15.0 | True | False | False | Process (vec1 triggers) |
| 15.0 | 5.0 | False | True | False | Process (vec0 triggers) |
| 15.0 | 15.0 | False | False | False | Process (both trigger) |

## Global Max Update Pattern

### Kernel
```cpp
// Independent per-vec update
if (vec0_max_delta >= threshold) {
    update_global_max_for_vec0();  // Only vec0's 64 rows
}
if (vec1_max_delta >= threshold) {
    update_global_max_for_vec1();  // Only vec1's 64 rows
}
```

### Golden (Fixed)
```python
# Per-vec max delta
for vec_idx in range(num_vec_cores_total):
    vec_max_delta = np.max(delta_max[vec_start:vec_end])
    vec_needs_rescale = vec_max_delta >= threshold
    needs_rescale[vec_start:vec_end] = vec_needs_rescale

# Update per vec (not per warp)
new_global_max = np.where(needs_rescale, potential_new_max, global_max)
```

## Key Code Locations

| Phase | Kernel File | Lines | Golden File | Lines |
|-------|-------------|-------|-------------|-------|
| Softmax | `pto_macro_fa_dn_softmax.hpp` | 234-257 | `gen_data.py` | 262-303 |
| PV Pending | `fa_performance_dn_kernel.cpp` | 564-568 | `gen_data.py` | 341-407 |
| GU Update | `fa_performance_dn_kernel.cpp` | 1097-1098 | `gen_data.py` | 426-456 |

## Quick Test

```python
# Test AND logic with different decisions
vec0_delta = 5.0   # Below threshold
vec1_delta = 15.0  # Above threshold
threshold = 8.0

vec0_skip = (vec0_delta < threshold)  # True
vec1_skip = (vec1_delta < threshold)  # False

# Warp skip = AND logic
warp_skip = vec0_skip and vec1_skip   # False ✓

# Result: Warp does NOT skip because vec1 needs rescale
```

## Threshold Note

**Threshold = 8.0** is for **unscaled max values** (before `1/sqrt(HEAD_SIZE)` scaling)

```cpp
// Kernel: threshold check before scaling
TCOLMAX(new_global_max, input_x);  // Unscaled
TSUB(deltaMaxTile, ...);            // Unscaled delta
if (delta < 8.0) { skip }           // Threshold for unscaled
TMULS(input_x, input_x, scale);    // Then scale
```

## Common Bugs

| Bug | Symptom | Fix |
|-----|---------|-----|
| ANY logic | Too many skips | Use AND logic |
| Warp granularity | Incorrect global_max | Use vec-core granularity |
| Scaled threshold | No triggers | Use unscaled threshold (8.0) |
| Skip last tile | Wrong output | Force last tile to process |

## Diagnostic Commands

```bash
# Generate test case
python3 gen_data.py --enable-conditional-rescale --s0 128 --s1 512

# Check output shape
python3 -c "import numpy as np; print(np.fromfile('rescale_events.bin', dtype=np.uint8).shape)"

# Expected: (num_tiles-1, num_vec_cores_total)
```

## Debug Checklist

- [ ] Check decision granularity (vec-core=64, warp=128)
- [ ] Verify AND logic for warp skip
- [ ] Confirm threshold uses unscaled values
- [ ] Test edge cases (different vec decisions)
- [ ] Force last tile to process
- [ ] Update debug outputs for new granularity

## File Modification Summary

**scripts/gen_data.py:**
1. Line 43: Add `VEC_CORE_SIZE = 64`
2. Lines 262-303: Per-vec softmax update
3. Lines 341-407: AND logic for PV pending
4. Lines 426-456: AND logic for GU update
5. Lines 537-555: Per-vec debug outputs

**Total changes:** ~150 lines across 5 sections

---

**See also:** [conditional-rescaling-debug.md](conditional-rescaling-debug.md) for complete documentation