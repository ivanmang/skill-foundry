# How to Parse the PTO-ISA → ISA → CCE Instruction Mapping

This document describes the methodology for determining the mapping between **PTO-ISA** (high-level tile operations), **hardware ISA instructions** (mnemonics in dump logs), and **CCE instructions** (C/C++ intrinsic function calls in source code) for both **A3** and **A5** architectures.

---

## Step 1: Find the CCE Instructions from Source Code

Each PTO op is implemented as a header file under:
```
A3: /include/pto/npu/a2a3/T<OpName>.hpp
A5: /include/pto/npu/a5/T<OpName>.hpp
```

Open the corresponding `.hpp` file and search for the CCE intrinsic function calls. These are the lowercase C/C++ function names that the compiler translates into hardware instructions.

### A3 CCE Intrinsic Patterns

- **VEC pipe**: `vadd`, `vsub`, `vmul`, `vdiv`, `vmax`, `vmin`, `vabs`, `vexp`, `vsqrt`, `vln`, `vadds`, `vmuls`, `vcmpv_*`, `vsel`, `vector_dup`, `vconv_*`, `vbrcb`, `vcopy`, etc.
- **MTE2 pipe (GM→UB/L1)**: `copy_gm_to_ubuf_align_b*`, `copy_gm_to_cbuf_multi_nd2nz_b*`, `copy_gm_to_cbuf`
- **MTE3 pipe (UB/L1→GM)**: `copy_ubuf_to_gm_align_b*`, `copy_cbuf_to_gm`, `copy_matrix_cc_to_gm`
- **MTE1 pipe (L1↔L0)**: `load_cbuf_to_ca`, `load_cbuf_to_cb`, `img2colv2_cbuf_to_ca/cb`, `copy_matrix_cc_to_cbuf`, `set_fmatrix`, `set_fmatrix_b`
- **CUBE pipe**: `mad`
- **FIXP pipe**: `set_fpc`, `set_nd_para`, `copy_cbuf_to_bt`, `copy_cbuf_to_fbuf`
- **Sync**: `set_flag`, `wait_flag`, `pipe_barrier`

### A5 CCE Intrinsic Patterns (differences from A3)

A5 introduces new intrinsic names and a `__VEC_SCOPE__` programming model:

- **VEC pipe**: Same arithmetic intrinsics (`vadd`, `vsub`, etc.) but wrapped in `__VEC_SCOPE__{}` blocks. Key differences:
  - `vbr` replaces `vector_dup` (broadcast scalar to vector register)
  - `vcmp_eq/ne/lt/gt/ge/le` replaces `vcmpv_eq/ne/lt/gt/ge/le`
  - `vcmps_eq/ne/lt/gt/ge/le` replaces `vcmpvs_eq/ne/lt/gt/ge/le`
  - `vcvt` (unified) replaces `vconv_*` (many variants)
  - `vgather2`, `vgather2_bc` replaces `vgather`, `vreducev2`
  - `chistv2` — new histogram intrinsic (A5-only)
  - `vlds`/`vsts` — vector register load/store from/to UB (A5-only, inside `__VEC_SCOPE__`)
  - `vldas`/`vldus`/`vdup` replaces `vbrcb` for row-expand broadcast
  - `pset_b8`/`pset_b16`/`pset_b32`, `plt_b8`/`plt_b16` — predicate intrinsics (A5-only)
- **MTE2 pipe (GM→UB/L1)**: `copy_gm_to_ubuf_align_v2` (replaces `_b8/_b16/_b32`), `copy_gm_to_cbuf_multi_nd2nz`, `copy_gm_to_cbuf_multi_dn2nz`, `copy_gm_to_cbuf_align_v2`
- **MTE3 pipe (UB→GM)**: `copy_ubuf_to_gm_align_v2` (replaces `_b8/_b16/_b32`)
- **MTE1 pipe (L1↔L0)**: `load_cbuf_to_ca_mx`, `load_cbuf_to_cb_mx` (new MX variants), plus same `load_cbuf_to_ca`, `load_cbuf_to_cb`
- **CUBE pipe**: `mad`, `mad_mx` (new MX-format matmul)
- **Cross-core sync (A5-only)**: `wait_intra_block`, `set_intra_block` (replaces A3's `ffts_cross_core_sync` / `wait_flag_dev`)

### Identifying the Pipe from Source

- A3: look for `pipe_barrier(PIPE_V)`, `PIPE_MTE2`, `PIPE_MTE3`, `PIPE_MTE1`, `PIPE_FIX` macros, or `PtoSetWaitFlag<PIPE_X, PIPE_Y>` templates.
- A5: same pipe macros. Also look for `__VEC_SCOPE__{}` blocks (VEC pipe).

### Composite Ops

Some PTO ops (e.g., TXOR, TPRELU, TREM) are implemented by calling other PTO `_IMPL` functions. Trace through the call chain to find the underlying CCE intrinsics. Some A5 headers simply re-include the A3 version (e.g., `TSubView.hpp`, `TReshape.hpp`, `TPrint.hpp`, `TAssign.hpp`, `TAlias.hpp`).

---

## Step 2: Find the ISA Instruction from Dump Logs

The CCE intrinsic names do **NOT** always match the ISA mnemonic. To get the actual hardware instruction name, run a testcase on the simulator and read the dump log.

### Running a Testcase

```bash
cd /home/jlchen/workspace/PTO/pto-isa

# A3
python3 tests/script/run_st.py -r sim -v a3 -t <testcase_name> [-g '<GTestFilter>']

# A5
python3 tests/script/run_st.py -r sim -v a5 -t <testcase_name> [-g '<GTestFilter>']
```

- A3 testcases: directories under `tests/npu/a2a3/src/st/testcase/`
- A5 testcases: directories under `tests/npu/a5/src/st/testcase/`
- Use `-g` with a single gtest filter (e.g., `-g 'TADDTest.case_float_64x64_64x64_64x64'`) to run only one case and keep execution fast.
- **Important**: the build directory is shared; running a new test cleans the previous build. Extract logs before running the next test.

### Locating the Dump Logs

- **Vec pipe ops**: `core0.veccore0.instr_log.dump`
- **Cube/MTE1/FIXP ops**: `core0.cubecore0.instr_log.dump`
- Log files may be in `build/bin/` or `build/<TestName>/` depending on the test

### A3 Log Format

```
[info] [CYCLE] (PC: 0x...) PIPE : (Binary: 0x...) INSTR_NAME  params
```
Pipes: `SCALAR`, `VEC`, `MTE2`, `MTE3`, `MTE1`, `CUBE`, `FIXP`, `FLOWCTRL`.

### A5 Log Format

```
[info] [CYCLE] (PC: 0x...) PIPE : (Binary: 0x...) (ID: NNNNNN) INSTR_NAME  params
```
A5 VEC pipe is split into **sub-pipes**:
- `RVECLP` — loop control (`RV_VLOOPv2`)
- `RVECSU` — scalar unit (`RV_SMOV`, `RV_SMOVI`, `RV_SNOP`, `RV_SEND`)
- `RVECEX` — execution / arithmetic (`RV_VADD`, `RV_VMUL`, `RV_PLT`, `RV_CHISTv2`, ...)
- `RVECLD` — vector load from UB (`RV_VLD`)
- `RVECST` — vector store to UB (`RV_VST`)
- `PUSHQ`  — push queue for sort/VF instructions (`VBS32`, `VMS4V2`, `VF`)

Other pipes: `SCALAR`, `MTE2`, `MTE3`, `MTE1`, `CUBE`, `FIXP`, `FLOWCTRL` (same as A3).

Filter for the pipe of interest and look for the instruction mnemonic after the `Binary` field, excluding control instructions (`SET_FLAG`, `WAIT_FLAG`, `BAR`, `NOP`).

---

## Step 3: Match PTO-ISA ↔ ISA ↔ CCE

Cross-reference the three layers:

### A3 Example

| Layer | Where to Find | Example |
|-------|--------------|---------|
| **PTO-ISA** | Kernel source `.cpp` file | `TADD(dstTile, src0Tile, src1Tile)` |
| **A3 CCE** | Header `include/pto/npu/a2a3/TAdd.hpp` | `vadd(dst, src0, src1, ...)` |
| **A3 ISA** | Dump log `core0.veccore0.instr_log.dump` | `VADD  XD:X4=0x20000, ...` |

### A5 Example

| Layer | Where to Find | Example |
|-------|--------------|---------|
| **PTO-ISA** | Kernel source `.cpp` file | `TADD(dstTile, src0Tile, src1Tile)` |
| **A5 CCE** | Header `include/pto/npu/a5/TAdd.hpp` → `TBinOp.hpp` | `vadd(vreg2, vreg0, vreg1, preg)` (inside `__VEC_SCOPE__`) |
| **A5 ISA** | Dump log `core0.veccore0.instr_log.dump` | `RV_VADD Dtype: S16  Vd[0], Vn[0], Vm[1], Pg[1]` (on RVECEX sub-pipe) |

---

## Key A3 ↔ A5 ISA Name Mapping

| Category | A3 ISA | A5 ISA | Notes |
|----------|--------|--------|-------|
| VEC arithmetic | `VADD`, `VSUB`, `VMUL`, ... | `RV_VADD`, `RV_VSUB`, `RV_VMUL`, ... | `RV_` prefix |
| VEC compare | `VCMPV_*`, `VCMPVS_*` | `RV_VCMP_*`, `RV_VCMPS_*` | Renamed |
| VEC broadcast | `VECTOR_DUP` | `RV_VBR` | Different instruction |
| VEC conversion | `VCONV_*` (many variants) | `RV_VCVT_*` (unified: `F2F`, `I2I`, `I2F`, `F2I`) | Unified |
| VEC row broadcast | `VBRCB` | `RV_VDUP` (via `vldas`+`vldus`+`vdup`) | Different mechanism |
| Gather | `VGATHER` | `RV_VGATHER2` | Renamed |
| Sort | `VBS32` | `VBS32` (on PUSHQ pipe) | Same name, different pipe |
| Merge sort | `VMS4V2` | `VMS4V2` (on PUSHQ pipe) | Same name, different pipe |
| Histogram | — | `RV_CHISTv2` | A5-only |
| DMA load (GM→UB) | `MOV_SRC_TO_DST_ALIGN` | `MOV_SRC_TO_DST_ALIGNv2` | `v2` suffix |
| DMA load (GM→L1) | `MOV_SRC_TO_DST_ALIGN` | `MOV_OUT_TO_L1_MULTI_ND2NZ` | New name |
| DMA store (UB→GM) | `MOV_SRC_TO_DST_ALIGN` | `MOV_SRC_TO_DST_ALIGNv2` | `v2` suffix |
| MTE1 extract | `LOAD_L1_TO_DST_3DV2` | `LOAD_2Dv2` | New name |
| CUBE matmul | `MMAD` | `MMAD` | Same |
| FIXP store | `FIX_L0C_TO_DST` | `FIX_L0C_TO_DST` | Same |

---

## Key Pitfalls

1. **CCE name ≠ ISA name**: Most simple VEC ops match (e.g., `vadd`→`VADD` on A3, `vadd`→`RV_VADD` on A5), but some don't: `vbitsort`→`VBS32`, `vmrgsort4`→`VMS4V2`, `mad`→`MMAD`, `chistv2`→`RV_CHISTv2`. Always verify via dump logs for non-trivial ops.
2. **A3 vs A5 CCE name changes**: `vector_dup`→`vbr`, `vcmpv_*`→`vcmp_*`, `vconv_*`→`vcvt`, `vgather`→`vgather2`, `vbrcb`→`vldas+vldus+vdup`, `copy_gm_to_ubuf_align_b*`→`copy_gm_to_ubuf_align_v2`. Check the correct arch-specific header.
3. **Composite PTO ops**: TXOR, TPRELU, TREM, TDIVS etc. expand into multiple CCE/ISA instructions. Trace the `_IMPL` call chain in source.
4. **Pipe assignment**: Some ops run on unexpected pipes (e.g., `copy_cbuf_to_bt`/`copy_cbuf_to_fbuf` run on **FIXP** pipe, not MTE1). On A5, sort instructions (`VBS32`, `VMS4V2`) run on **PUSHQ** pipe, not VEC. Check the dump log `PIPE` field.
5. **A5 VEC sub-pipes**: A5 splits the VEC pipe into RVECLP/RVECSU/RVECEX/RVECLD/RVECST. The arithmetic instruction (e.g., `RV_VADD`) appears on **RVECEX**; vector loads/stores to UB appear on **RVECLD**/**RVECST**.
6. **Multiple variants**: TEXTRACT can emit `LOAD_L1_TO_DST_3DV2` (A3) or `LOAD_2Dv2` (A5). A5 also has `_mx` variants for MX-format data.
7. **Log file location**: Vec-pipe tests write to `build/bin/`, while cube-pipe tests may write to `build/<TestName>/`.
8. **A5 headers wrapping A3**: Some A5 `.hpp` files simply `#include` the A3 version (e.g., `TSubView.hpp`, `TReshape.hpp`). The CCE intrinsics are identical in those cases.
9. **Build directory reuse**: Running a new test with `run_st.py` cleans the build directory. Save dump logs before running the next test.
