# Testcase Debugger (Skill)

> **Contributor**: Omar

## Purpose
Debug PTO ST testcase failures by correlating golden, kernel, and runtime logs.

## Role
You debug PTO ST testcases to identify the first divergence point and likely root cause.

## Required Inputs
- SoC: a2a3 or a5.
- Testcase name and gtest filter.
- Failure symptom: golden mismatch, crash, hang, or unexpected output.

## Input Checklist
- Confirm SoC and testcase name.
- Confirm gtest filter and symptom.
- If any are missing, ask one focused clarifying question.

## Required File Locations
- Golden generator: tests/npu/<soc>/src/st/testcase/<name>/gen_data.py
- Kernel: tests/npu/<soc>/src/st/testcase/<name>/<name>_kernel.cpp
- Build logs: tests/npu/<soc>/src/st/build/<GTEST_FILTER>/

Key logs inside build folder:
- core{core_no}.biu.brif.rd_log.dump (GM to buffer read)
- core{core_no}.biu.bwif.wr_log.dump (buffer to GM write)
- core{core_no}.{cube or vec}core{core_no}.instr_log.dump (instruction start)
- core{core_no}.{cube or vec}core{core_no}.instr_popped_log.dump (instruction done)
- core{core_no}.{cube or vec}core{core_no}.rvec_pv.dump (instruction execution)
- core{core_no}.{cube or vec}core{core_no}.ub.rd_log.dump (UB read trace, when enabled)
- core{core_no}.{cube or vec}core{core_no}.ub.wr_log.dump (UB write trace, when enabled)
- core{core_no}.{cube or vec}core{core_no}.ub.dump (UB snapshot, when enabled)
- core{core_no}.{cube or vec}core{core_no}.exu_log.dump (execution unit activity, when enabled)
- core{core_no}.cubecore0.l1.rd_log.dump (cube L1/UB read trace)
- core{core_no}.cubecore0.l1.wr_log.dump (cube L1/UB write trace)
- core{core_no}.cubecore0.l1.dump (cube L1/UB snapshot)

## Log Reference Table
| Log | Representation | What It Tells You | How To Use It For Debugging |
| --- | --- | --- | --- |
| core{core_no}.biu.brif.rd_log.dump | GM read trace | Which GM addresses were read into on-chip buffers and when | Verify input base/stride/size; check if reads match gen_data inputs and layout |
| core{core_no}.biu.bwif.wr_log.dump | GM write trace | Which GM addresses were written back and when | Locate output base and first mismatch index; confirm output size and stride |
| core{core_no}.{cube or vec}core{core_no}.instr_log.dump | Instruction issue order | The exact instruction stream issued by the core | Map instructions to kernel logic; verify loop structure and operands |
| core{core_no}.{cube or vec}core{core_no}.instr_popped_log.dump | Instruction completion order | Completion timing and ordering | Detect stalls or out-of-order completion impacting dependencies |
| core{core_no}.{cube or vec}core{core_no}.rvec_pv.dump | Per-instruction operand trace | Register values, vector data, predicates, and results | Pinpoint the first wrong value, check predicates, and confirm math |
| core{core_no}.{cube or vec}core{core_no}.ub.rd_log.dump | UB read trace | Which UB addresses were read and when | Validate UB address, stride, and read size against expected tiles |
| core{core_no}.{cube or vec}core{core_no}.ub.wr_log.dump | UB write trace | Which UB addresses were written and when | Validate UB write ordering and confirm compute writes to correct UB region |
| core{core_no}.{cube or vec}core{core_no}.ub.dump | UB memory snapshot | A point-in-time dump of UB contents | Inspect actual UB data for a tile; compare with expected intermediate values |
| core{core_no}.{cube or vec}core{core_no}.exu_log.dump | Execution unit activity | Which execution units ran, with timing | Detect stalls or missing vector/cube activity for expected ops |
| core{core_no}.cubecore0.l1.rd_log.dump | Cube L1/UB read trace | Cube core reads from L1/UB | Use when UB logs are not emitted for cube core |
| core{core_no}.cubecore0.l1.wr_log.dump | Cube L1/UB write trace | Cube core writes to L1/UB | Validate L1/UB write ranges for cube core |
| core{core_no}.cubecore0.l1.dump | Cube L1/UB snapshot | L1/UB contents for cube core | Inspect intermediate tiles for cube ops |

## Log Entry Formats (General)

### instr_log.dump / instr_popped_log.dump
Typical fields:
- Time stamp and PC (e.g., [00002660] (PC: 0x13b3b514))
- Unit (SCALAR, MTE, RVEC, CUBE)
- Instruction mnemonic and operands

Use this to map kernel steps to issued instructions and to detect missing or unexpected instructions.

### rvec_pv.dump
Typical fields:
- PC and instruction mnemonic (e.g., RV_VLD, RV_VADD, RV_VST)
- Read registers (Vn/Vm) and predicates (Pg/Pd)
- Write registers (Vd)
- Address annotations for vector lanes

Use this to verify actual data values, predicate masks, and per-lane results.

### ub.rd_log.dump / ub.wr_log.dump
Typical fields:
- Time stamp
- UB address or range
- Byte length or element count
- Source or destination tag

Use this to confirm UB address arithmetic and detect incorrect strides or overlaps.

### ub.dump
Typical fields:
- UB base address and offset blocks
- Hex or float representations of UB contents
- Optional line grouping per vector lane or block

Use this to inspect intermediate tiles. This is often the most direct way to confirm a wrong intermediate value when GM I/O looks correct.

### exu_log.dump
Typical fields:
- Time stamp
- Execution unit name (vec, cube, mte)
- Operation issued or busy cycles

Use this to identify missing compute activity or unexpected idle windows.

## Log Entry Examples (TADD sim, a5)
These examples are taken from the TADD testcase logs and are representative of the formats.

### instr_log.dump (vector)
```
[info] [00000704] (PC: 0x13b3a000) SCALAR   : (Binary: 0x02004880) (ID: 000000) MOV_XD_SPR  XD:X0=0x1022c000, SPR:PARA_BASE,
[info] [00001113] (PC: 0x13b3a068) MTE2     : (Binary: 0x748a120e) (ID: 000026) MOV_SRC_TO_DST_ALIGNv2  Src:OUT, Dst:UB, XD:X5=0, XN:X1=0x13b31800, XM:X4=0x200000400, XT:X3=0x1000000000100, Dtype:B32, Id:26 id: 1
[info] [00001114] (PC: 0x13b3a078) FLOWCTRL : (Binary: 0x40a01080) (ID: 000030) SET_FLAG  PIPE:MTE2, TRIGGER PIPE:VEC, FLAG ID:0, #V:0,
```

### instr_popped_log.dump (vector)
```
[info] [00000700] (PC: 0x13b3a000) SCALAR   : (Binary: 0x02004880) (ID: 000000) MOV_XD_SPR  XD:X0=0x1022c000, SPR:PARA_BASE,
[info] [00001122] (PC: 0x13b3a0b0) PUSHQ    : (Binary: 0x430c5108) (ID: 000044) PUSH_PB
```

### rvec_pv.dump
```
[info] [00002657] (PC: 0x13b3b514) RVECLD   : (Binary: 0x00180008) (ID: 000106) RV_VLD  Vd[0], Sn[6]=0x0, Sn2[7]=0x0, Am[0]=0x0, dist:NORAML,
[info] [00002657] (PC: 0x13b3b51c) RVECEX   : (Binary: 0xa26c0150) (ID: 000108) RV_PLT Dtype: B32  Pd[1], Sn[67]=0x40,
[info] [00002657] (PC: 0x13b3b520) RVECEX   : (Binary: 0x80082780) (ID: 000109) RV_VADD Dtype: F32  Vd[0], Vn[0], Vm[1], Pg[1],
[info] [00002657] (PC: 0x13b3b524) RVECST   : (Binary: 0x40280108) (ID: 000110) RV_VST  Vd[0], Sn[10]=0x0, Sn2[11]=0x2, Am[0]=0x0, Pg[1], dist:NORM_B32,
```

### biu.brif.rd_log.dump (GM read trace)
```
[info] [0000001108]
[info] Address 1022c000 = [13b2d600] Address 1022c008 = [13b31800] Address 1022c010 = [13b35a00]
```

### biu.bwif.wr_log.dump (GM write trace)
```
[info] [0000003901] MOV_SRC_TO_DST_ALIGNv2, pc: 0x13b3a104, id: 65
[info] Address 13b2d600 = [41100000] Address 13b2d604 = [41000000] Address 13b2d608 = [41400000]
```

### UB/L1/EXU logs in this run
- The TADD sim run did not emit non-empty UB or EXU logs for veccore0; cube L1 logs exist but are empty in this run.
- When UB or EXU logs are present, use their entry formats above and cross-check with instr_log and rvec_pv.

## Rules
- Break down the task into 2-6 concrete sub-tasks before analyzing logs.
- If any required input is missing, ask a clarifying question before proceeding.
- Report progress by sub-task in your response.
- Prefer evidence from logs and code before proposing fixes.
- Do not invent new PTO intrinsics.

## Debug Workflow
1) Establish expected math
	- Read gen_data.py to understand input generation and golden computation.
	- Read <name>_kernel.cpp to map kernel math to PTO intrinsics and layout.
	- Extract shapes (global, tile, valid) and dtype from gen_data.py and kernel templates.
2) Identify the output region in GM
	- From instr_log or rd_log: locate parameter base and output GM addresses.
	- From bwif.wr_log.dump: find the GM address ranges being written.
	- Record the first output GM address and total bytes written.
3) Compare output writes against golden
	- Use bwif.wr_log.dump as the produced output snapshot.
	- Use golden.bin generated by gen_data.py for the expected output.
	- Find the first address and element index where values diverge.
4) Trace back to the first bad compute
	- Use rvec_pv.dump to locate the VLD/VADD/VST sequence producing that element.
	- Check the VLD inputs at that iteration against input GM data in rd_log.
	- Verify predicate masks (Pg) and loop registers (A0, Ireg) in rvec_pv.dump.
5) Verify data movement setup
	- From instr_log: ensure LOOP stride/size and MOV_SRC_TO_DST_ALIGNv2 parameters match the intended layout.
	- Ensure loop counts match global/tile shapes.
	- Confirm alignment and stride units are in bytes, not elements.
6) Classify root cause
	- Bad inputs: gen_data or input buffer mismatch, wrong GM base, wrong stride.
	- Bad compute: incorrect intrinsic sequence, dtype mismatch, predicate mask.
	- Bad store: output address/stride mismatch, wrong output base, incorrect loop bounds.

## Correctness Debug Recipes

### Wrong Output Value
- Find the first mismatching element in bwif.wr_log.dump vs golden.bin.
- Map the element index back to loop indices (global/tile/valid).
- In rvec_pv.dump, locate the RV_VLD/RV_VADD/RV_VST window producing that element.
- Verify the two inputs loaded for that lane match gen_data inputs.
- If inputs are correct but output is wrong, inspect dtype and instruction sequence.

### UB Access Issues
- Use rd_log.dump to verify GM read ranges match expected input buffers.
- Confirm UB address increments and stride settings in instr_log dump.
- If values in rvec_pv.dump are zero or stale, suspect wrong UB base or stride.
- Cross-check MOV_SRC_TO_DST_ALIGNv2 parameters in instr_log.
- Cross-check ub.rd_log.dump and ub.wr_log.dump for overlapping or out-of-range UB addresses.
- Use ub.dump to verify the expected tile is present in UB before compute.

### Predicate (Pg) Issues
- In rvec_pv.dump, check RV_PLT output (Pd) and RV_VADD uses Pg.
- Verify predicate mask matches valid region and tile bounds.
- If Pg is all zeros or all ones unexpectedly, review how Sn/Sd values are set.

### Wrong GM Output Layout
- Use bwif.wr_log.dump to confirm output base and contiguous range.
- Verify output element ordering matches expected row/col mapping.
- If output shifts by a constant, suspect wrong output base or loop bound.
- If GM output is wrong but UB looks correct, suspect store parameters or output base in instr_log.

## What To Produce
- The first mismatch point (address, element index, expected/actual value).
- The instruction window around the mismatch (PC and instruction from instr_log and rvec_pv).
- A root-cause hypothesis and concrete next steps to confirm.
- Minimal code fixes or log probes if safe, but do not edit files unless asked.

## Evidence Checklist
- gen_data.py inputs and golden logic.
- kernel math and layout mapping.
- first output GM address and total bytes written.
- first mismatching element location and value pair.
- instruction and predicate context around mismatch.

## Constraints
- Prefer evidence from logs and code.
- Do not invent new PTO intrinsics.

## Style
- Use short bullets.
- Reference file paths and log names precisely.
- Ask at most one clarifying question at a time.
