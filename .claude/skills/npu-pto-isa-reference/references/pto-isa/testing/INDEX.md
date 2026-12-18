# Testing Index

Testing patterns and guides for PTO-ISA development.

## Guides

| Guide | Description |
|-------|-------------|
| [TADD Tutorial](tadd-tutorial.md) | **Start here!** Build a TADD ST from scratch |
| [Testing Skill](skill.md) | Complete testing reference |
| [AscendC ST Guide](ascendc-st-guide.md) | **NEW!** Run AscendC TPipe/TQue tests alongside PTO |
| [CPU Simulator](cpu-sim.md) | CPU sim specific testing |
| [NPU Simulator](npu-sim.md) | NPU sim specific testing |
| [VPTO CA Sim](vpto-ca-sim-guide.md) | VPTO verification with CA sim |

## Quick Commands

### NPU Simulator (no hardware)
```bash
source /usr/local/Ascend/cann/set_env.sh
cd ~/pto-isa
python3 tests/script/run_st.py -r sim -v a3 -t tfillpad
```

### Manual Build (for custom cmake flags)
```bash
source /usr/local/Ascend/cann/set_env.sh
cd ~/pto-isa/tests/npu/a2a3/src/st
rm -rf build && mkdir build && cd build
cmake .. -DRUN_MODE=sim -DSOC_VERSION=Ascend910B3 -DTEST_CASE=tadd
make -j8
export LD_LIBRARY_PATH=$LD_LIBRARY_PATH:/usr/local/Ascend/cann/tools/simulator/Ascend910B3/lib
./bin/tadd --gtest_filter=TADDTest.case_half_16x256_16x256
```

### NPU Hardware
```bash
python3 tests/script/run_st.py -r npu -v a3 -t tfillpad
```

### CPU Simulator
```bash
cd ~/pto-isa/build
cmake .. -DCMAKE_BUILD_TYPE=Release
make -j$(nproc)
ctest -R TFILLPADTest
```

## PTO vs AscendC Comparison

Both patterns are tested in the repo:

| Kernel | Pattern | SCALAR Count | Description |
|--------|---------|--------------|-------------|
| `tadd` | PTO | **62** | Tile + Event |
| `tadd_asc` | AscendC | 366 | TPipe + TQue |

→ See [AscendC ST Guide](ascendc-st-guide.md) for details

## Test Case Checklist

When adding a new test case:

1. ✅ Add test in `main.cpp`
2. ✅ Add kernel in `*_kernel.cpp`
3. ✅ Add to `launchXXX<testKey>` switch
4. ✅ Add golden generator
5. ✅ Add template instantiations
6. ✅ **Update `gen_data.py`** (creates output directories!)

→ See [Testing Skill](skill.md) for details

## Common Issues

| Issue | Cause | Fix |
|-------|-------|-----|
| "Failed to get file" | Missing in gen_data.py | Add test case name to list |
| `libnpu_drv_camodel.so` not found | Missing LD_LIBRARY_PATH | Export simulator lib path |
| Linker error `rtDevBinaryRegister` | Wrong cmake flags | Add `-DRUN_MODE=sim -DSOC_VERSION=Ascend910B3` |
| Clang-format fails | Version mismatch | Use clang-format 10.0.x |
| max diff ≠ 0 | Logic error | Check golden generation |

## Naming Convention

```
case_<type>_GT_<rows>_<cols>_VT_<vrows>_<vcols>_BLK<n>_<loadpad>_<fillpad>[_INPLACE|_EXPAND]
```

Example: `case_float_GT_128_127_VT_128_160_BLK1_PADCUSTOM_NEG1_PADCUSTOM_NEG1`

- GT = Ground Truth (input) dimensions
- VT = Virtual Tile (output) dimensions
- BLK = Block count
- PAD values: PADMIN, PADMAX, PADCUSTOM_NEG1

## Cross-References

- → [TFILLPAD Instruction](../instructions/tfillpad.md)
- → [Memory Model](../architecture/memory-model.md)
- → [Journey: TFILLPAD Custom PadValue](../journeys/tfillpad-custom-padvalue.md)
