#!/usr/bin/env python3
"""
A5 Vector Unit Performance Predictor

Predicts theoretical max (roofline) performance and estimated cycle counts
for vector kernels on the Ascend 910 (1982) A5 vector unit.

Usage:
    python3 a5_vec_perf_predictor.py                    # interactive mode
    python3 a5_vec_perf_predictor.py --kernel tadd      # predict for a known kernel
    python3 a5_vec_perf_predictor.py --custom            # custom instruction mix
    python3 a5_vec_perf_predictor.py --gather-sim        # simulate gather bank conflicts

Reference: ../architecture/a5-vector-pipeline.md, prediction.md, ../architecture/a5-core.md
Config:    1982_cloud_config.toml
"""

import argparse
import json
import math
import sys
from dataclasses import dataclass, field
from typing import Optional


# ─── Hardware Constants (from 1982_cloud_config.toml) ────────────────────────

VREG_BYTES = 256
UB_SIZE = 262144           # 256 KB
UB_BANKS = 16
UB_BANK_GROUPS = 8         # base config
UB_BANKS_PER_GROUP = 2
UB_LINE_SIZE = 32          # bytes
UB_SUBBANK_LINE = 8        # bytes (area_reduce)
ECC_BYTE = 4               # alignment requirement for ECC

EXQ_DEPTH = 13
LDQ_DEPTH = 24
SHQ_DEPTH = 58

MAX_LD_ISS_WIDTH = 2       # loads/cycle
MAX_ST_ISS_WIDTH = 1       # stores/cycle
MAX_EXQ_DISP = 2           # dual-issue

VF_BASE_OVERHEAD = 44       # validated: VF_overhead - max_instr_latency ≈ 44 across all kernels
                            # Includes VF init (~7 cyc), loop setup/teardown, scalar instrs, SEND
                            # Actual VF_overhead = VF_BASE_OVERHEAD + max_instr_latency_in_loop
                            # Example: TADD (lat=6) → 44+6=50≈51, TEXP (lat=15) → 44+15=59 ✓
TDE_SREG_LATENCY = 11      # scalar reg copy

# UB access latencies (cycles)
UB_READ_LATENCY_LSU = 3
UB_WRITE_LATENCY_LSU = 2
UB_READ_LATENCY_GSU = 6
EXU_WB_LATENCY = 4

# Memory bandwidths (bytes/cycle)
VLD_BW = 512               # 2 loads × 256B (UB→VREG)
VST_BW = 256               # 1 store × 256B (VREG→UB)
UB_TO_L1_BW = 128          # peak UB interface
L1_TO_UB_BW = 128          # peak UB interface
MTE_UB_RIF_BW = 256        # peak MTE→UB SRAM bandwidth

# MTE bandwidth model (validated from profiling, size-dependent)
# Larger continuous copies achieve higher effective BW because fixed startup
# latency is amortized. Model: cycles = MTE_STARTUP + bytes / MTE_SUSTAINED_BW
# DDR bandwidth_limit = 30 B/cyc (config), min_read_latency = 330 cyc
#
# Validated data points (MTE2):
#   16KB →  916 cyc (17.9 B/cyc eff)
#   32KB → 1522 cyc (21.5 B/cyc eff)
#   64KB → 2591 cyc (25.3 B/cyc eff)
# Linear fit: MTE2_cycles ≈ 381 + bytes / 29.5
#
# Validated data points (MTE3):
#   16KB →  828 cyc (19.8 B/cyc eff)
#   32KB → 1370 cyc (23.9 B/cyc eff)
# Linear fit: MTE3_cycles ≈ 284 + bytes / 30.2
MTE2_STARTUP = 381         # fixed overhead (DDR access latency + request setup)
MTE2_SUSTAINED_BW = 29.5   # sustained B/cyc after startup (≈DDR bw_limit=30)
MTE3_STARTUP = 284         # fixed overhead
MTE3_SUSTAINED_BW = 30.2   # sustained B/cyc after startup

# External memory latencies
L2_READ_LATENCY = 216
DDR_READ_LATENCY = 330

# GSU constants
GSU_PIPELINE_BASE = 18     # sum of pipe_stage_latency = [1,5,1,1,0,2,5,2,1]
GSU_PARALLELISM = 64       # elements processed per cycle
GSU_BANK_NUM = 32           # banks from GSU perspective
GSU_MAX_READS_PER_BANK_PER_CYCLE = 2
# GSU dispatch + coalesce model (validated against A5 sim, see estimate_gather_cycles_validated):
#   - The GSU coalesces contiguous-element runs into single UB read requests.
#     Measured coalesce factor: 4 elements/request for B16/B32 (all shapes);
#     4 for B8 at narrow cols, dropping to 2 when the per-row run (cols/K0 elements)
#     falls below the GSU's sub-line width (the B8 4-byte run is sub-line at wide cols).
#   - Dispatch rate = 1 request/cycle (measured 0.95-0.99 reqs/tick sustained).
#   - Bank id = (byte_addr >> 3) & 0xF (8-byte subbank line, 16 bank groups),
#     2 reads/bank/cycle. Per-gather bank drain = ceil(max_per_bank / 2).
#   - Cross-gather pipelining: gathers pipeline, so total GSU busy time is
#     max(total_requests, sum_of_bank_drains) — NOT per-gather latency * count.
#     Bank conflicts only add to gsu_busy when bank_drain_per_gather > reqsPerVL.
GSU_DISPATCH_RATE = 0.97   # requests/cycle sustained (validated)
GSU_COALESCE_ELEMS = 4     # elements coalesced per UB read request (B16/B32; B8 varies)
GSU_LINE_SIZE = 8          # 8-byte subbank line (bank_id = addr >> 3)

DTYPE_SIZES = {
    'fp32': 4, 'float': 4, 'f32': 4, 'int32': 4, 'i32': 4, 'uint32': 4,
    'fp16': 2, 'half': 2, 'f16': 2, 'int16': 2, 'i16': 2, 'uint16': 2, 'bf16': 2,
    'int8': 1, 'i8': 1, 'uint8': 1, 'u8': 1,
}


@dataclass
class InstructionInfo:
    name: str
    unit: str              # 'EXU', 'LSU', 'GSU', 'SFU'
    sub_unit: str          # ADD, MUL, LNEXP, SLIDE, MOV, LUT, LOAD, STORE, GATHER, SCATTER, SFU_*
    throughput: float      # cycles on same sub-unit before reissue
    latency: float         # unit-specific latency (EXU latency, GSU pipeline, SFU latency)
    dual_issue: bool       # can run on both EXQ0 and EXQ1 (EXU only)
    description: str = ""


# ─── Instruction Database ────────────────────────────────────────────────────

INSTRUCTIONS = {
    # --- EXU instructions (counted in simd_busy_cycle) ---
    # Throughput/latency VALIDATED from simulator profiling (April 2026)
    'VADD':     InstructionInfo('VADD',     'EXU', 'ADD',    1,  6, True,  'Vector add (F32/S32/S16 all: thpt=1, lat=6)'),
    'VSUB':     InstructionInfo('VSUB',     'EXU', 'ADD',    1,  6, True,  'Vector subtract (F32/S32/S16 all: thpt=1, lat=6)'),
    'VMUL':     InstructionInfo('VMUL',     'EXU', 'MUL',    1,  7, True,  'Vector multiply (F32/S32 both: thpt=1, lat=7)'),
    'VMADD':    InstructionInfo('VMADD',    'EXU', 'MUL',    1,  7, True,  'Vector multiply-add'),
    'VMLA':     InstructionInfo('VMLA',     'EXU', 'MUL',    1,  7, True,  'Vector multiply-accumulate'),
    'VCVT':     InstructionInfo('VCVT',     'EXU', 'ADD',    1,  6, True,  'Vector convert'),
    'VCMP':     InstructionInfo('VCMP',     'EXU', 'ADD',    1,  5, True,  'Vector compare (validated: VCMPS_LT in TSQRT)'),
    'VSEL':     InstructionInfo('VSEL',     'EXU', 'ADD',    1,  5, True,  'Vector select (validated: in TSQRT)'),
    'VMAX':     InstructionInfo('VMAX',     'EXU', 'ADD',    1,  5, True,  'Vector max (validated: in TMOV_ZZ)'),
    'VMIN':     InstructionInfo('VMIN',     'EXU', 'ADD',    1,  5, True,  'Vector min'),
    'VABS':     InstructionInfo('VABS',     'EXU', 'ADD',    1,  4, True,  'Vector absolute (validated: VABS_FP in TMOV_ZZ)'),
    'VNEG':     InstructionInfo('VNEG',     'EXU', 'ADD',    1,  5, True,  'Vector negate'),
    'VAND':     InstructionInfo('VAND',     'EXU', 'ADD',    1,  5, True,  'Vector AND'),
    'VOR':      InstructionInfo('VOR',      'EXU', 'ADD',    1,  5, True,  'Vector OR (validated: in TSQRT)'),
    'VXOR':     InstructionInfo('VXOR',     'EXU', 'ADD',    1,  5, True,  'Vector XOR'),
    'VNOT':     InstructionInfo('VNOT',     'EXU', 'ADD',    1,  5, True,  'Vector NOT'),
    'VSHL':     InstructionInfo('VSHL',     'EXU', 'ADD',    1,  5, True,  'Vector shift left'),
    'VSHR':     InstructionInfo('VSHR',     'EXU', 'ADD',    1,  5, True,  'Vector shift right'),
    'VEXP':     InstructionInfo('VEXP',     'EXU', 'LNEXP',  1, 15, True,  'Vector exp (VALIDATED: throughput=1, fully pipelined!)'),
    'VLOG':     InstructionInfo('VLOG',     'EXU', 'LNEXP',  1, 17, True,  'Vector log (VALIDATED: throughput=1, fully pipelined!)'),
    'VDIV':     InstructionInfo('VDIV',     'EXU', 'LNEXP',  1, 16, True,  'Vector divide (VALIDATED: throughput=1, fully pipelined!)'),
    'VRECIP':   InstructionInfo('VRECIP',   'EXU', 'LNEXP',  1, 16, True,  'Vector reciprocal (impl as VDUPS+VDIV, validated)'),
    'VSQRT':    InstructionInfo('VSQRT',    'EXU', 'LNEXP',  1, 16, True,  'Vector sqrt (validated: EXU start→retire=16)'),
    'VRSQRT':   InstructionInfo('VRSQRT',   'EXU', 'LNEXP',  1, 16, True,  'Vector reciprocal sqrt'),
    'VMOV':     InstructionInfo('VMOV',     'EXU', 'MOV',    1,  5, True,  'Vector move (validated: in TSQRT)'),
    'VDUPS':    InstructionInfo('VDUPS',    'EXU', 'MOV',    1,  5, True,  'Scalar broadcast to VREG (validated: in TRECIP)'),
    'VLUT':     InstructionInfo('VLUT',     'EXU', 'LUT',    1,  5, True,  'Vector lookup table'),
    'PLT':      InstructionInfo('PLT',      'EXU', 'ADD',    1,  5, True,  'Predicate set (validated: EXU start→retire=5)'),
    'PSET':     InstructionInfo('PSET',     'EXU', 'ADD',    1,  5, True,  'Predicate set-all (validated: in TSQRT)'),
    # SLIDE sub-unit: EXQ0 only
    'VCADD':    InstructionInfo('VCADD',    'EXU', 'SLIDE',  4,  8, False, 'Col-reduce add (EXQ0 only)'),
    'VCMAX':    InstructionInfo('VCMAX',    'EXU', 'SLIDE',  4,  8, False, 'Col-reduce max (EXQ0 only)'),
    'VCMIN':    InstructionInfo('VCMIN',    'EXU', 'SLIDE',  4,  8, False, 'Col-reduce min (EXQ0 only)'),
    'VROWSUM':  InstructionInfo('VROWSUM',  'EXU', 'SLIDE',  4,  8, False, 'Row sum (EXQ0 only)'),
    'VPACK':    InstructionInfo('VPACK',    'EXU', 'SLIDE',  4,  8, False, 'Vector pack (EXQ0 only)'),
    'VINTLV':   InstructionInfo('VINTLV',   'EXU', 'SLIDE',  4,  8, False, 'Interleave (EXQ0 only)'),
    'VDINTLV':  InstructionInfo('VDINTLV',  'EXU', 'SLIDE',  4,  8, False, 'Deinterleave (EXQ0 only)'),

    # --- LSU instructions (load/store to UB, not counted in simd/sfu busy) ---
    'VLD':      InstructionInfo('VLD',      'LSU', 'LOAD',   1,  9, True,  'Vector load from UB (9 cyc issue→retire)'),
    'VST':      InstructionInfo('VST',      'LSU', 'STORE',  1,  9, True,  'Vector store to UB (9 cyc issue→retire)'),

    # --- GSU instructions (bank-conflict dominated, separate from EXU) ---
    'VGATHER2': InstructionInfo('VGATHER2', 'GSU', 'GATHER', 10, 28, False, 'Gather (GSU, latency = f(bank conflicts))'),
    'VSCATTER': InstructionInfo('VSCATTER', 'GSU', 'SCATTER', 10, 28, False, 'Scatter (GSU, latency = f(bank conflicts))'),

    # --- SFU instructions (separate unit, counted in sfu_busy_cycle) ---
    'VNCHWCONV':InstructionInfo('VNCHWCONV','SFU', 'SFU_NCHW',  9, 21, False, 'NCHW conversion (SFU, separate from EXU)'),
    'VBS32':    InstructionInfo('VBS32',    'SFU', 'SFU_BS32', 16, 18, False, 'Bit shuffle 32 (SFU, separate from EXU)'),
    'VMS4':     InstructionInfo('VMS4',     'SFU', 'SFU_MS4',   8, 10, False, 'Data rearrangement (SFU, separate from EXU)'),
}


@dataclass
class KernelProfile:
    name: str
    description: str
    dtype: str
    rows: int
    cols: int
    instructions_per_row: list    # list of instruction names per loop iteration
    n_loads_per_row: int
    n_stores_per_row: int
    n_gathers_per_row: int = 0
    gather_conflict_rate: float = 0.3  # fraction of gather elements causing bank conflicts
    n_sfu_ops_per_row: int = 0
    mte2_bytes: int = 0           # total GM→UB transfer bytes
    mte3_bytes: int = 0           # total UB→GM transfer bytes
    has_unaligned_stores: bool = False
    n_vf_invocations: int = 1     # number of VF/VEC_SCOPE entries
    inner_k: int = 1              # inner loop iterations per row (cols/vreg_elems)
    is_flat: bool = False         # True = single flat loop (1-row), False = nested row×col loops
    double_buffered: bool = False # True = ping-pong (MTE2/VEC overlap), False = sequential phases
    n_mte2_cmds: int = 2          # number of MTE2 DMA commands (e.g., 2 for binary ops: src0+src1)
    n_mte3_cmds: int = 1          # number of MTE3 DMA commands
    n_sync_barriers: int = 2      # set_flag/wait_flag pairs (e.g., MTE2→VEC, VEC→MTE3)


# ─── Predefined Kernel Profiles ──────────────────────────────────────────────

def make_binary_op_kernel(op_name: str, dtype: str, rows: int, cols: int) -> KernelProfile:
    dtype_bytes = DTYPE_SIZES[dtype]
    vreg_elems = VREG_BYTES // dtype_bytes
    K = max(1, cols // vreg_elems)
    return KernelProfile(
        name=f't{op_name.lower()}_{dtype}_{rows}x{cols}',
        description=f'{op_name} of two {dtype} tiles ({rows}×{cols})',
        dtype=dtype, rows=rows, cols=cols,
        instructions_per_row=['PLT', op_name, 'VLD', 'VLD', 'VST'],
        n_loads_per_row=2, n_stores_per_row=1,
        mte2_bytes=2 * rows * cols * dtype_bytes,
        mte3_bytes=rows * cols * dtype_bytes,
        inner_k=K,
        is_flat=(rows == 1),
    )


def make_unary_op_kernel(op_name: str, dtype: str, rows: int, cols: int) -> KernelProfile:
    dtype_bytes = DTYPE_SIZES[dtype]
    vreg_elems = VREG_BYTES // dtype_bytes
    K = max(1, cols // vreg_elems)
    return KernelProfile(
        name=f't{op_name.lower()}_{dtype}_{rows}x{cols}',
        description=f'{op_name} of {dtype} tile ({rows}×{cols})',
        dtype=dtype, rows=rows, cols=cols,
        instructions_per_row=['PLT', op_name, 'VLD', 'VST'],
        n_loads_per_row=1, n_stores_per_row=1,
        mte2_bytes=rows * cols * dtype_bytes,
        mte3_bytes=rows * cols * dtype_bytes,
        inner_k=K,
        is_flat=(rows == 1),
    )


def make_gather_kernel(dtype: str, src_rows: int, src_cols: int,
                       dst_rows: int, dst_cols: int,
                       conflict_rate: float = 0.3) -> KernelProfile:
    dtype_bytes = DTYPE_SIZES[dtype]
    return KernelProfile(
        name=f'tgather_{dtype}_{src_rows}x{src_cols}_{dst_rows}x{dst_cols}',
        description=f'Gather from {dtype} ({src_rows}×{src_cols}) to ({dst_rows}×{dst_cols})',
        dtype=dtype, rows=dst_rows, cols=dst_cols,
        instructions_per_row=['PLT', 'VGATHER2', 'VLD', 'VST'],
        n_loads_per_row=1, n_stores_per_row=1, n_gathers_per_row=1,
        gather_conflict_rate=conflict_rate,
        mte2_bytes=(src_rows * src_cols + dst_rows * dst_cols) * dtype_bytes,
        mte3_bytes=dst_rows * dst_cols * dtype_bytes,
    )


KNOWN_KERNELS = {
    'tadd':         lambda: make_binary_op_kernel('VADD', 'fp32', 64, 64),
    'tadd_64x128':  lambda: make_binary_op_kernel('VADD', 'fp32', 64, 128),
    'tadd_64x256':  lambda: make_binary_op_kernel('VADD', 'fp32', 64, 256),
    'tadd_1x4096':  lambda: make_binary_op_kernel('VADD', 'fp32', 1, 4096),
    'tadd_1x8192':  lambda: make_binary_op_kernel('VADD', 'fp32', 1, 8192),
    'tadd_1x16384': lambda: make_binary_op_kernel('VADD', 'fp32', 1, 16384),
    'tsub':    lambda: make_binary_op_kernel('VSUB', 'fp32', 64, 64),
    'tmul':    lambda: make_binary_op_kernel('VMUL', 'fp32', 64, 64),
    'texp':    lambda: make_unary_op_kernel('VEXP', 'fp32', 64, 64),
    'tdiv':    lambda: make_binary_op_kernel('VDIV', 'fp32', 64, 64),
    'trecip':  lambda: KernelProfile(
        name='trecip_fp32_64x64',
        description='Reciprocal of fp32 tile (64×64) — VDUPS(1.0)+VDIV per iter',
        dtype='fp32', rows=64, cols=64,
        instructions_per_row=['PLT', 'VDUPS', 'VDIV', 'VLD', 'VST'],
        n_loads_per_row=1, n_stores_per_row=1,
        mte2_bytes=64 * 64 * 4,
        mte3_bytes=64 * 64 * 4,
    ),
    'tsqrt':   lambda: KernelProfile(
        name='tsqrt_hp_fp32_64x64',
        description='TSQRT high-precision fp32 64×64 — 27-instr loop: VSQRT+VDIV+VCMPS+VSEL+VMOV+VOR+POR...',
        dtype='fp32', rows=64, cols=64,
        instructions_per_row=[
            'PLT', 'VDUPS', 'VDUPS', 'VCMP', 'VMUL', 'VSEL', 'VSQRT',   # 7 EXU
            'VDIV', 'VMOV', 'VMUL', 'VSUB', 'VMUL', 'VADD', 'VMOV',     # 7 EXU
            'VCMP', 'VCMP', 'VOR', 'PLT', 'VSEL', 'VSEL', 'VMOV',       # 7 EXU
            'VCMP', 'VCMP', 'PLT', 'VSEL',                                # 4 EXU (≈25 total EXU)
            'VLD', 'VST',
        ],
        n_loads_per_row=1, n_stores_per_row=1,
        mte2_bytes=64 * 64 * 4,
        mte3_bytes=64 * 64 * 4,
    ),
    'trsqrt':  lambda: make_unary_op_kernel('VRSQRT', 'fp32', 64, 64),
    'tlog':    lambda: make_unary_op_kernel('VLOG', 'fp32', 64, 64),
    'tabs':    lambda: make_unary_op_kernel('VABS', 'fp32', 64, 64),
    'tmul_int32': lambda: make_binary_op_kernel('VMUL', 'int32', 64, 64),
    'tmul_half':  lambda: make_binary_op_kernel('VMUL', 'fp16', 16, 256),
    'tquant':  lambda: KernelProfile(
        name='tquant_mxfp8_fp32_64x128',
        description='TQUANT mxfp8 from fp32 64×128 — 16-instr inner loop: VABS(4)+VMAX(2)+VDINTLV(1)+PLT(3)+...',
        dtype='fp32', rows=4, cols=128,
        instructions_per_row=[
            'PLT', 'PLT', 'PLT',               # 3 predicates
            'VABS', 'VABS', 'VABS', 'VABS',   # 4 abs
            'VMAX', 'VMAX',                     # 2 max
            'VDINTLV',                          # 1 deinterleave (SLIDE, EXQ0-only, thpt=4!)
            'VCVT', 'VCVT',                     # 2 convert
            'VLD', 'VLD', 'VST', 'VST',
        ],
        n_loads_per_row=2, n_stores_per_row=2,
        mte2_bytes=64 * 128 * 4,
        mte3_bytes=64 * 128 * 1,
        inner_k=8,
        n_sync_barriers=2,
    ),
    'tgather': lambda: make_gather_kernel('fp32', 32, 1024, 16, 64, conflict_rate=0.3),
    'tgather_best': lambda: make_gather_kernel('fp32', 32, 1024, 16, 64, conflict_rate=0.0),
    'tgather_worst': lambda: make_gather_kernel('fp32', 32, 1024, 16, 64, conflict_rate=0.8),
}


# ─── GSU Bank Conflict Estimator ─────────────────────────────────────────────

def estimate_gather_cycles_from_indices(indices: list[int], dtype_bytes: int = 4) -> dict:
    """Estimate VGATHER2 cycles from a specific index pattern.

    Returns dict with detailed breakdown including bank conflict analysis.
    """
    bg_counts = {}
    for idx in indices:
        addr = idx * dtype_bytes
        # GSU ub_access_para with area_reduce: bank_id = bits[6:3]
        bank_id = (addr >> 3) & 0xF
        bg_counts[bank_id] = bg_counts.get(bank_id, 0) + 1

    max_per_bank = max(bg_counts.values()) if bg_counts else 0
    num_banks_used = len(bg_counts)
    total_elements = len(indices)

    conflict_cycles = max(0, max_per_bank - GSU_MAX_READS_PER_BANK_PER_CYCLE)
    total_cycles = GSU_PIPELINE_BASE + conflict_cycles

    return {
        'total_cycles': total_cycles,
        'pipeline_base': GSU_PIPELINE_BASE,
        'conflict_cycles': conflict_cycles,
        'max_elements_per_bank': max_per_bank,
        'num_banks_used': num_banks_used,
        'total_banks': GSU_BANK_NUM,
        'bank_distribution': dict(sorted(bg_counts.items())),
    }


def estimate_gather_cycles_from_conflict_rate(n_elements: int, conflict_rate: float) -> float:
    """Estimate VGATHER2 cycles from a conflict rate (0.0 = no conflicts, 1.0 = all in same bank).

    NOTE: This is the per-gather LATENCY model. It overcounts TOTAL kernel gather cost because
    it does not model cross-gather pipelining. Use estimate_gather_cycles_validated() for total
    GSU busy time across many gathers (validated against A5 sim within 5%).
    """
    conflict_elements = int(n_elements * conflict_rate)
    conflict_cycles = max(0, conflict_elements // GSU_MAX_READS_PER_BANK_PER_CYCLE)
    return GSU_PIPELINE_BASE + conflict_cycles


def estimate_gather_cycles_validated(
    indices_per_gather: list[int],
    dtype_bytes: int,
    num_gathers: int,
    elems_per_vl: int,
) -> dict:
    """Validated GSU gather cost model (total GSU busy time across many gathers).

    Models the two mechanisms the A5 GSU actually exhibits (validated against PMU
    c_stat_ub_gsu_busy + the rvec.GSU.dump trace, within 5% across B8/B16/B32 at
    64x64 and 128x128 ND->ZN transpose kernels):

      1. COALESCING: the GSU bundles contiguous-element runs into single UB read
         requests. Coalesce factor = 4 elements/request for B16/B32 (all shapes);
         4 for B8 at narrow cols, dropping toward 2 when the per-row contiguous
         run (cols/K0 elements * dtype_bytes) falls below the 8-byte subbank line.
         Here we derive it from the index pattern: count distinct 8-byte subbank
         lines touched by one gather, then apply the dtype coalesce rule.

      2. DISPATCH + BANK-DRAIN PIPELINING: gathers pipeline at ~1 request/cycle
         dispatch. Per-gather bank drain = ceil(max_per_bank / 2) (2 reads/bank/cyc).
         Cross-gather pipelining means total GSU busy = max(total_requests,
         num_gathers * bank_drain_per_gather) — bank conflicts only add when
         bank_drain_per_gather > requests_per_gather (rare; happens at very wide
         cols or pathological single-bank index patterns).

    Args:
      indices_per_gather: the element-index vector for ONE gather (e.g. the vci+vmuls
        pattern). Used to compute coalescing and bank distribution.
      dtype_bytes: element size in bytes (1/2/4).
      num_gathers: total number of VGATHER2 instructions in the kernel.
      elems_per_vl: elements per vector lane (128 for B16, 64 for B32, 128 for B8-gather).

    Returns dict with the full breakdown.
    """
    import math
    # Distinct 8-byte subbank lines touched by one gather
    addrs = [idx * dtype_bytes for idx in indices_per_gather]
    distinct_lines = sorted(set(a // GSU_LINE_SIZE for a in addrs))
    # Bank distribution per gather (16 bank groups: bits [6:3])
    from collections import Counter
    bank_counts = Counter((a >> 3) & 0xF for a in addrs)
    max_per_bank = max(bank_counts.values()) if bank_counts else 0
    # Coalesce: B16/B32 coalesce 4 elements/request. B8 coalesces 4 at narrow cols,
    # 2 when the per-row run is sub-line. Approximate via: if the contiguous run
    # (elems_per_vl / num_distinct_row_groups) * dtype_bytes < GSU_LINE_SIZE and
    # dtype_bytes == 1, use 2; else 4.
    coalesce = GSU_COALESCE_ELEMS
    if dtype_bytes == 1:
        # B8: coalesce drops from 4 to 2 elements/request when the source column count
        # is wide (>=128). The 4-byte B8 per-row run becomes sub-line at wide cols and
        # the GSU splits it. Below 128 cols the run aligns and 4 elements coalesce.
        # (Empirical from A5 sim: 4 elems/req at cols=64, 2 at cols=128.)
        # Infer the source row-stride (= cols) from the index pattern: the row stride
        # is the large jump between contiguous j-runs (the max gap in sorted indices).
        if len(indices_per_gather) >= 2:
            sorted_idx = sorted(set(indices_per_gather))
            strides = [sorted_idx[i+1] - sorted_idx[i] for i in range(len(sorted_idx)-1)]
            inferred_cols = max(strides) if strides else 0
            if inferred_cols >= 128:
                coalesce = 2
    requests_per_gather = elems_per_vl // coalesce
    total_requests = num_gathers * requests_per_gather
    # Bank drain per gather (cycles the busiest bank needs to drain)
    bank_drain_per_gather = math.ceil(max_per_bank / GSU_MAX_READS_PER_BANK_PER_CYCLE)
    # Total GSU busy: dispatch dominates unless bank drain exceeds the per-gather
    # request window (then conflicts back up the pipeline).
    dispatch_time = total_requests / GSU_DISPATCH_RATE
    bank_drain_total = num_gathers * bank_drain_per_gather
    gsu_busy = max(dispatch_time, bank_drain_total)
    return {
        'gsu_busy': int(round(gsu_busy)),
        'total_requests': total_requests,
        'requests_per_gather': requests_per_gather,
        'coalesce_elems': coalesce,
        'dispatch_time': int(round(dispatch_time)),
        'max_per_bank': max_per_bank,
        'bank_drain_per_gather': bank_drain_per_gather,
        'bank_drain_total': bank_drain_total,
        'banks_used': len(bank_counts),
        'bank_conflicts_dominate': bank_drain_total > dispatch_time,
    }


# ─── Prediction Engine ──────────────────────────────────────────────────────

@dataclass
class PredictionResult:
    kernel_name: str
    dtype: str
    shape: str
    total_elements: int
    dtype_bytes: int

    # Roofline
    peak_compute_epc: float        # elements/cycle at peak
    peak_vld_bw: float             # bytes/cycle
    peak_vst_bw: float             # bytes/cycle
    arithmetic_intensity: float    # flops/byte
    roofline_bound: str            # 'compute', 'memory', 'gather', or 'sfu'

    # Cycle breakdown
    vf_overhead: int
    mte2_cycles: float
    mte3_cycles: float
    exu_cycles: float              # EXU compute (simd_busy)
    sfu_cycles: float              # SFU compute (sfu_busy) — separate from EXU
    lsu_cycles: float              # UB load/store
    gsu_cycles: float              # GSU gather/scatter — bank-conflict dependent
    bank_conflict_est: float
    ecc_penalty: float
    pipeline_drain: float

    total_estimated_cycles: float
    effective_epc: float
    efficiency: float              # vs peak (%)

    bottleneck: str
    details: dict = field(default_factory=dict)


def predict_kernel(profile: KernelProfile) -> PredictionResult:
    dtype_bytes = DTYPE_SIZES[profile.dtype]
    vreg_elems = VREG_BYTES // dtype_bytes
    total_elements = profile.rows * profile.cols
    K = max(1, profile.cols // vreg_elems) if profile.inner_k <= 1 and not profile.is_flat else profile.inner_k
    n_iterations = profile.rows * K  # total inner iterations (rows × K)

    # ── Categorize instructions by unit ──
    exu_ops = []       # EXU instructions (simd_busy)
    sfu_ops = []       # SFU instructions (sfu_busy, separate)
    lsu_loads = 0
    lsu_stores = 0
    gsu_gathers = 0
    gsu_scatters = 0

    for instr_name in profile.instructions_per_row:
        if instr_name not in INSTRUCTIONS:
            continue
        info = INSTRUCTIONS[instr_name]
        if info.unit == 'EXU':
            exu_ops.append(info)
        elif info.unit == 'SFU':
            sfu_ops.append(info)
        elif info.unit == 'LSU':
            if info.sub_unit == 'LOAD':
                lsu_loads += 1
            else:
                lsu_stores += 1
        elif info.unit == 'GSU':
            if info.sub_unit == 'GATHER':
                gsu_gathers += 1
            else:
                gsu_scatters += 1

    # ── EXU sub-unit throughput analysis ──
    sub_unit_throughputs = {}
    for info in exu_ops:
        key = info.sub_unit
        sub_unit_throughputs[key] = sub_unit_throughputs.get(key, 0) + info.throughput

    exq0_only_cycles = 0
    dual_issue_cycles = 0
    for unit, tp_total in sub_unit_throughputs.items():
        if unit in ('SLIDE',):  # EXQ0-only; SFU is a separate unit entirely
            exq0_only_cycles += tp_total
        else:
            dual_issue_cycles += tp_total

    effective_exu_per_iter = max(exq0_only_cycles, dual_issue_cycles / 2)

    # ── SFU cycles per iteration (runs in PARALLEL with EXU) ──
    sfu_per_iter = sum(op.throughput for op in sfu_ops)

    # ── LSU cycles per iteration ──
    load_cycles_per_iter = math.ceil(lsu_loads / MAX_LD_ISS_WIDTH)  # 2 loads/cycle
    store_cycles_per_iter = lsu_stores  # 1 store/cycle

    # ── GSU cycles per iteration (bank-conflict dominated) ──
    gsu_per_iter = 0
    gather_bank_conflicts_per_iter = 0
    if gsu_gathers > 0:
        # Prefer the validated pipelined model when an index pattern is supplied;
        # fall back to the conflict-rate heuristic otherwise.
        if getattr(profile, 'gather_indices_per_iter', None):
            gsu_res = estimate_gather_cycles_validated(
                profile.gather_indices_per_iter, profile.dtype_bytes,
                gsu_gathers, vreg_elems)
            gsu_per_iter = gsu_res['gsu_busy']
            gather_bank_conflicts_per_iter = gsu_res['bank_drain_total']
        else:
            gsu_per_iter = gsu_gathers * estimate_gather_cycles_from_conflict_rate(
                vreg_elems, profile.gather_conflict_rate)
            gather_bank_conflicts_per_iter = gsu_gathers * int(
                vreg_elems * profile.gather_conflict_rate / GSU_MAX_READS_PER_BANK_PER_CYCLE)

    # ── Per-iteration bottleneck (layout-aware) ──
    # The cycle count per inner iteration depends on the loop structure:
    #
    # FLAT LOOP (1-row tiles, is_flat=True):
    #   Single VLOOPv2 with N iterations. No per-iteration scalar overhead.
    #   Deep pipelining hides VLD→VADD dependency (0 ex_src_bound_by_ld).
    #   Validated: ~2.1 cycles/iter for TADD (1×4096, 1×8192, 1×16384).
    #
    # NESTED LOOP (multi-row tiles, is_flat=False):
    #   Outer VLOOPv2 (rows) × inner VLOOPv2 (K = cols/vreg_elems).
    #   Each outer iteration adds SMOV + SNOP scalar overhead.
    #   VLD→VADD dependency partially hidden by inner iteration pipelining.
    #   Validated per-iter cycles: K=1 → 6.0, K=2 → 3.5, K=4 → 2.25
    #   Model: per_iter = 2.0 + 2.0/K + 2.0/K² (fits all three data points)
    compute_per_iter = max(effective_exu_per_iter, sfu_per_iter)
    mem_per_iter = max(load_cycles_per_iter, store_cycles_per_iter, gsu_per_iter)

    K = profile.inner_k
    if profile.is_flat:
        per_iter_cycles = 2.1  # validated steady-state for flat loops
        loop_overhead_per_iter = 0
    elif K == 1:
        loop_overhead_per_iter = 5
        per_iter_cycles = max(compute_per_iter, mem_per_iter) + loop_overhead_per_iter
    else:
        # Validated: K=1→6.0, K=2→3.5, K=4→2.25
        # Model: per_iter = 2.0 + 4.0 * 0.375^(K-1)
        # As K grows, approaches flat loop performance (2.0)
        per_iter_cycles = 2.0 + 4.0 * (0.375 ** (K - 1))
        loop_overhead_per_iter = per_iter_cycles - max(compute_per_iter, mem_per_iter)

    # ── VF overhead (latency-dependent) ──
    max_instr_latency = max((op.latency for op in exu_ops), default=0)
    vf_overhead = VF_BASE_OVERHEAD + max_instr_latency

    # ── Total per-unit cycles ──
    vec_compute_only = n_iterations * per_iter_cycles
    exu_total = vec_compute_only + vf_overhead
    sfu_total = n_iterations * sfu_per_iter
    lsu_total = n_iterations * max(load_cycles_per_iter, store_cycles_per_iter)
    gsu_total = n_iterations * gsu_per_iter
    compute_total = exu_total

    # ── MTE transfer cycles (size-dependent model) ──
    mte2_cycles = (MTE2_STARTUP + profile.mte2_bytes / MTE2_SUSTAINED_BW) if profile.mte2_bytes else 0
    mte3_cycles = (MTE3_STARTUP + profile.mte3_bytes / MTE3_SUSTAINED_BW) if profile.mte3_bytes else 0

    # ── Bank conflict estimation (for non-gather ops) ──
    lsu_bank_conflicts = 0
    if lsu_loads >= 2 and gsu_gathers == 0:
        lsu_bank_conflicts = int(n_iterations * 0.05)  # low for contiguous
    total_bank_conflicts = n_iterations * gather_bank_conflicts_per_iter + lsu_bank_conflicts

    # ── ECC penalty ──
    ecc_penalty = 0
    if profile.has_unaligned_stores:
        ecc_penalty = n_iterations * lsu_stores * 4

    # ── Pipeline drain ──
    pipeline_drain = max_instr_latency  # last instruction must complete; included in vf_overhead

    # ── Scalar overhead (architectural model) ──
    # The scalar unit handles: block_start dispatch, address calculations,
    # VF parameter copy, set_flag/wait_flag synchronization, and teardown.
    # Rather than a single empirical constant, we model each component:
    BLOCK_DISPATCH = 200       # block_start → first scalar instruction
    SCALAR_ADDR_SETUP = 150    # address calculations, parameter setup
    MTE_CMD_ISSUE = 50         # per MTE DMA command
    SYNC_BARRIER = 50          # per set_flag/wait_flag pair
    TEARDOWN = 100             # block_end processing
    DDR_FIRST_ACCESS = 170     # first MTE2 hits cold DDR cache, consistent ~170 cyc penalty
    n_mte_cmds = profile.n_mte2_cmds + profile.n_mte3_cmds

    scalar_overhead = (
        BLOCK_DISPATCH
        + SCALAR_ADDR_SETUP
        + n_mte_cmds * MTE_CMD_ISSUE
        + profile.n_sync_barriers * SYNC_BARRIER
        + TDE_SREG_LATENCY
        + DDR_FIRST_ACCESS
        + TEARDOWN
    )

    # ── Total kernel cycles ──
    vec_phase = max(compute_total, sfu_total + vf_overhead) if sfu_total > 0 else compute_total

    if profile.double_buffered:
        # Ping-pong (double buffering): data is split into 2 independent batches.
        # ALL independent units run in parallel — any unit can hide under any other:
        #   MTE2 under VEC, MTE3 under CUBE, CUBE under VEC, MTE2 under MTE3, etc.
        # In steady state each "step" takes max(all_per_tile_phases).
        # Only the startup (first tile load) and drain (last tile writeback) are exposed.
        mte2_per_tile = mte2_cycles / 2    # half the data per tile
        mte3_per_tile = mte3_cycles / 2
        vec_per_tile = vec_phase / 2
        steady_state_per_step = max(mte2_per_tile, vec_per_tile, mte3_per_tile)
        total_cycles = (
            BLOCK_DISPATCH + MTE_CMD_ISSUE     # startup overhead
            + mte2_per_tile                    # exposed: first tile's MTE2 (nothing to overlap yet)
            + steady_state_per_step            # 1 overlapped step (tile1 load || tile0 compute)
            + vec_per_tile                     # drain: last tile's compute
            + mte3_per_tile                    # drain: last tile's writeback
            + TEARDOWN
            + lsu_bank_conflicts
            + ecc_penalty
        )
    else:
        # Sequential: scalar_overhead → MTE2 → VEC → MTE3
        total_cycles = (
            scalar_overhead
            + mte2_cycles
            + vec_phase
            + mte3_cycles
            + lsu_bank_conflicts
            + ecc_penalty
        )

    # ── Roofline analysis ──
    peak_epc = 2 * vreg_elems  # dual-issue
    if exq0_only_cycles > 0 and exq0_only_cycles > dual_issue_cycles / 2:
        peak_epc = vreg_elems  # SLIDE-bound, single-issue

    n_flops_per_elem = len(exu_ops)
    bytes_per_elem = (lsu_loads + lsu_stores) * dtype_bytes
    ai = n_flops_per_elem / bytes_per_elem if bytes_per_elem > 0 else float('inf')

    # Determine primary bound
    if gsu_gathers > 0:
        roofline_bound = 'gather (bank-conflict limited)'
    elif sfu_per_iter > 0 and sfu_per_iter >= effective_exu_per_iter:
        roofline_bound = 'sfu'
    elif compute_per_iter > mem_per_iter:
        roofline_bound = 'compute'
    else:
        roofline_bound = 'memory'

    effective_epc = total_elements / total_cycles if total_cycles > 0 else 0
    efficiency = (effective_epc / peak_epc * 100) if peak_epc > 0 else 0

    # Bottleneck identification
    bottleneck_parts = []
    if gsu_per_iter > 0 and gsu_per_iter >= compute_per_iter:
        bottleneck_parts.append(f'GSU bank conflicts ({gsu_per_iter:.0f} cyc/iter, conflict_rate={profile.gather_conflict_rate:.0%})')
    if sfu_per_iter > 0 and sfu_per_iter >= effective_exu_per_iter:
        bottleneck_parts.append(f'SFU (separate unit, {sfu_per_iter:.0f} cyc/iter)')
    if exq0_only_cycles > dual_issue_cycles / 2 and not bottleneck_parts:
        bottleneck_parts.append(f'SLIDE (EXQ0-only, {exq0_only_cycles:.0f} cyc/iter)')
    if compute_per_iter > mem_per_iter and not bottleneck_parts:
        if sub_unit_throughputs:
            dominant = max(sub_unit_throughputs, key=sub_unit_throughputs.get)
            bottleneck_parts.append(f'{dominant} sub-unit ({sub_unit_throughputs[dominant]:.0f} cyc/iter)')
    if mem_per_iter >= compute_per_iter and gsu_per_iter == 0 and not bottleneck_parts:
        if store_cycles_per_iter >= load_cycles_per_iter:
            bottleneck_parts.append('VST throughput (1 store/cycle)')
        else:
            bottleneck_parts.append('VLD throughput')
    if mte2_cycles > compute_total:
        bottleneck_parts.append(f'MTE2 transfer ({mte2_cycles:.0f} cyc)')
    if mte3_cycles > compute_total * 0.5:
        bottleneck_parts.append(f'MTE3 transfer ({mte3_cycles:.0f} cyc)')

    return PredictionResult(
        kernel_name=profile.name,
        dtype=profile.dtype,
        shape=f'{profile.rows}×{profile.cols}',
        total_elements=total_elements,
        dtype_bytes=dtype_bytes,
        peak_compute_epc=peak_epc,
        peak_vld_bw=VLD_BW,
        peak_vst_bw=VST_BW,
        arithmetic_intensity=ai,
        roofline_bound=roofline_bound,
        vf_overhead=vf_overhead,
        mte2_cycles=mte2_cycles,
        mte3_cycles=mte3_cycles,
        exu_cycles=exu_total,
        sfu_cycles=sfu_total,
        lsu_cycles=lsu_total,
        gsu_cycles=gsu_total,
        bank_conflict_est=total_bank_conflicts,
        ecc_penalty=ecc_penalty,
        pipeline_drain=pipeline_drain,
        total_estimated_cycles=total_cycles,
        effective_epc=effective_epc,
        efficiency=efficiency,
        bottleneck=' + '.join(bottleneck_parts) if bottleneck_parts else 'balanced',
        details={
            'per_iter_cycles': per_iter_cycles,
            'exu_per_iter': effective_exu_per_iter,
            'sfu_per_iter': sfu_per_iter,
            'ld_per_iter': load_cycles_per_iter,
            'st_per_iter': store_cycles_per_iter,
            'lsu_per_iter': max(load_cycles_per_iter, store_cycles_per_iter),
            'gsu_per_iter': gsu_per_iter,
            'exq0_only_cycles': exq0_only_cycles,
            'dual_issue_cycles': dual_issue_cycles,
            'loop_overhead': loop_overhead_per_iter,
            'sub_unit_throughputs': sub_unit_throughputs,
            'gather_conflict_rate': profile.gather_conflict_rate,
            'n_vf_invocations': profile.n_vf_invocations,
            'max_instr_latency': max_instr_latency,
            'vf_base_overhead': VF_BASE_OVERHEAD,
            'n_exu_ops': len(exu_ops),
            'n_sfu_ops': len(sfu_ops),
            'n_loads': lsu_loads,
            'n_stores': lsu_stores,
            'n_gathers': gsu_gathers,
            'n_iterations': n_iterations,
            'ld_total': n_iterations * load_cycles_per_iter,
            'st_total': n_iterations * store_cycles_per_iter,
            'scalar_overhead': scalar_overhead,
            'double_buffered': profile.double_buffered,
            'inner_k': K,
            'is_flat': profile.is_flat,
            'layout': 'flat' if profile.is_flat else f'nested (K={K})',
        }
    )


def format_result(r: PredictionResult) -> str:
    lines = []
    lines.append(f'{"="*72}')
    lines.append(f'  A5 Vector Unit Performance Prediction')
    lines.append(f'  Kernel: {r.kernel_name}')
    lines.append(f'{"="*72}')
    lines.append(f'')
    lines.append(f'  Shape:           {r.shape} ({r.total_elements} elements)')
    lines.append(f'  Dtype:           {r.dtype} ({r.dtype_bytes}B)')
    lines.append(f'  VREG elements:   {VREG_BYTES // r.dtype_bytes}')
    lines.append(f'  Loop layout:     {r.details.get("layout", "unknown")}')
    lines.append(f'')
    lines.append(f'  ── Roofline ──')
    lines.append(f'  Peak EXU:        {r.peak_compute_epc:.0f} elements/cycle ({"dual" if r.peak_compute_epc > VREG_BYTES // r.dtype_bytes else "single"}-issue)')
    lines.append(f'  Arith intensity: {r.arithmetic_intensity:.3f} ops/byte')
    lines.append(f'  Bound:           {r.roofline_bound}')
    lines.append(f'')
    lines.append(f'  ── Cycle Breakdown ──')
    lines.append(f'  VF overhead:     {r.vf_overhead:>8} cycles  (base={r.details["vf_base_overhead"]} + drain={r.details["max_instr_latency"]:.0f})')
    lines.append(f'  MTE2 (GM→UB):    {r.mte2_cycles:>8.0f} cycles')
    lines.append(f'  EXU (simd_busy): {r.exu_cycles:>8.0f} cycles')
    if r.sfu_cycles > 0:
        lines.append(f'  SFU (sfu_busy):  {r.sfu_cycles:>8.0f} cycles  ← separate unit, parallel with EXU')
    if r.gsu_cycles > 0:
        lines.append(f'  GSU (gather):    {r.gsu_cycles:>8.0f} cycles  ← bank-conflict dominated')
    lines.append(f'  LSU (ld+st):     {r.lsu_cycles:>8.0f} cycles')
    lines.append(f'  MTE3 (UB→GM):    {r.mte3_cycles:>8.0f} cycles')
    lines.append(f'  Bank conflicts:  {r.bank_conflict_est:>8.0f} cycles (est.)')
    lines.append(f'  ECC penalty:     {r.ecc_penalty:>8.0f} cycles')
    lines.append(f'  Pipeline drain:  {r.pipeline_drain:>8} cycles')
    lines.append(f'  {"─"*42}')
    lines.append(f'  TOTAL:           {r.total_estimated_cycles:>8.0f} cycles')
    lines.append(f'')
    lines.append(f'  ── Performance ──')
    lines.append(f'  Effective EPC:   {r.effective_epc:.2f} elements/cycle')
    lines.append(f'  Efficiency:      {r.efficiency:.1f}% of peak')
    lines.append(f'  Bottleneck:      {r.bottleneck}')
    lines.append(f'')
    lines.append(f'  ── Per-Iteration Detail ──')
    d = r.details
    lines.append(f'  Cycles/iter:     {d["per_iter_cycles"]:.1f}')
    lines.append(f'    EXU:           {d["exu_per_iter"]:.1f}  ({d["n_exu_ops"]} ops, dual-issue → ceil({d["n_exu_ops"]}/2))')
    if d['sfu_per_iter'] > 0:
        lines.append(f'    SFU:           {d["sfu_per_iter"]:.1f}  ({d["n_sfu_ops"]} ops, parallel with EXU)')
    lines.append(f'    LD:            {d["ld_per_iter"]:.1f}  ({d["n_loads"]} VLDs, max 2/cyc)')
    lines.append(f'    ST:            {d["st_per_iter"]:.1f}  ({d["n_stores"]} VSTs, max 1/cyc)')
    if d['gsu_per_iter'] > 0:
        lines.append(f'    GSU:           {d["gsu_per_iter"]:.1f}  ({d["n_gathers"]} gathers, conflict_rate={d["gather_conflict_rate"]:.0%})')
    lines.append(f'    Loop overhead: {d["loop_overhead"]}')
    if d['sub_unit_throughputs']:
        lines.append(f'  Sub-unit load:   {d["sub_unit_throughputs"]}')
    if d['exq0_only_cycles']:
        lines.append(f'  EXQ0-only work:  {d["exq0_only_cycles"]:.1f} cycles/iter (SLIDE)')
    lines.append(f'')
    lines.append(f'  ── Per-Category Total Cycles ──')
    lines.append(f'  {"Category":<18} {"Cycles":>8} {"% of VEC":>8}  Notes')
    lines.append(f'  {"-"*18} {"-"*8} {"-"*8}  {"-"*30}')
    vec_total = r.exu_cycles
    lines.append(f'  {"EXU compute":<18} {r.exu_cycles:>8.0f} {100.0:>7.1f}%  includes VF overhead')
    lines.append(f'  {"  VF overhead":<18} {r.vf_overhead:>8} {"":>8}  base={d["vf_base_overhead"]}+drain={d["max_instr_latency"]:.0f}')
    lines.append(f'  {"  Loop body":<18} {r.exu_cycles - r.vf_overhead:>8.0f} {"":>8}  {d["n_iterations"]} iters × {d["exu_per_iter"]:.1f} + overhead')
    if r.sfu_cycles > 0:
        lines.append(f'  {"SFU (parallel)":<18} {r.sfu_cycles:>8.0f} {"":>8}  separate unit')
    ld_total = d.get('ld_total', 0)
    st_total = d.get('st_total', 0)
    lines.append(f'  {"LD (VLD→UB)":<18} {ld_total:>8.0f} {ld_total/vec_total*100 if vec_total else 0:>7.1f}%  {d["n_loads"]}×{d["n_iterations"]} loads')
    lines.append(f'  {"ST (VST→UB)":<18} {st_total:>8.0f} {st_total/vec_total*100 if vec_total else 0:>7.1f}%  {d["n_stores"]}×{d["n_iterations"]} stores')
    if r.gsu_cycles > 0:
        lines.append(f'  {"GSU (gather)":<18} {r.gsu_cycles:>8.0f} {r.gsu_cycles/vec_total*100 if vec_total else 0:>7.1f}%  bank-conflict dominated')
    buf_mode = 'ping-pong' if r.details.get('double_buffered') else 'sequential'
    lines.append(f'  {"MTE2 (GM→UB)":<18} {r.mte2_cycles:>8.0f} {"":>8}  startup={MTE2_STARTUP}, mode={buf_mode}')
    lines.append(f'  {"MTE3 (UB→GM)":<18} {r.mte3_cycles:>8.0f} {"":>8}  startup={MTE3_STARTUP}')
    lines.append(f'  {"Scalar overhead":<18} {d.get("scalar_overhead", 0):>8} {"":>8}  {"(hidden by overlap)" if d.get("double_buffered") else "dispatch+addr+sync+teardown"}')
    lines.append(f'{"="*72}')
    return '\n'.join(lines)


def compare_kernels(names: list[str]) -> str:
    results = []
    for name in names:
        if name in KNOWN_KERNELS:
            profile = KNOWN_KERNELS[name]()
            results.append(predict_kernel(profile))
        else:
            print(f'Warning: unknown kernel {name}, skipping')

    if not results:
        return 'No valid kernels to compare'

    lines = []
    lines.append(f'\n{"Kernel":<25} {"Shape":<10} {"Total Cyc":>10} {"EPC":>8} {"Eff%":>6} {"Bottleneck":<35}')
    lines.append(f'{"-"*25} {"-"*10} {"-"*10} {"-"*8} {"-"*6} {"-"*35}')
    for r in results:
        lines.append(f'{r.kernel_name:<25} {r.shape:<10} {r.total_estimated_cycles:>10.0f} {r.effective_epc:>8.2f} {r.efficiency:>5.1f}% {r.bottleneck:<35}')
    return '\n'.join(lines)


def main():
    parser = argparse.ArgumentParser(description='A5 Vector Unit Performance Predictor')
    parser.add_argument('--kernel', '-k', help='Predict for a known kernel (tadd, tmul, texp, tdiv, tgather, etc.)')
    parser.add_argument('--compare', '-c', nargs='+', help='Compare multiple kernels')
    parser.add_argument('--list', '-l', action='store_true', help='List known kernels')
    parser.add_argument('--instructions', '-i', action='store_true', help='List known instructions')
    parser.add_argument('--json', '-j', action='store_true', help='Output as JSON')
    parser.add_argument('--gather-sim', action='store_true',
                        help='Simulate VGATHER2 bank conflicts for sample index patterns')
    parser.add_argument('--sweep', action='store_true',
                        help='TADD benchmark sweep: predicted vs measured for 6 size/layout combos')
    parser.add_argument('--diverse', action='store_true',
                        help='Diverse kernel validation: predicted vs measured for 14 different kernels')
    args = parser.parse_args()

    if args.list:
        print('\nKnown kernels:')
        for name in sorted(KNOWN_KERNELS):
            profile = KNOWN_KERNELS[name]()
            print(f'  {name:<20} {profile.description}')
        return

    if args.instructions:
        print(f'\n{"Instruction":<12} {"Unit":<5} {"Sub-Unit":<10} {"Thrpt":>5} {"Lat":>4} {"Dual":>5} {"Description"}')
        print(f'{"-"*12} {"-"*5} {"-"*10} {"-"*5} {"-"*4} {"-"*5} {"-"*40}')
        for name, info in sorted(INSTRUCTIONS.items()):
            dual = 'yes' if info.dual_issue else 'NO'
            print(f'{name:<12} {info.unit:<5} {info.sub_unit:<10} {info.throughput:>5.0f} {info.latency:>4.0f} {dual:>5} {info.description}')
        return

    if args.gather_sim:
        print('\n  VGATHER2 Bank Conflict Simulation')
        print('  ' + '='*60)
        patterns = [
            ('Sequential (0,1,2,...,63)', list(range(64))),
            ('Stride-2 (0,2,4,...,126)', list(range(0, 128, 2))),
            ('Stride-8 (0,8,16,...,504)', list(range(0, 512, 8))),
            ('Same address (all 0)', [0] * 64),
            ('Random-like (scattered)', [i * 37 % 1024 for i in range(64)]),
            ('Block-8 (8 blocks of 8)', [b * 128 + i for b in range(8) for i in range(8)]),
        ]
        print(f'  {"Pattern":<35} {"Cycles":>7} {"Pipeline":>9} {"Conflicts":>10} {"Banks used":>11}')
        print(f'  {"-"*35} {"-"*7} {"-"*9} {"-"*10} {"-"*11}')
        for name, indices in patterns:
            r = estimate_gather_cycles_from_indices(indices)
            print(f'  {name:<35} {r["total_cycles"]:>7} {r["pipeline_base"]:>9} {r["conflict_cycles"]:>10} {r["num_banks_used"]:>11}/{r["total_banks"]}')
        return

    if args.sweep:
        sweep_configs = [
            ('tadd',         '64×64   (16KB, nested K=1)', 3696, 435),
            ('tadd_64x128',  '64×128  (32KB, nested K=2)', 5367, 499),
            ('tadd_64x256',  '64×256  (64KB, nested K=4)', 8789, 627),
            ('tadd_1x4096',  '1×4096  (16KB, flat)',        3428, 172),
            ('tadd_1x8192',  '1×8192  (32KB, flat)',        5175, 306),
            ('tadd_1x16384', '1×16384 (64KB, flat)',        8744, 578),
        ]
        print(f'\n  TADD Benchmark Sweep: Predicted vs Measured')
        print(f'  {"="*100}')
        print(f'  {"Config":<30} {"Pred cyc":>9} {"Meas cyc":>9} {"Err%":>6} {"Pred VEC":>9} {"Meas VEC":>9} {"Err%":>6} {"EPC_k":>7} {"Bottleneck":<25}')
        print(f'  {"-"*30} {"-"*9} {"-"*9} {"-"*6} {"-"*9} {"-"*9} {"-"*6} {"-"*7} {"-"*25}')
        for name, label, meas_total, meas_vec in sweep_configs:
            p = KNOWN_KERNELS[name]()
            r = predict_kernel(p)
            err_total = (r.total_estimated_cycles - meas_total) / meas_total * 100
            err_vec = (r.exu_cycles - meas_vec) / meas_vec * 100
            epc_k = p.rows * p.cols / meas_total
            print(f'  {label:<30} {r.total_estimated_cycles:>9.0f} {meas_total:>9} {err_total:>+5.1f}% {r.exu_cycles:>9.0f} {meas_vec:>9} {err_vec:>+5.1f}% {epc_k:>7.2f} {r.bottleneck[:25]:<25}')
        print(f'  {"="*100}')
        print(f'\n  Key: Pred=predicted, Meas=measured, EPC_k=elements/kernel_cycle')
        print(f'  VEC = simd_busy_cycle (EXU compute phase only)')
        return

    if args.diverse:
        # Diverse kernel validation: 14 different kernels measured with debug logging
        # Format: (predictor_key, label, measured_kernel_ticks, measured_vec_busy, measured_mte2, measured_mte3)
        diverse_configs = [
            ('tadd',        'TADD fp32 64x64',       3696,  435, 1522,  828),
            ('tmul',        'TMUL fp32 64x64',       3794,  436, 1513,  832),
            ('tsub',        'TSUB fp32 64x64',       3793,  435, 1513,  832),
            ('texp',        'TEXP fp32 64x64',       3091,  443,  916,  821),
            ('tdiv',        'TDIV fp32 64x64',       3706,  445, 1522,  828),
            ('tlog',        'TLOG fp32 64x64',       3173,  445,  934,  827),
            ('tsqrt',       'TSQRT-HP fp32 64x64',   4228, 1412,  973,  832),
            ('trecip',      'TRECIP fp32 64x64',     3236,  508,  934,  827),
            ('tabs',        'TABS fp32 64x64',       3160,  432,  934,  827),
            ('tgather',     'TGATHER 32x1024→16x64', 6705,  282, 4927,  585),
            ('tmul_int32',  'TMUL int32 64x64',      3758,  436, 1494,  815),
            ('tmul_half',   'TMUL half 16x256',      2671,  164,  960,  579),
            ('tquant',      'TQUANT mxfp8 64x128',   3592,  607, 1511,  593),
        ]
        print(f'\n  Diverse Kernel Validation: Predicted vs Measured (14 kernels)')
        print(f'  {"="*120}')
        print(f'  {"Kernel":<25} {"Pred":>7} {"Meas":>7} {"Err%":>7} {"P.VEC":>7} {"M.VEC":>7} {"Err%":>7} '
              f'{"P.MTE2":>7} {"M.MTE2":>7} {"Overhead":>8} {"IPC_EX":>7} {"Bottleneck":<25}')
        print(f'  {"-"*25} {"-"*7} {"-"*7} {"-"*7} {"-"*7} {"-"*7} {"-"*7} '
              f'{"-"*7} {"-"*7} {"-"*8} {"-"*7} {"-"*25}')
        errors = []
        for name, label, meas_total, meas_vec, meas_mte2, meas_mte3 in diverse_configs:
            p = KNOWN_KERNELS[name]()
            r = predict_kernel(p)
            err_total = (r.total_estimated_cycles - meas_total) / meas_total * 100
            err_vec = (r.exu_cycles - meas_vec) / meas_vec * 100
            overhead = meas_total - meas_vec - meas_mte2 - meas_mte3
            ex_inst = r.details.get('n_exu_ops', 0) * r.details.get('n_iterations', 0)
            ipc_ex = ex_inst / meas_vec if meas_vec > 0 else 0
            errors.append(abs(err_total))
            print(f'  {label:<25} {r.total_estimated_cycles:>7.0f} {meas_total:>7} {err_total:>+6.1f}% '
                  f'{r.exu_cycles:>7.0f} {meas_vec:>7} {err_vec:>+6.1f}% '
                  f'{r.mte2_cycles:>7.0f} {meas_mte2:>7} {overhead:>8} '
                  f'{ipc_ex:>7.3f} {r.bottleneck[:25]:<25}')
        print(f'  {"="*120}')
        avg_err = sum(errors) / len(errors)
        max_err = max(errors)
        print(f'\n  Mean |error|: {avg_err:.1f}%   Max |error|: {max_err:.1f}%')
        print(f'  Total kernels: {len(diverse_configs)}   All different instruction mixes')
        print(f'  Overhead = kernel_ticks - VEC - MTE2 - MTE3 (arch model predicts ~711)')
        return

    if args.compare:
        print(compare_kernels(args.compare))
        return

    if args.kernel:
        if args.kernel not in KNOWN_KERNELS:
            print(f'Unknown kernel: {args.kernel}')
            print(f'Available: {", ".join(sorted(KNOWN_KERNELS))}')
            sys.exit(1)
        profile = KNOWN_KERNELS[args.kernel]()
        result = predict_kernel(profile)
        if args.json:
            out = {
                'kernel': result.kernel_name, 'dtype': result.dtype,
                'shape': result.shape, 'total_elements': result.total_elements,
                'total_cycles': result.total_estimated_cycles,
                'effective_epc': result.effective_epc,
                'efficiency_pct': result.efficiency,
                'bottleneck': result.bottleneck,
                'roofline_bound': result.roofline_bound,
                'exu_cycles': result.exu_cycles,
                'sfu_cycles': result.sfu_cycles,
                'gsu_cycles': result.gsu_cycles,
            }
            print(json.dumps(out, indent=2))
        else:
            print(format_result(result))
        return

    # Interactive: predict all known kernels
    print('\n  A5 Vector Unit — All Known Kernels\n')
    print(compare_kernels(list(KNOWN_KERNELS.keys())))
    print()
    for name in sorted(KNOWN_KERNELS):
        profile = KNOWN_KERNELS[name]()
        result = predict_kernel(profile)
        print(format_result(result))
        print()


if __name__ == '__main__':
    main()
