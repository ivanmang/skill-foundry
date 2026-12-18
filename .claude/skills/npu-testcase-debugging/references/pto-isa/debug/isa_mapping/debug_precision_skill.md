# 1. A3 calog

## 1.1 Locate Log Directory Structure

After running a test, logs are generated in:

```
build/tests/st/<testcase>/
└── core0.veccore0.instr_log.dump        # Instruction retire log
└── core0.veccore0.instr_popped_log.dump # Instruction pop log
└── core0.veccore0.ub.rd_log.dump        # UB read log (hex dumps)
└── core0.veccore0.ub.wr_log.dump        # UB write log (hex dumps)
└── core0.biu.rd_log.dump                # Global memory(GM) read log(hex dumps)
└── core0.biu.wr_log.dump                # Global memory(GM) write log(hex dumps)

For vector-only testcase, TLOAD(MTE2 pipe) read the data from GM and write into UB buffer, then vector instruction(e.g, TADD/TSUB) read the data from UB buffer and then write into UB buffer after vector computation.
Finally, the TSTORE(MTE3 pipe) read the data from UB and then write out to GM.

### Instruction Mapping Table

See [pto_isa_a3_mapping.md](pto_isa_a3_mapping.md) for the full A3 PTO-ISA → A3 ISA → A3 CCE Instrisic mapping table.


## 1.2 Parse Instruction Logs for Latency

### Log Format

The `instr_log.dump` file contains cycle-by-cycle instruction execution:

```
[info] [CYCLE] (PC: 0x...) PIPE : (Binary: 0x...) (ID: NNNNNN) INSTR_NAME params
```

### Key Fields

| Field | Description |
|-------|-------------|
| `[CYCLE]` | Clock cycle when instruction issued/completed (10-digit) |
| `PC` | Program counter address |
| `Binary` | Instruction hex encoding |
| `ID` | Instruction sequence number |
| `PIPE` | Execution pipe: SCALAR, MTE2, RVECLD, RVECEX, RVECST |
| `INSTR_NAME` | A2A3 or A5 ISA Instructions |

## 1.3 Parse computation cycle
please get the instruction popped cycle from "core0.veccore0.instr_popped_log.dump" and retire cycle from "core0.veccore0.instr_log.dump" , then summarize the computation_cycls = retire_cycle - poped_cycle for each vector instruction usded.

### Example Retire Log Lines
```
[info] [00000692] (PC: 0x1131c484) VEC      : (Binary: 0x80400000) MOVEMASK  XN:X0=0xffffffffffffffff, Pos:0, Id:11
[info] [00000693] (PC: 0x1131c488) VEC      : (Binary: 0x80400080) MOVEMASK  XN:X0=0xffffffffffffffff, Pos:1, Id:12
[info] [00001934] (PC: 0x1131c510) VEC      : (Binary: 0x40c2108c) WAIT_FLAG  PIPE:MTE2, TRIGGER PIPE:VEC, FLAG ID:0, 
[info] [00002020] (PC: 0x1131c528) VEC      : (Binary: 0x8548228c) VADD  XD:X4=0x20000, XN:X2=0, XM:X5=0x10000, XT:X3=0x2000080808010101, Dtype:F16, Id:52
[info] [00002020] (PC: 0x1131c53c) VEC      : (Binary: 0x40a2068c) SET_FLAG  PIPE:VEC, TRIGGER PIPE:MTE3, FLAG ID:0, 
```

### Example Popped Log Lines
```
[info] [00000676] (PC: 0x1131c484) VEC      : (Binary: 0x80400000) MOVEMASK  XN:X0=0xffffffffffffffff, Pos:0, Id:11
[info] [00000677] (PC: 0x1131c488) VEC      : (Binary: 0x80400080) MOVEMASK  XN:X0=0xffffffffffffffff, Pos:1, Id:12
[info] [00001416] (PC: 0x1131c510) VEC      : (Binary: 0x40c2108c) WAIT_FLAG  PIPE:MTE2, TRIGGER PIPE:VEC, FLAG ID:0, 
[info] [00001935] (PC: 0x1131c528) VEC      : (Binary: 0x8548228c) VADD  XD:X4=0x20000, XN:X2=0, XM:X5=0x10000, XT:X3=0x2000080808010101, Dtype:F16, Id:52
[info] [00001936] (PC: 0x1131c53c) VEC      : (Binary: 0x40a2068c) SET_FLAG  PIPE:VEC, TRIGGER PIPE:MTE3, FLAG ID:0, 
```

### VEC Instruction Computation Cycles Summary

| #   | PC           | Instruction                    | Popped Cycle | Retire Cycle | Computation Cycles |
|-----|--------------|--------------------------------|--------------|--------------|---------------------|
|  1  | 0x1131c484   | MOVEMASK (Pos:0, Id:11)        |          676 |          692 |                  16 |
|  2  | 0x1131c488   | MOVEMASK (Pos:1, Id:12)        |          677 |          693 |                  16 |
|  3  | 0x1131c510   | WAIT_FLAG (MTE2→VEC, FLAG:0)   |         1416 |         1934 |                 518 |
|  4  | 0x1131c528   | VADD (Dtype:F16, Id:52)        |         1935 |         2020 |                  85 |
|  5  | 0x1131c53c   | SET_FLAG (VEC→MTE3, FLAG:0)    |         1936 |         2020 |                  84 |



# 2. A5 calog

See [pto_isa_a5_mapping.md](pto_isa_a5_mapping.md) for the full A5 PTO-ISA → A5 ISA → A5 CCE Instrisic mapping table.
## 2.1. Locate Log Directory Structure

After running a test, logs are generated in:

```
build/tests/st/<testcase>/
└── core0.veccore0.instr_log.dump        # Instruction retire log
└── core0.veccore0.instr_popped_log.dump # Instruction pop log
└── core0.veccore0.ub.rd_log.dump        # UB read log (hex dumps)
└── core0.veccore0.ub.wr_log.dump        # UB write log (hex dumps)
└── core0.biu.rd_log.dump                # Global memory(GM) read log(hex dumps)
└── core0.biu.wr_log.dump                # Global memory(GM) write log(hex dumps)
└── core0.veccore0.rvec_pv.dump          # vector function(VF) execution log(hex dumps), which log the data flow for VF  __VEC_SCOPE__ in "xxx_kernel.cpp"
└── core0.cubecore0.l1.rd_log.dump       # cube read L1 buffer and write into L0A or L0B call TEXTRACT
└── core0.cubecore0.l1.wr_log.dump       # cube read GM and write L1 using TLOAD, or vector read UB buffer and write L1 using TINSERT
└── core0.cubecore0.l0a.wr_log.dump      # cube write data to L0A using TEXTRACT 
└── core0.cubecore0.l0b.wr_log.dump      # cube write data to L0B using TEXTRACT
└── core0.cubecore0.l0a.rd_log.dump      # cube read L0A data to do MMAD(matrix multiplication)
└── core0.cubecore0.l0b.rd_log.dump      # cube read L0B data to do MMAD(matrix multiplication)
└── core0.cubecore0.l0c.wr_log.dump      # cube write the MMAD results to L0C 
```

## 2.2 Parse log for precision debugging
-- Step 1: read the testcase source code includes "xxx_kernel.cpp, main.cpp, gen_data.py". 
    For example: 'tests/npu/a5/src/st/testcase/<case_name>/tadd_kernel.cpp', 'tests/npu/a5/src/st/testcase/<case_name>/main.cpp', 'tests/npu/a5/src/st/testcase/<case_name>/gen_data.py'
-- Step 2: run the related ST to generate the dump logs, for example 'python3 tests/script/run_st.py -r sim -v a5 -t tadd -g TADDTest.case_float_64x64_64x64_64x64_64x64'
-- Step 3: read the PTO-ISA, A5 ISA, and A5 CCE Insrinsic to know about the mappings in 'pto_isa_a5_mapping.md'.
-- Step 4: read the '.instr_log.dump' log to check the data transfer and computation ISA id.
-- Step 5: read the '.biu.rd_log.dump' log to check the A5 ISA id, then check hex data with specified ISA id, to check the data load GM is same with the golden input data.
-- Step 6: read the '.ub.wr_log.dump' log to check the data write to UB is correct or not by checking the TLOAD mode specified kernel.

-- Step 7: read the '.rvec_pv.dump' log to check the VF instruction read and write data are correct or not.
-- Step 8: read the '.ub.rd_log.dump, .biu.wr_log.dump' log to check the TSOTRE which read UB and write to GM is correct or not.
-- Step 9: please summarize the whole steps into a python script of how to check the precision by give the testcase and dump log path, and dump the intermediate data in dump logs. 
   For example, TLOAD_biu_rd_<ISA id>.bin, TLOAD_ub_wr_<ISA id>.bin, TADD_ub_rd_<ISA id>.bin, TADD_ub_wr_<ISA id>.bin, TSTORE_biu_wr<ISA id>.bin.
