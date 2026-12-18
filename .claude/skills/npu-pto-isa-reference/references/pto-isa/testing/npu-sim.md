# NPU Simulator Testing

Testing on the Ascend NPU simulator (CANN camodel).

## When to Use

- Validating against hardware behavior
- Pre-silicon verification
- Performance estimation
- No physical NPU available but need accurate simulation

## Setup

```bash
source /usr/local/Ascend/cann/set_env.sh
```

## Running Tests

```bash
cd ~/pto-isa
python3 tests/script/run_st.py -r sim -v <arch> -t <test> --soc <soc_version>
```

| Flag | Options | Description |
|------|---------|-------------|
| `-r` | `sim`, `npu` | Run mode |
| `-v` | `a2`, `a3`, `a5` | Architecture version |
| `-t` | test name | Test to run |
| `--soc` | SOC name | Simulator SOC version (see below) |

### SOC Versions

**CRITICAL:** The default SOC `Ascend950PR_9599` does not exist in CANN 9.0. You MUST specify `--soc`:

| Architecture | SOC Version |
|-------------|-------------|
| A5 | `Ascend910_9599` |
| A3 | `Ascend910B1` |
| A2 | `Ascend910B1` |

Without `--soc`, you'll get:
```
ld.lld: error: unable to find library -lruntime_camodel
```

**Examples:**
```bash
# A3 simulator, tfillpad test
python3 tests/script/run_st.py -r sim -v a3 -t tfillpad --soc Ascend910B1

# A5 simulator, tadd test
python3 tests/script/run_st.py -r sim -v a5 -t tadd --soc Ascend910_9599

# A5 simulator, specific test case
python3 tests/script/run_st.py -r sim -v a5 -t tadd \
  -g "TADDTest.case_float_64x64_64x64_64x64_64x64" --soc Ascend910_9599
```

## Test Location

```
tests/npu/a2a3/src/st/testcase/<instruction>/
├── CMakeLists.txt
├── main.cpp              # GTest harness
├── <instruction>_kernel.cpp  # AICORE kernels
├── gen_data.py           # Directory creation (REQUIRED!)
└── README.md
```

## Build Output

```
tests/npu/a2a3/src/st/build/
├── bin/<test>            # Test executable
├── lib/lib<test>_kernel.so  # Kernel library
└── <TestName>.<case>/    # Output directories
    ├── input.bin
    ├── output.bin
    └── golden.bin
```

## Critical: gen_data.py

**Every test case must be listed in gen_data.py!**

```python
case_name_list = [
    "TFILLPADTest.case_float_GT_128_127_VT_128_128_BLK1_PADMAX_PADMAX",
    "TFILLPADTest.case_float_GT_128_64_VT_128_128_PADCUSTOM_NEG1",  # New!
]
```

Without this:
```
[ERROR] Failed to get file. Path = ../TFILLPADTest.case_xxx/golden.bin
```

## NPU-Specific Constraints

### Constexpr Requirements

NPU kernels require compile-time constants:

```cpp
// ❌ Won't work on NPU
PadValue pv = PadValueCustom(-1.0f);

// ✅ Works on NPU
constexpr PadValue PadCustomNeg1 = static_cast<PadValue>(0xBF80000000000001ULL);
```

### AICORE Functions

Functions marked `AICORE` run on device only:
- `isCustomPadValue()`
- `getCustomPadBits()`
- `GetPadValue<TileData>()`

Use raw bit operations in host code.

## Debugging

### View Kernel Output
```bash
# After test run
hexdump -C build/TFILLPADTest.case_xxx/output.bin | head -20
```

### Compare with Golden
```bash
diff <(hexdump build/.../output.bin) <(hexdump build/.../golden.bin)
```

### Check max diff
Look for in test output:
```
max diff: 0  ← PASS
max diff: 3.5  ← FAIL
```

## Common Issues

| Issue | Cause | Fix |
|-------|-------|-----|
| Missing libascend_hal.so | No hardware | Use `-r sim` |
| Directory not found | Not in gen_data.py | Add case name |
| Kernel build fails | Missing includes | Check CMakeLists.txt |

## Related

- → [CPU Simulator Testing](cpu-sim.md)
- → [Testing Skill](skill.md)
- → [Architecture Reference](../architecture/INDEX.md)
