# CPU Sim TASSIGN Aliasing: A Development Journey

This document summarizes the iterative development process for implementing TASSIGN tile aliasing in PTO-ISA's CPU simulator, the multi-core bug discovered afterward, and the fix.

## Table of Contents
1. [Problem Statement](#problem-statement)
2. [Development Timeline](#development-timeline)
3. [The Multi-Core Bug](#the-multi-core-bug)
4. [Final Architecture](#final-architecture)
5. [Lessons Learned](#lessons-learned)

---

## Problem Statement

### Background
On real Ascend NPU hardware, tiles don't have private storage. Instead, `TASSIGN` maps a tile to a specific address in shared on-chip memory (UB, L1, L0A/B/C). Multiple tiles can alias the same memory region.

### The Issue
The CPU simulator's original implementation gave each tile its own private storage:
```cpp
// Original: Each tile has private array
template<...>
class Tile {
    DType data_[Rows * Cols];  // Private storage
};
```

This meant:
1. `TASSIGN` was a no-op (just returned)
2. Tiles couldn't share memory
3. CPU sim behavior diverged from real hardware

### Goal
Make CPU simulator accurately model NPU memory behavior where:
- `TASSIGN(tile, addr)` maps tile to shared buffer at `addr`
- Operations on aliased tiles affect the same underlying memory
- Memory is organized by region: UB (Vec), L1 (Mat), L0A/B/C (Left/Right/Acc)

---

## Development Timeline

### Phase 1: Initial Design Discussion

**User Prompt:**
> "CPU sim TASSIGN should support tile aliasing like real NPU"

**AI Response:** Proposed external aliasing map approach.

**Problem:** Required modifying every instruction to look up tile addresses in a map.

---

### Phase 2: Pointer-Based Design

**User Prompt:**
> "Can we make TileDType a pointer instead of array?"

**AI Response:** Proposed changing tile storage:
```cpp
// New: Pointer with fallback storage
template<...>
class Tile {
    DType* data_;                    // Points to active storage
    DType internalStorage_[Rows * Cols];  // Fallback if no TASSIGN
    
    Tile() : data_(internalStorage_) {}  // Init to internal
};
```

**User Concern:**
> "Why modify pto_tile.hpp? Can we avoid changing tile definition?"

**AI Explanation:** 
- With fixed array, `data_` can't be redirected
- Pointer approach is cleanest for NPU-like behavior
- Alternative would require copy-on-TASSIGN with external tracking

**Decision:** Proceed with pointer approach.

---

### Phase 3: NPUMemoryModel Singleton

**User Prompt:**
> "How do we manage the shared buffers?"

**AI Response:** Created `NPUMemoryModel.hpp`:
```cpp
class NPUMemoryModel {
    static NPUMemoryModel& Instance();
    
    // Per-region buffers
    std::vector<uint8_t> ubBuffer_;   // 192KB for A2A3
    std::vector<uint8_t> l1Buffer_;   // 512KB
    std::vector<uint8_t> l0aBuffer_;  // 64KB
    std::vector<uint8_t> l0bBuffer_;  // 64KB
    std::vector<uint8_t> l0cBuffer_;  // 128KB
    
    void* GetBufferForTileType(TileType type) {
        switch(type) {
            case Vec: return ubBuffer_.data();
            case Mat: return l1Buffer_.data();
            case Left: return l0aBuffer_.data();
            case Right: return l0bBuffer_.data();
            case Acc: return l0cBuffer_.data();
        }
    }
};
```

---

### Phase 4: TASSIGN Implementation

**Implementation:**
```cpp
// In TAssign.hpp
template<typename TileT>
void TASSIGN_IMPL(TileT& tile, uint64_t addr) {
    auto& mem = NPUMemoryModel::Instance();
    void* basePtr = mem.GetBufferForTileType(TileT::Loc);
    tile.data_ = reinterpret_cast<typename TileT::DType*>(
        static_cast<uint8_t*>(basePtr) + addr
    );
}
```

**Key behavior:**
- Vec tiles → UB buffer
- Mat tiles → L1 buffer  
- Left tiles → L0A buffer
- Right tiles → L0B buffer
- Acc tiles → L0C buffer

---

### Phase 5: MR403 Submission & Merge

**Files Changed (3):**
1. `include/pto/common/pto_tile.hpp` - TileDType as pointer
2. `include/pto/cpu/NPUMemoryModel.hpp` - New singleton
3. `include/pto/cpu/TAssign.hpp` - TASSIGN implementation

**Verification:**
- gemm_demo: PASS
- flash_attention_demo: PASS  
- mla_attention_demo: PASS

**Commit:** `978846f` - Merged as MR403 ✅

---

## The Multi-Core Bug

### Discovery

After MR403 merged, testing `paged_attention` with `block_dim=24` (24 AICore threads) revealed data corruption.

**Symptom:**
```
Expected: [1.0, 2.0, 3.0, ...]
Got:      [garbage values mixed from different threads]
```

### Root Cause Analysis

```
┌─────────────────────────────────────────────────────────────────┐
│                    The Multi-Core Problem                        │
├─────────────────────────────────────────────────────────────────┤
│                                                                  │
│  NPUMemoryModel::Instance()                                      │
│  ┌─────────────────────────────────────────────────────────────┐│
│  │              SINGLE STATIC INSTANCE                         ││
│  │  ┌─────────┐ ┌─────────┐ ┌─────────┐                       ││
│  │  │   UB    │ │   L1    │ │  L0A/B/C│  ← Shared buffers!    ││
│  │  │ 192KB   │ │ 512KB   │ │  256KB  │                       ││
│  │  └────┬────┘ └────┬────┘ └────┬────┘                       ││
│  └───────┼──────────┼──────────┼───────────────────────────────┘│
│          │          │          │                                 │
│    ┌─────┴────┬─────┴────┬─────┴────┐                           │
│    ▼          ▼          ▼          ▼                           │
│ Thread 0  Thread 1  Thread 2  ... Thread 23                     │
│ (Core 0)  (Core 1)  (Core 2)      (Core 23)                     │
│                                                                  │
│ All 24 threads write to SAME buffers!                           │
│ Thread 5's TMATMUL overwrites Thread 3's data!                  │
│                                                                  │
└─────────────────────────────────────────────────────────────────┘
```

**The bug:** `static NPUMemoryModel` meant ALL simulated AICores shared the same memory buffers. On real hardware, each AICore has physically separate UB/L0 memory.

### The Fix

**Solution:** Change `static` to `thread_local`:
```cpp
class NPUMemoryModel {
    // BEFORE: All threads share one instance
    static NPUMemoryModel& Instance() {
        static NPUMemoryModel instance;  // ← WRONG!
        return instance;
    }
    
    // AFTER: Each thread gets its own instance
    static NPUMemoryModel& Instance() {
        thread_local NPUMemoryModel instance;  // ← CORRECT!
        return instance;
    }
};
```

**Additional change:** Added `SetDefaultArch()` for configuring architecture before spawning worker threads:
```cpp
static Arch defaultArch_;  // Shared across threads (intentionally static)

static void SetDefaultArch(Arch arch) {
    defaultArch_ = arch;
}

// Worker threads auto-init with defaultArch_
void EnsureInitialized() {
    if (!initialized_) {
        Initialize(defaultArch_);
    }
}
```

**Commit:** `ddee24a` on branch `fix/npu_memory_model_thread_local`

---

## Final Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                    Correct Multi-Core Model                      │
├─────────────────────────────────────────────────────────────────┤
│                                                                  │
│  Main Thread                                                     │
│  ┌─────────────────────────────────────────────────────────────┐│
│  │  NPUMemoryModel::SetDefaultArch(A2A3);                      ││
│  │  // Spawn worker threads...                                  ││
│  └─────────────────────────────────────────────────────────────┘│
│                                                                  │
│  ┌──────────────┐  ┌──────────────┐       ┌──────────────┐      │
│  │  Thread 0    │  │  Thread 1    │  ...  │  Thread 23   │      │
│  │  (Core 0)    │  │  (Core 1)    │       │  (Core 23)   │      │
│  │              │  │              │       │              │      │
│  │ thread_local │  │ thread_local │       │ thread_local │      │
│  │ NPUMemory    │  │ NPUMemory    │       │ NPUMemory    │      │
│  │ ┌─────────┐  │  │ ┌─────────┐  │       │ ┌─────────┐  │      │
│  │ │UB 192KB │  │  │ │UB 192KB │  │       │ │UB 192KB │  │      │
│  │ │L1 512KB │  │  │ │L1 512KB │  │       │ │L1 512KB │  │      │
│  │ │L0 256KB │  │  │ │L0 256KB │  │       │ │L0 256KB │  │      │
│  │ └─────────┘  │  │ └─────────┘  │       │ └─────────┘  │      │
│  │   ISOLATED   │  │   ISOLATED   │       │   ISOLATED   │      │
│  └──────────────┘  └──────────────┘       └──────────────┘      │
│                                                                  │
│  Each thread has its own memory - just like real AICores!       │
│                                                                  │
└─────────────────────────────────────────────────────────────────┘
```

### Memory Sizes by Architecture

| Region | A2A3 (910B/910C) | A5 (950) |
|--------|------------------|----------|
| UB | 192KB | 256KB |
| L1 | 512KB | 512KB |
| L0A | 64KB | 64KB |
| L0B | 64KB | 64KB |
| L0C | 128KB | 256KB |

---

## Lessons Learned

### For Design

| Lesson | Description |
|--------|-------------|
| **Model the hardware accurately** | CPU sim should behave like real hardware, including memory isolation |
| **Consider multi-threading early** | Singleton patterns need careful thought for concurrent access |
| **Static vs thread_local** | Use `thread_local` when each thread needs isolated state |
| **Shared config, isolated state** | Configuration (arch) can be static; working buffers should be thread-local |

### For Testing

| Lesson | Description |
|--------|-------------|
| **Test with multiple cores** | Single-core tests passed but multi-core revealed the bug |
| **Test realistic workloads** | `paged_attention` with `block_dim=24` exposed concurrency issues |
| **Verify isolation** | Check that parallel operations don't corrupt each other's data |

### For Implementation

| Lesson | Description |
|--------|-------------|
| **Pointer indirection enables aliasing** | Changing array to pointer allowed runtime address redirection |
| **Fallback storage maintains compatibility** | `internalStorage_` means tiles work without explicit TASSIGN |
| **Region-based buffers match hardware** | UB/L1/L0A/B/C separation mirrors real NPU memory hierarchy |

---

## Summary

### Development Phases

| Phase | Commit | Description |
|-------|--------|-------------|
| 1. Design | - | Discussed aliasing approaches |
| 2. Implementation | `978846f` | NPUMemoryModel + pointer-based tiles |
| 3. Bug Discovery | - | Multi-core data corruption found |
| 4. Fix | `ddee24a` | `static` → `thread_local` |

### Key Files

```
include/pto/common/pto_tile.hpp    # TileDType as pointer
include/pto/cpu/NPUMemoryModel.hpp # Per-thread memory buffers
include/pto/cpu/TAssign.hpp        # TASSIGN redirects data_
```

### Branches

| Branch | Status | Description |
|--------|--------|-------------|
| `cpu_sim_tassign_tile_aliasing` | ✅ Merged (MR403) | Initial implementation |
| `fix/npu_memory_model_thread_local` | Pending MR | Multi-core fix |

---

## Conclusion

This journey demonstrates how iterative development can produce a working solution, but real-world usage (multi-core simulation) can reveal fundamental design issues. The key insights:

1. **Hardware modeling requires attention to isolation** - Each AICore has separate memory
2. **Singleton patterns need thread-safety analysis** - `static` vs `thread_local` matters
3. **Testing must cover realistic scenarios** - Single-core success doesn't guarantee multi-core correctness

The `thread_local` fix ensures the CPU simulator accurately models the memory isolation that exists on real Ascend NPU hardware, enabling correct simulation of multi-core kernels like paged attention.
