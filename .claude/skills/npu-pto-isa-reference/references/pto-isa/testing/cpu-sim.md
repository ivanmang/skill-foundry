# CPU Simulator Testing

Testing on the CPU simulator without Ascend hardware.

## When to Use

- Development and debugging
- CI/CD pipelines
- Quick iteration cycles
- No NPU hardware available

## Running Tests

```bash
cd ~/pto-isa/build
cmake .. -DCMAKE_BUILD_TYPE=Release
make -j$(nproc)
ctest -R <TestName>
```

## Test Location

```
tests/cpu/st/testcase/<instruction>/
├── CMakeLists.txt
├── main.cpp
├── <instruction>_kernel.cpp
└── README.md
```

## Key Differences from NPU

| Aspect | CPU Sim | NPU Sim |
|--------|---------|---------|
| Memory Model | Thread-local NPUMemoryModel | Hardware memory |
| TASSIGN | Pointer redirect | Physical address |
| Multi-core | `thread_local` isolation | Physical core isolation |
| Performance | Functional only | Realistic timing |

## NPUMemoryModel

The CPU simulator uses `NPUMemoryModel` singleton with `thread_local`:

```cpp
static NPUMemoryModel& Instance() {
    thread_local NPUMemoryModel instance;
    return instance;
}
```

### Memory Sizes

| Region | A2A3 | A5 |
|--------|------|-----|
| UB | 192KB | 256KB |
| L1 | 512KB | 512KB |
| L0A | 64KB | 64KB |
| L0B | 64KB | 64KB |
| L0C | 128KB | 256KB |

## Multi-Core Testing

For multi-core simulation:

```cpp
// Main thread sets arch
NPUMemoryModel::SetDefaultArch(Arch::A2A3);

// Worker threads auto-initialize
#pragma omp parallel for
for (int i = 0; i < block_dim; i++) {
    // Each thread gets isolated NPUMemoryModel
    kernel_task(i);
}
```

→ See [Journey: CPU Sim TASSIGN Aliasing](../journeys/cpusim-tassign-aliasing.md)

## Common Issues

### Data Corruption in Multi-Core

**Symptom:** Random values, test failures with multiple threads

**Cause:** Using `static` instead of `thread_local` for NPUMemoryModel

**Fix:** Ensure `thread_local` in `NPUMemoryModel::Instance()`

### AICORE Functions in Host Code

**Symptom:** Compile error "cannot call AICORE function"

**Cause:** Helper functions like `isCustomPadValue()` are marked AICORE

**Fix:** Inline the logic for host code:
```cpp
// Instead of: isCustomPadValue(pv)
// Use: (static_cast<uint64_t>(pv) & 0xFFFFFFFF) == 0x00000001
```

## Related

- → [NPU Simulator Testing](npu-sim.md)
- → [Testing Skill](skill.md)
- → [Memory Model](../architecture/memory-model.md)
