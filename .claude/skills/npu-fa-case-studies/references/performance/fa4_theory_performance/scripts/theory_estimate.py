#!/usr/bin/env python3
"""
FA4 theory performance estimates.
Respects MODE (0/1/2) path model from fa_performance_dn_kernel.cpp.

Example:
  python theory_estimate.py --s0 128 --s1 512 --mode 0 --skip_rescale
"""

from __future__ import annotations

import argparse
import math
import numpy as np
import matplotlib.colors as mcolors
import matplotlib.pyplot as plt

np.random.seed(20)

MODES: dict[int, dict[str, str]] = {
    0: {
        "name": "ALL_GM_PATH",
        "qk": "L0C -> GM -> UB (TSTORE/TLOAD)",
        "p": "UB -> GM -> L1 (TSTORE/TLOAD)",
        "pv": "L0C -> GM -> UB (TSTORE/TLOAD)",
        "note": "All Cube<->Vec intermediates round-trip through GM; typically highest MTE/sync pressure.",
    },
    1: {
        "name": "ALL_UB_PATH",
        "qk": "L0C -> UB (TMOV)",
        "p": "UB -> L1 (TMOV ND2NZ + TINSERT)",
        "pv": "L0C -> UB (TMOV)",
        "note": "No GM round-trip on QK/P/PV intermediates; UF_ENABLE must be 0 in kernel.",
    },
    2: {
        "name": "QK_PV_UB_ONLY",
        "qk": "L0C -> UB (TMOV)",
        "p": "UB -> GM -> L1 (TSTORE/TLOAD)",
        "pv": "L0C -> UB (TMOV)",
        "note": "Default kernel mode; P path still uses GM (between mode 0 and 1 for GM traffic).",
    },
}

# estimation cycles from CA model
kernel_overhead_cycles = 800.0
kernel_tail_cycles = 200.0

# pipeline related parameters
kFaCvFifoSize = 8
srcVecTNBuffers = 2    # Vec ping-pong for QK load
xexpVecTNBuffers = 2    # Vec ping-pong for x_exp output
outOTileNBuffers = 2

# A5 parameters
vec_cores = 2
#TODO: MTE can be dual issue, need some approximation
bw_gm_to_l1 = 30.0  #DDR wr bandwidth
bw_gm_to_ub = 30.0  #DDR wr bandwidth
bw_ub_to_gm = 30.0  #DDR wr bandwidth
bw_ub_to_l1 = 128.0
bw_l1_to_l0a = 256.0
bw_l1_to_l0b = 256.0
bw_l1_to_l0amx = 32.0
bw_l1_to_l0bmx = 32.0
bw_fixp_to_gm = 128.0
bw_fixp_to_ub = 128.0
ssb_bw = 8.0
l1_size = 524288
l0a_size = 65536
l0amx_size = 4096
l0b_size = 65536
l0bmx_size = 4096
mte2_ratio = 1.0
mte1_ratio = 1.0
compute_ratio = 1.0
fixpipe_ratio = 1.0
mte3_ratio = 1.0
ub_to_l1_ratio = 1.0


# customize to be 128*128 tile
def compute_qk_theory_cycles(m, k, n, datatype: str, first_tile: bool, mode: int) -> float:
    if datatype != "mxfp8" and datatype != "fp16":
        raise  AssertionError("not implemented")
    np_dtype = np.int8 if datatype == "mxfp8" else np.float16
    if mode == 0:
        # MTE2: GM -> L1 transfers for Q, K matrices
        mte2_q_transfer_cycles = m * k * np.dtype(np_dtype).itemsize / bw_gm_to_l1
        mte2_k_transfer_cycles = n * k * np.dtype(np_dtype).itemsize / bw_gm_to_l1
        k_scale = k /32 if k / 32 > 32 else 32
        mte2_q_scale_transfer_cycles = m * k_scale * np.dtype(np_dtype).itemsize / bw_gm_to_l1
        mte2_k_scale_transfer_cycles = n * k_scale * np.dtype(np_dtype).itemsize / bw_gm_to_l1
        if first_tile:
            mte2_total_transfer_cycles = (mte2_q_transfer_cycles + mte2_k_transfer_cycles + mte2_q_scale_transfer_cycles + mte2_k_scale_transfer_cycles)
            # mte2_total_transfer_cycles = max(mte2_q_transfer_cycles, mte2_k_transfer_cycles, mte2_q_scale_transfer_cycles, mte2_k_scale_transfer_cycles)
        else:
            mte2_total_transfer_cycles = (mte2_k_transfer_cycles + mte2_k_scale_transfer_cycles)
            # mte2_total_transfer_cycles = max(mte2_k_transfer_cycles, mte2_k_scale_transfer_cycles)
        # MTE1: L1 -> L0A/L0B transfers for cube inputs
        mte1_l0a_transfer_cycles = m * k * np.dtype(np_dtype).itemsize  / bw_l1_to_l0a
        mte1_l0b_transfer_cycles = k * n * np.dtype(np_dtype).itemsize / bw_l1_to_l0b
        mte1_l0a_scale_transfer_cycles = m * k_scale * np.dtype(np_dtype).itemsize  / bw_l1_to_l0amx
        mte1_l0b_scale_transfer_cycles = n * k_scale * np.dtype(np_dtype).itemsize  / bw_l1_to_l0bmx
        mte1_total_transfer_cycles = max(mte1_l0a_transfer_cycles, mte1_l0b_transfer_cycles, mte1_l0a_scale_transfer_cycles, mte1_l0b_scale_transfer_cycles)
        # CUBE: Matrix multiplication compute
        if datatype == "mxfp8":
            cube_compute_cycles = (m * k * n) / (16 * 32 * 16)
        elif datatype == "fp16":
            cube_compute_cycles = (m * k * n) / (16 * 16 * 16)
        # FIXP: Output processing and GM store
        fixp_output_cycles = (m * n * np.dtype(np.float32).itemsize) / bw_fixp_to_gm
        
        total_cycles = mte2_total_transfer_cycles / mte2_ratio + mte1_total_transfer_cycles / mte1_ratio + cube_compute_cycles / compute_ratio + fixp_output_cycles / fixpipe_ratio
        compute_cycles = total_cycles - fixp_output_cycles / fixpipe_ratio
        
        # Print bottleneck analysis
        # print(f"QK Mode 0 Bottleneck Analysis:")
        # print(f"  MTE2 transfer: {mte2_total_transfer_cycles / mte2_ratio:.1f} cycles")
        # print(f"  MTE1 transfer: {mte1_total_transfer_cycles / mte1_ratio:.1f} cycles")
        # print(f"  CUBE compute: {cube_compute_cycles / compute_ratio:.1f} cycles")
        # print(f"  FIXP output: {fixp_output_cycles / fixpipe_ratio:.1f} cycles")
        
        return total_cycles, compute_cycles
    elif mode == 1:
        # MTE2: GM -> L1 transfers for Q, K matrices
        mte2_q_transfer_cycles = m * k * np.dtype(np_dtype).itemsize / bw_gm_to_l1
        mte2_k_transfer_cycles = n * k * np.dtype(np_dtype).itemsize / bw_gm_to_l1
        k_scale = k /32 if k / 32 > 32 else 32
        mte2_q_scale_transfer_cycles = m * k_scale * np.dtype(np_dtype).itemsize / bw_gm_to_l1
        mte2_k_scale_transfer_cycles = n * k_scale * np.dtype(np_dtype).itemsize / bw_gm_to_l1
        if first_tile:
            mte2_total_transfer_cycles = (mte2_q_transfer_cycles + mte2_k_transfer_cycles + mte2_q_scale_transfer_cycles + mte2_k_scale_transfer_cycles)
            # mte2_total_transfer_cycles = max(mte2_q_transfer_cycles, mte2_k_transfer_cycles, mte2_q_scale_transfer_cycles, mte2_k_scale_transfer_cycles)
        else:
            mte2_total_transfer_cycles = (mte2_k_transfer_cycles + mte2_k_scale_transfer_cycles)
            # mte2_total_transfer_cycles = max(mte2_k_transfer_cycles, mte2_k_scale_transfer_cycles)
        # MTE1: L1 -> L0A/L0B transfers for cube inputs
        mte1_l0a_transfer_cycles = m * k * np.dtype(np_dtype).itemsize  / bw_l1_to_l0a
        mte1_l0b_transfer_cycles = k * n * np.dtype(np_dtype).itemsize / bw_l1_to_l0b
        mte1_l0a_scale_transfer_cycles = m * k_scale * np.dtype(np_dtype).itemsize  / bw_l1_to_l0amx
        mte1_l0b_scale_transfer_cycles = n * k_scale * np.dtype(np_dtype).itemsize  / bw_l1_to_l0bmx
        mte1_total_transfer_cycles = max(mte1_l0a_transfer_cycles, mte1_l0b_transfer_cycles, mte1_l0a_scale_transfer_cycles, mte1_l0b_scale_transfer_cycles)
        # CUBE: Matrix multiplication compute
        if datatype == "mxfp8":
            cube_compute_cycles = (m * k * n) / (16 * 32 * 16)
        elif datatype == "fp16":
            cube_compute_cycles = (m * k * n) / (16 * 16 * 16)
        # TMOV: FIXP output to UB instead of GM
        tmov_output_cycles = m * n * np.dtype(np.float32).itemsize / 2 / bw_fixp_to_ub
        total_cycles = mte2_total_transfer_cycles / mte2_ratio + mte1_total_transfer_cycles / mte1_ratio + cube_compute_cycles / compute_ratio + tmov_output_cycles
        compute_cycles = total_cycles - tmov_output_cycles
        
        # Print bottleneck analysis
        # print(f"QK Mode 1 Bottleneck Analysis:")
        # print(f"  MTE2 transfer: {mte2_total_transfer_cycles / mte2_ratio:.1f} cycles")
        # print(f"  MTE1 transfer: {mte1_total_transfer_cycles / mte1_ratio:.1f} cycles")
        # print(f"  CUBE compute: {cube_compute_cycles / compute_ratio:.1f} cycles")
        # print(f"  TMOV output: {tmov_output_cycles:.1f} cycles")
        
        return total_cycles, compute_cycles
    else:
        # MTE2: GM -> L1 transfers for Q, K matrices
        mte2_q_transfer_cycles = m * k * np.dtype(np_dtype).itemsize / bw_gm_to_l1
        mte2_k_transfer_cycles = n * k * np.dtype(np_dtype).itemsize / bw_gm_to_l1
        k_scale = k /32 if k / 32 > 32 else 32
        mte2_q_scale_transfer_cycles = m * k_scale * np.dtype(np_dtype).itemsize / bw_gm_to_l1
        mte2_k_scale_transfer_cycles = n * k_scale * np.dtype(np_dtype).itemsize / bw_gm_to_l1
        if first_tile:
            mte2_total_transfer_cycles = (mte2_q_transfer_cycles + mte2_k_transfer_cycles + mte2_q_scale_transfer_cycles + mte2_k_scale_transfer_cycles)
            # mte2_total_transfer_cycles = max(mte2_q_transfer_cycles, mte2_k_transfer_cycles, mte2_q_scale_transfer_cycles, mte2_k_scale_transfer_cycles)
        else:
            mte2_total_transfer_cycles = (mte2_k_transfer_cycles + mte2_k_scale_transfer_cycles)
            # mte2_total_transfer_cycles = max(mte2_k_transfer_cycles, mte2_k_scale_transfer_cycles)
        # MTE1: L1 -> L0A/L0B transfers for cube inputs
        mte1_l0a_transfer_cycles = m * k * np.dtype(np_dtype).itemsize  / bw_l1_to_l0a
        mte1_l0b_transfer_cycles = k * n * np.dtype(np_dtype).itemsize / bw_l1_to_l0b
        mte1_l0a_scale_transfer_cycles = m * k_scale * np.dtype(np_dtype).itemsize  / bw_l1_to_l0amx
        mte1_l0b_scale_transfer_cycles = n * k_scale * np.dtype(np_dtype).itemsize  / bw_l1_to_l0bmx
        mte1_total_transfer_cycles = max(mte1_l0a_transfer_cycles, mte1_l0b_transfer_cycles, mte1_l0a_scale_transfer_cycles, mte1_l0b_scale_transfer_cycles)
        # CUBE: Matrix multiplication compute
        if datatype == "mxfp8":
            cube_compute_cycles = (m * k * n) / (16 * 32 * 16)
        elif datatype == "fp16":
            cube_compute_cycles = (m * k * n) / (16 * 16 * 16)
        # TMOV: FIXP output to UB instead of GM
        tmov_output_cycles = m * n * np.dtype(np.float32).itemsize / 2 / bw_fixp_to_ub
        total_cycles = mte2_total_transfer_cycles / mte2_ratio + mte1_total_transfer_cycles / mte1_ratio + cube_compute_cycles / compute_ratio + tmov_output_cycles
        compute_cycles = total_cycles - tmov_output_cycles
        
        # Print bottleneck analysis
        # print(f"QK Mode 2 Bottleneck Analysis:")
        # print(f"  MTE2 transfer: {mte2_total_transfer_cycles / mte2_ratio:.1f} cycles")
        # print(f"  MTE1 transfer: {mte1_total_transfer_cycles / mte1_ratio:.1f} cycles")
        # print(f"  CUBE compute: {cube_compute_cycles / compute_ratio:.1f} cycles")
        # print(f"  TMOV output: {tmov_output_cycles:.1f} cycles")
        
        return total_cycles, compute_cycles

# customize to be 128*64 DN tile for vec0 and vec1
def compute_p_theory_cycles(s0, s1, mode: int, init: bool, datatype: str="mxfp8") -> float:
    if datatype != "mxfp8" and datatype != "fp16":
        raise AssertionError("not implemented")
    np_dtype = np.int8 if datatype == "mxfp8" else np.float16
    elem_bytes = float(np.dtype(np_dtype).itemsize)
    #TODO: VF overhead
    if mode == 0:
        # fused tsoftmax + tquant, unroll 4 on AIV
        # vf fusion reference: npu_skills/performance/case-studies
        mte2_fp32_input_cycles = s0 * s1 * 4 / bw_gm_to_ub    # AIV MTE2: GM -> UB for fp32 input

        if init:
            vec_vf_fusion_compute_cycles = 700.0
        else:
            vec_vf_fusion_compute_cycles = 800.0

        s1_scale = s1 / 32 if s1 / 32 > 32 else 32
        x_exp_cycles = s0 * s1 * elem_bytes / bw_ub_to_gm    # AIV MTE3: P value output
        x_exp_scale_cycles = s0 * s1_scale * elem_bytes / bw_ub_to_gm    # AIV MTE3: P scale output
        mte3_fp32_output_cycles = x_exp_cycles + x_exp_scale_cycles    # AIV MTE3: UB -> GM

        total_cycles = mte2_fp32_input_cycles / mte2_ratio + vec_vf_fusion_compute_cycles + mte3_fp32_output_cycles / mte3_ratio
        # print(f"[compute_p mode=0] mte2_fp32_input={mte2_fp32_input_cycles / mte2_ratio:.1f}, vec_vf_compute={vec_vf_fusion_compute_cycles:.1f}, mte3_fp32_output={mte3_fp32_output_cycles / mte3_ratio:.1f}, total={total_cycles:.1f}")
        # return total_cycles, mte2_fp32_input_cycles / mte2_ratio, mte2_fp32_input_cycles / mte2_ratio + vec_vf_fusion_compute_cycles
        # vector bound not mte bound, assume mte2 already finished
        return total_cycles, mte2_fp32_input_cycles / mte2_ratio, vec_vf_fusion_compute_cycles
    elif mode == 1:
        # fused tsoftmax + tquant + tmov, unroll 4 on AIV
        # vf fusion reference: npu_skills/performance/case-studies
        # mte2_fp32_input_cycles = s0 * s1 * 4 / bw_gm_to_ub    # AIV MTE2: GM -> UB for fp32 input
        mte2_fp32_input_cycles = 0

        if init:
            vec_vf_fusion_compute_cycles = 700.0
        else:
            vec_vf_fusion_compute_cycles = 800.0

        s1_scale = s1 /32 if s1 / 32 > 32 else 32
        x_exp_cycles = s0 * s1 * elem_bytes / bw_ub_to_l1    # AIV UB -> L1 transfer for P values
        x_exp_scale_cycles = s0 * s1_scale * elem_bytes / bw_ub_to_l1    # AIV UB -> L1 transfer for P scale
        vec_ub_to_l1_cycles = x_exp_cycles + x_exp_scale_cycles    # VEC path on AIV hardware

        total_cycles = mte2_fp32_input_cycles / mte2_ratio + vec_vf_fusion_compute_cycles + vec_ub_to_l1_cycles / ub_to_l1_ratio
        # print(f"[compute_p mode=1] mte2_fp32_input={mte2_fp32_input_cycles / mte2_ratio:.1f}, vec_vf_compute={vec_vf_fusion_compute_cycles:.1f}, vec_ub_to_l1={vec_ub_to_l1_cycles / ub_to_l1_ratio:.1f}, total={total_cycles:.1f}")
        # return total_cycles, mte2_fp32_input_cycles / mte2_ratio, mte2_fp32_input_cycles / mte2_ratio + vec_vf_fusion_compute_cycles
        # vector bound not mte bound, assume mte2 already finished
        return total_cycles, mte2_fp32_input_cycles / mte2_ratio, vec_vf_fusion_compute_cycles
    else:
        # fused tsoftmax + tquant, unroll 4 on AIV
        # vf fusion reference: npu_skills/performance/case-studies
        # mte2_fp32_input_cycles = s0 * s1 * 4 / bw_gm_to_ub    # AIV MTE2: GM -> UB for fp32 input
        mte2_fp32_input_cycles = 0

        if init:
            vec_vf_fusion_compute_cycles = 700.0
        else:
            vec_vf_fusion_compute_cycles = 800.0

        s1_scale = s1 /32 if s1 / 32 > 32 else 32
        x_exp_cycles = s0 * s1 * elem_bytes / bw_ub_to_gm    # AIV MTE3: P value output
        x_exp_scale_cycles = s0 * s1_scale * elem_bytes / bw_ub_to_gm    # AIV MTE3: P scale output
        mte3_fp32_output_cycles = x_exp_cycles + x_exp_scale_cycles    # AIV MTE3: UB -> GM

        total_cycles = mte2_fp32_input_cycles / mte2_ratio + vec_vf_fusion_compute_cycles + mte3_fp32_output_cycles / mte3_ratio
        # print(f"[compute_p mode=2] mte2_fp32_input={mte2_fp32_input_cycles / mte2_ratio:.1f}, vec_vf_compute={vec_vf_fusion_compute_cycles:.1f}, mte3_fp32_output={mte3_fp32_output_cycles / mte3_ratio:.1f}, total={total_cycles:.1f}")
        # return total_cycles, mte2_fp32_input_cycles / mte2_ratio, mte2_fp32_input_cycles / mte2_ratio + vec_vf_fusion_compute_cycles
        # vector bound not mte bound, assume mte2 already finished
        return total_cycles, mte2_fp32_input_cycles / mte2_ratio, vec_vf_fusion_compute_cycles

# customize to be 128*128 tile
def compute_pv_theory_cycles(m, k, n, datatype: str, first_tile: bool, mode: int) -> float:
    if datatype != "mxfp8" and datatype != "fp16":
        raise AssertionError("not implemented")
    np_dtype = np.int8 if datatype == "mxfp8" else np.float16
    if mode == 0:
        # MTE2: GM -> L1 transfers for V, O matrices (ND2NZ format)
        mte2_v_transfer_cycles = m * k * np.dtype(np_dtype).itemsize / bw_gm_to_l1
        mte2_o_transfer_cycles = n * k * np.dtype(np_dtype).itemsize / bw_gm_to_l1
        k_scale = k /32 if k / 32 > 32 else 32
        mte2_v_scale_transfer_cycles = m * k_scale * np.dtype(np_dtype).itemsize / bw_gm_to_l1
        mte2_o_scale_transfer_cycles = n * k_scale * np.dtype(np_dtype).itemsize / bw_gm_to_l1
        mte2_total_transfer_cycles = (mte2_v_transfer_cycles + mte2_o_transfer_cycles + mte2_v_scale_transfer_cycles + mte2_o_scale_transfer_cycles)
        # mte2_total_transfer_cycles = max(mte2_v_transfer_cycles, mte2_o_transfer_cycles, mte2_v_scale_transfer_cycles, mte2_o_scale_transfer_cycles)
        # MTE1: L1 -> L0A/L0B transfers for cube inputs
        mte1_l0a_transfer_cycles = m * k * np.dtype(np_dtype).itemsize / bw_l1_to_l0a
        mte1_l0b_transfer_cycles = k * n * np.dtype(np_dtype).itemsize / bw_l1_to_l0b
        mte1_l0a_scale_transfer_cycles = m * k_scale * np.dtype(np_dtype).itemsize / bw_l1_to_l0amx
        mte1_l0b_scale_transfer_cycles = n * k_scale * np.dtype(np_dtype).itemsize / bw_l1_to_l0bmx
        mte1_total_transfer_cycles = max(mte1_l0a_transfer_cycles, mte1_l0b_transfer_cycles, mte1_l0a_scale_transfer_cycles, mte1_l0b_scale_transfer_cycles)
        # CUBE: Matrix multiplication compute
        if datatype == "mxfp8":
            cube_compute_cycles = (m * k * n) / (16 * 32 * 16)
        elif datatype == "fp16":
            cube_compute_cycles = (m * k * n) / (16 * 16 * 16)
        # FIXP: Output processing and GM store
        fixp_output_cycles = (m * n * np.dtype(np.float32).itemsize) / bw_fixp_to_gm
        
        total_cycles = mte2_total_transfer_cycles / mte2_ratio + mte1_total_transfer_cycles / mte1_ratio + cube_compute_cycles / compute_ratio + fixp_output_cycles / fixpipe_ratio
        load_bound_cycles = mte2_total_transfer_cycles / mte2_ratio
        compute_cycles = total_cycles - fixp_output_cycles / fixpipe_ratio
        
        # Print bottleneck analysis
        # print(f"PV Mode 0 Bottleneck Analysis:")
        # print(f"  MTE2 transfer: {mte2_total_transfer_cycles / mte2_ratio:.1f} cycles")
        # print(f"  MTE1 transfer: {mte1_total_transfer_cycles / mte1_ratio:.1f} cycles")
        # print(f"  CUBE compute: {cube_compute_cycles / compute_ratio:.1f} cycles")
        # print(f"  FIXP output: {fixp_output_cycles / fixpipe_ratio:.1f} cycles")
        
        return total_cycles, load_bound_cycles, compute_cycles
    elif mode == 1:
        # MTE1: L1 -> L0A/L0B transfers for cube inputs (no MTE2 since data already in L1 from previous stages)
        k_scale = k /32 if k / 32 > 32 else 32
        mte1_l0a_transfer_cycles = m * k * np.dtype(np_dtype).itemsize / bw_l1_to_l0a
        mte1_l0b_transfer_cycles = k * n * np.dtype(np_dtype).itemsize / bw_l1_to_l0b
        mte1_l0a_scale_transfer_cycles = m * k_scale * np.dtype(np_dtype).itemsize / bw_l1_to_l0a
        mte1_l0b_scale_transfer_cycles = n * k_scale * np.dtype(np_dtype).itemsize / bw_l1_to_l0b
        mte1_total_transfer_cycles = max(mte1_l0a_transfer_cycles, mte1_l0b_transfer_cycles, mte1_l0a_scale_transfer_cycles, mte1_l0b_scale_transfer_cycles)
        # CUBE: Matrix multiplication compute
        if datatype == "mxfp8":
            cube_compute_cycles = (m * k * n) / (16 * 32 * 16)
        elif datatype == "fp16":
            cube_compute_cycles = (m * k * n) / (16 * 16 * 16)
        # TMOV: FIXP output to UB instead of GM
        tmov_output_cycles = m * n * np.dtype(np.float32).itemsize / 2 / bw_fixp_to_ub
        total_cycles = mte1_total_transfer_cycles / mte1_ratio + cube_compute_cycles / compute_ratio + tmov_output_cycles
        load_cycles = 0  # No MTE2 load in this mode
        compute_cycles = total_cycles - tmov_output_cycles
        
        # Print bottleneck analysis
        # print(f"PV Mode 1 Bottleneck Analysis:")
        # print(f"  MTE1 transfer: {mte1_total_transfer_cycles / mte1_ratio:.1f} cycles")
        # print(f"  CUBE compute: {cube_compute_cycles / compute_ratio:.1f} cycles")
        # print(f"  TMOV output: {tmov_output_cycles:.1f} cycles")
        
        return total_cycles, load_cycles, compute_cycles
    else:
        # MTE2: GM -> L1 transfers for V, O matrices (ND2NZ format)
        mte2_v_transfer_cycles = m * k * np.dtype(np_dtype).itemsize / bw_gm_to_l1
        mte2_o_transfer_cycles = n * k * np.dtype(np_dtype).itemsize / bw_gm_to_l1
        k_scale = k /32 if k / 32 > 32 else 32
        mte2_v_scale_transfer_cycles = m * k_scale * np.dtype(np_dtype).itemsize / bw_gm_to_l1
        mte2_o_scale_transfer_cycles = n * k_scale * np.dtype(np_dtype).itemsize / bw_gm_to_l1
        mte2_total_transfer_cycles = (mte2_v_transfer_cycles + mte2_o_transfer_cycles + mte2_v_scale_transfer_cycles + mte2_o_scale_transfer_cycles)
        # mte2_total_transfer_cycles = max(mte2_v_transfer_cycles, mte2_o_transfer_cycles, mte2_v_scale_transfer_cycles, mte2_o_scale_transfer_cycles)
        # MTE1: L1 -> L0A/L0B transfers for cube inputs
        mte1_l0a_transfer_cycles = m * k * np.dtype(np_dtype).itemsize / bw_l1_to_l0a
        mte1_l0b_transfer_cycles = k * n * np.dtype(np_dtype).itemsize / bw_l1_to_l0b
        mte1_l0a_scale_transfer_cycles = m * k_scale * np.dtype(np_dtype).itemsize / bw_l1_to_l0a
        mte1_l0b_scale_transfer_cycles = n * k_scale * np.dtype(np_dtype).itemsize / bw_l1_to_l0b
        mte1_total_transfer_cycles = max(mte1_l0a_transfer_cycles, mte1_l0b_transfer_cycles, mte1_l0a_scale_transfer_cycles, mte1_l0b_scale_transfer_cycles)
        # CUBE: Matrix multiplication compute
        if datatype == "mxfp8":
            cube_compute_cycles = (m * k * n) / (16 * 32 * 16)
        elif datatype == "fp16":
            cube_compute_cycles = (m * k * n) / (16 * 16 * 16)
        # TMOV: FIXP output to UB instead of GM
        tmov_output_cycles = m * n * np.dtype(np.float32).itemsize / 2 / bw_fixp_to_ub
        total_cycles = mte2_total_transfer_cycles / mte2_ratio + mte1_total_transfer_cycles / mte1_ratio + cube_compute_cycles / compute_ratio + tmov_output_cycles
        load_cycles = mte2_total_transfer_cycles / mte2_ratio
        compute_cycles = total_cycles - tmov_output_cycles
        
        # Print bottleneck analysis
        # print(f"PV Mode 2 Bottleneck Analysis:")
        # print(f"  MTE2 transfer: {mte2_total_transfer_cycles / mte2_ratio:.1f} cycles")
        # print(f"  MTE1 transfer: {mte1_total_transfer_cycles / mte1_ratio:.1f} cycles")
        # print(f"  CUBE compute: {cube_compute_cycles / compute_ratio:.1f} cycles")
        # print(f"  TMOV output: {tmov_output_cycles:.1f} cycles")
        
        return total_cycles, load_cycles, compute_cycles

# customize to be 128*64 ND tile for vec0 and vec1
def compute_gu_theory_cycles(s0, s1, mode: int, last_tile: bool, datatype: str = "mxfp8") -> float:
    # fused tmul + tadd + tdiv on AIV (accumulator / output modeled as fp32 for both mxfp8 and fp16 FA)
    if datatype != "mxfp8" and datatype != "fp16":
        raise AssertionError("not implemented")
    
    if mode == 0:
        mte2_fp32_input_cycles = s0 * s1 * 4 / bw_gm_to_ub    # AIV MTE2: GM -> UB for fp32 input
    else:
        mte2_fp32_input_cycles = 0
    
    if last_tile:
        vec_vf_fusion_compute_cycles = 300.0
    else:
        vec_vf_fusion_compute_cycles = 130.0

    mte3_fp32_output_cycles = s0 * s1 * 4 / bw_ub_to_gm    # AIV MTE3: UB -> GM for fp32 output

    total_cycles = mte2_fp32_input_cycles / mte2_ratio + vec_vf_fusion_compute_cycles + mte3_fp32_output_cycles / mte3_ratio
    # print(f"[compute_gu] mte2_fp32_input={mte2_fp32_input_cycles / mte2_ratio:.1f}, vec_vf_compute={vec_vf_fusion_compute_cycles:.1f}, mte3_fp32_output={mte3_fp32_output_cycles / mte3_ratio:.1f}, total={total_cycles:.1f}")

    mte3_output_cycles = mte3_fp32_output_cycles / mte3_ratio
    # return total_cycles, total_cycles - mte3_output_cycles
    # vector bound not mte bound
    return total_cycles, vec_vf_fusion_compute_cycles, mte3_output_cycles


def qk_timeline(
    m: float, k: float, n: float, first_tile: bool, mode: int, datatype: str = "mxfp8"
) -> tuple[float, float, float, float]:
    """
    Unified QK stage timeline with all phases: load (MTE2), pre-compute (MTE1), compute (CUBE), and store.

    Returns:
        mte2_scaled: GM→L1 MTE2 portion only (for timeline bar).
        pre_cube: cycles from QK stage start until CUBE begins (MTE2 + MTE1).
        cube_dur: CUBE matmul duration only (scaled).
        store_dur: QK output phase (FIXP→GM or TMOV→UB).
    """
    if datatype != "mxfp8" and datatype != "fp16":
        raise AssertionError("not implemented")
    np_dtype = np.int8 if datatype == "mxfp8" else np.float16
    ib = float(np.dtype(np_dtype).itemsize)
    # Load phase (MTE2 + MTE1)
    k_scale = k / 32 if k / 32 > 32 else 32
    mte2_q_transfer_cycles = m * k * ib / bw_gm_to_l1
    mte2_k_transfer_cycles = n * k * ib / bw_gm_to_l1
    mte2_q_scale_transfer_cycles = m * k_scale * ib / bw_gm_to_l1
    mte2_k_scale_transfer_cycles = n * k_scale * ib / bw_gm_to_l1
    if first_tile:
        mte2_total_transfer_cycles = (
            mte2_q_transfer_cycles + mte2_k_transfer_cycles + mte2_q_scale_transfer_cycles + mte2_k_scale_transfer_cycles
        )
    else:
        mte2_total_transfer_cycles = mte2_k_transfer_cycles + mte2_k_scale_transfer_cycles
    mte2_scaled = mte2_total_transfer_cycles / mte2_ratio

    mte1_l0a_transfer_cycles = m * k * ib / bw_l1_to_l0a
    mte1_l0b_transfer_cycles = k * n * ib / bw_l1_to_l0b
    mte1_l0a_scale_transfer_cycles = m * k_scale * ib / bw_l1_to_l0amx
    mte1_l0b_scale_transfer_cycles = n * k_scale * ib / bw_l1_to_l0bmx
    mte1_total_transfer_cycles = max(
        mte1_l0a_transfer_cycles,
        mte1_l0b_transfer_cycles,
        mte1_l0a_scale_transfer_cycles,
        mte1_l0b_scale_transfer_cycles,
    )
    mte1_scaled = mte1_total_transfer_cycles / mte1_ratio
    pre_cube = mte2_scaled + mte1_scaled

    # Compute phase (CUBE)
    if datatype == "mxfp8":
        cube_compute_cycles = (m * k * n) / (16 * 32 * 16)
    else:
        cube_compute_cycles = (m * k * n) / (16 * 16 * 16)
    cube_dur = cube_compute_cycles / compute_ratio

    # Store phase
    if mode == 0:
        store_dur = (m * n * np.dtype(np.float32).itemsize) / bw_fixp_to_gm / fixpipe_ratio
    else:  # modes 1 & 2
        store_dur = m * n * np.dtype(np.float32).itemsize / 2 / bw_fixp_to_ub

    return mte2_scaled, pre_cube, cube_dur, store_dur


def pv_timeline(m: float, k: float, n: float, mode: int, datatype: str = "mxfp8") -> tuple[float, float, float, float]:
    """
    Unified PV stage timeline with all phases: load (MTE2), pre-compute (MTE1), compute (CUBE), and store.

    Returns:
        mte2_scaled: GM→L1 MTE2 portion only (for timeline bar).
        pre_cube: cycles from PV stage start until CUBE (MTE2 + MTE1; MTE1-only in mode 1).
        cube_dur: CUBE matmul duration only.
        store_dur: PV output phase (FIXP→GM or TMOV→UB).
    """
    if datatype != "mxfp8" and datatype != "fp16":
        raise AssertionError("not implemented")
    np_dtype = np.int8 if datatype == "mxfp8" else np.float16
    ib = float(np.dtype(np_dtype).itemsize)
    k_scale = k / 32 if k / 32 > 32 else 32
    if datatype == "mxfp8":
        cube_compute_cycles = (m * k * n) / (16 * 32 * 16)
    else:
        cube_compute_cycles = (m * k * n) / (16 * 16 * 16)
    cube_dur = cube_compute_cycles / compute_ratio
    
    if mode == 0:
        mte2_v_transfer_cycles = m * k * ib / bw_gm_to_l1
        mte2_o_transfer_cycles = n * k * ib / bw_gm_to_l1
        mte2_v_scale_transfer_cycles = m * k_scale * ib / bw_gm_to_l1
        mte2_o_scale_transfer_cycles = n * k_scale * ib / bw_gm_to_l1
        mte2_total_transfer_cycles = (
            mte2_v_transfer_cycles + mte2_o_transfer_cycles + mte2_v_scale_transfer_cycles + mte2_o_scale_transfer_cycles
        )
        mte2_scaled = mte2_total_transfer_cycles / mte2_ratio
        mte1_l0a_transfer_cycles = m * k * ib / bw_l1_to_l0a
        mte1_l0b_transfer_cycles = k * n * ib / bw_l1_to_l0b
        mte1_l0a_scale_transfer_cycles = m * k_scale * ib / bw_l1_to_l0amx
        mte1_l0b_scale_transfer_cycles = n * k_scale * ib / bw_l1_to_l0bmx
        mte1_total_transfer_cycles = max(
            mte1_l0a_transfer_cycles,
            mte1_l0b_transfer_cycles,
            mte1_l0a_scale_transfer_cycles,
            mte1_l0b_scale_transfer_cycles,
        )
        mte1_scaled = mte1_total_transfer_cycles / mte1_ratio
        pre_cube = mte2_scaled + mte1_scaled
        store_dur = (m * n * np.dtype(np.float32).itemsize) / bw_fixp_to_gm / fixpipe_ratio
        return mte2_scaled, pre_cube, cube_dur, store_dur
    
    if mode == 1:
        mte2_scaled = 0.0
        mte1_l0a_transfer_cycles = m * k * ib / bw_l1_to_l0a
        mte1_l0b_transfer_cycles = k * n * ib / bw_l1_to_l0b
        mte1_l0a_scale_transfer_cycles = m * k_scale * ib / bw_l1_to_l0a
        mte1_l0b_scale_transfer_cycles = n * k_scale * ib / bw_l1_to_l0b
        mte1_total_transfer_cycles = max(
            mte1_l0a_transfer_cycles,
            mte1_l0b_transfer_cycles,
            mte1_l0a_scale_transfer_cycles,
            mte1_l0b_scale_transfer_cycles,
        )
        pre_cube = mte1_total_transfer_cycles / mte1_ratio
        store_dur = m * n * np.dtype(np.float32).itemsize / 2 / bw_fixp_to_ub
        return mte2_scaled, pre_cube, cube_dur, store_dur
    
    # mode 2
    mte2_v_transfer_cycles = m * k * ib / bw_gm_to_l1
    mte2_o_transfer_cycles = n * k * ib / bw_gm_to_l1
    mte2_v_scale_transfer_cycles = m * k_scale * ib / bw_gm_to_l1
    mte2_o_scale_transfer_cycles = n * k_scale * ib / bw_gm_to_l1
    mte2_total_transfer_cycles = (
        mte2_v_transfer_cycles + mte2_o_transfer_cycles + mte2_v_scale_transfer_cycles + mte2_o_scale_transfer_cycles
    )
    mte2_scaled = mte2_total_transfer_cycles / mte2_ratio
    mte1_l0a_transfer_cycles = m * k * ib / bw_l1_to_l0a
    mte1_l0b_transfer_cycles = k * n * ib / bw_l1_to_l0b
    mte1_l0a_scale_transfer_cycles = m * k_scale * ib / bw_l1_to_l0a
    mte1_l0b_scale_transfer_cycles = n * k_scale * ib / bw_l1_to_l0b
    mte1_total_transfer_cycles = max(
        mte1_l0a_transfer_cycles,
        mte1_l0b_transfer_cycles,
        mte1_l0a_scale_transfer_cycles,
        mte1_l0b_scale_transfer_cycles,
    )
    mte1_scaled = mte1_total_transfer_cycles / mte1_ratio
    pre_cube = mte2_scaled + mte1_scaled
    store_dur = m * n * np.dtype(np.float32).itemsize / 2 / bw_fixp_to_ub
    return mte2_scaled, pre_cube, cube_dur, store_dur


def p_timeline(
    p_load: float,
    p_compute: float,
    s0: float,
    s1: float,
    mode: int,
    datatype: str = "mxfp8",
) -> tuple[float, float, float, float]:
    """
    Unified P stage timeline with all phases: load (MTE2), compute (vec fusion), and store (MTE3).

    Returns:
        mte2_dur: MTE2 load duration (= p_load).
        offset_to_vec: Offset from stage start to vec compute start (= p_load).
        vec_dur: Vec fusion compute duration (= p_compute).
        store_dur: P output phase (MTE3 UB→GM or UB→L1).
    """
    if datatype != "mxfp8" and datatype != "fp16":
        raise AssertionError("not implemented")
    elem_bytes = float(np.dtype(np.int8 if datatype == "mxfp8" else np.float16).itemsize)
    # Load and compute phases from p_plot_segments
    mte2_dur = p_load
    offset_to_vec = p_load
    vec_dur = p_compute
    
    # Store phase from p_store_segments
    s1_scale = s1 / 32 if s1 / 32 > 32 else 32
    if mode == 0 or mode == 2:
        store_dur = (
            s0 * s1 * elem_bytes / bw_ub_to_gm + s0 * s1_scale * elem_bytes / bw_ub_to_gm
        ) / mte3_ratio
    else:  # mode 1
        store_dur = (
            s0 * s1 * elem_bytes / bw_ub_to_l1 + s0 * s1_scale * elem_bytes / bw_ub_to_l1
        ) / ub_to_l1_ratio
    
    return mte2_dur, offset_to_vec, vec_dur, store_dur


def gu_timeline(
    s0: float, s1: float, mode: int, last_tile: bool, datatype: str = "mxfp8"
) -> tuple[float, float, float, float]:
    """
    Unified GU stage timeline: MTE2 (GM→UB) then vec fusion, then store (MTE3 UB→GM).

    Returns:
        mte2_scaled: MTE2 portion (GM→UB input loading).
        offset_to_vec: Offset from stage start to vec fusion start (= mte2 here).
        vec_dur: Vec fusion compute duration.
        store_dur: GU output phase (MTE3 UB→GM).
    """
    if datatype != "mxfp8" and datatype != "fp16":
        raise AssertionError("not implemented")
    if mode == 0:
        mte2_fp32_input_cycles = s0 * s1 * 4 / bw_gm_to_ub
    else:
        mte2_fp32_input_cycles = 0
    mte2_scaled = mte2_fp32_input_cycles / mte2_ratio
    offset_to_vec = mte2_scaled
    vec_dur = 300.0 if last_tile else 130.0
    store_dur = s0 * s1 * 4 / bw_ub_to_gm / mte3_ratio
    return mte2_scaled, offset_to_vec, vec_dur, store_dur


def reserve_mte2_stage_start(
    natural_start: float,
    mte2_dur: float,
    mte2_available_at: float,
) -> tuple[float, float]:
    """
    Single shared MTE2 engine: stage wall-clock start is when its first MTE2 transfer can start.
    Returns (effective_stage_start, next_time_mte2_is_free).
    """
    if mte2_dur <= 0:
        return natural_start, mte2_available_at
    mte2_start = max(natural_start, mte2_available_at)
    return mte2_start, mte2_start + mte2_dur


def skip_rescale_cycles(s0, s1):
    # no need for MTE2, already in compute_p
    # tsub + trowmax
    compute_cycles = 10
    #TODO: 100-200 cycles per cross-core handshake in CA log?
    # ssbuf_cycles = 200
    ssbuf_cycles = 32 * 2 / ssb_bw    #32B wr and rd
    total_cycles = compute_cycles + ssbuf_cycles
    return total_cycles


def compute_p_start_time(compute_qk_end, p_fifo_used, compute_pv_load_end, compute_p_end):
    # return compute_qk_end if (p_fifo_used < srcVecTNBuffers) else compute_pv_load_end[srcVecTNBuffers-p_fifo_used]
    if p_fifo_used < srcVecTNBuffers:
        p_start_time = compute_qk_end
    else:
        # Buffer/resource availability for the ping-pong QK→P path — must still wait for *this*
        # tile's QK to finish (scores ready); PV load end alone can be earlier than qk_end.
        p_start_time = max(
            compute_pv_load_end[srcVecTNBuffers - 1],
            compute_qk_end,
        )
    if p_start_time < compute_p_end:
        p_start_time = compute_p_end
    return p_start_time


def align_start_to_avoid_overlaps(candidate_start, duration, blocked_intervals):
    """
    Shift candidate_start forward until [start, start + duration) does not
    overlap any blocked interval in blocked_intervals.
    """
    if duration <= 0:
        return candidate_start

    aligned_start = candidate_start
    while True:
        shifted = False
        aligned_end = aligned_start + duration
        for blocked_start, blocked_duration in blocked_intervals:
            blocked_end = blocked_start + blocked_duration
            # Half-open interval overlap check: [a_start, a_end) vs [b_start, b_end)
            if aligned_start < blocked_end and aligned_end > blocked_start:
                aligned_start = blocked_end
                shifted = True
                break
        if not shifted:
            return aligned_start


def align_start_to_avoid_overlaps_with_offset(candidate_start, offset, duration, blocked_intervals):
    """
    Shift candidate_start forward until [candidate_start + offset, candidate_start + offset + duration)
    does not overlap any blocked interval in blocked_intervals.
    """
    if duration <= 0:
        return candidate_start

    aligned_start = candidate_start
    while True:
        shifted = False
        comp_start = aligned_start + offset
        comp_end = comp_start + duration
        for blocked_start, blocked_duration in blocked_intervals:
            blocked_end = blocked_start + blocked_duration
            if comp_start < blocked_end and comp_end > blocked_start:
                aligned_start = blocked_end - offset
                shifted = True
                break
        if not shifted:
            return aligned_start


def schedule_next_qk(compute_qk_end, compute_p_load_end, qk_fifo_used):
    compute_qk_start = compute_qk_end if (qk_fifo_used < srcVecTNBuffers) else compute_p_load_end[srcVecTNBuffers-1]
    qk_fifo_used = qk_fifo_used + 1 if qk_fifo_used + 1 <= srcVecTNBuffers else srcVecTNBuffers
    return compute_qk_start, qk_fifo_used

# assume vector bound
def calculate_total_cycles(
    s0,
    h,
    s1,
    vec_s0,
    cube_s1,
    skip_rescale_arr,
    preload: int,
    mode: int,
    seralized: bool = False,
    datatype: str = "mxfp8",
) -> float:
    n_tiles = math.ceil(s1 / cube_s1)
    total_cycles = 0

    qk_intervals = []
    p_intervals = []
    pv_intervals = []
    gu_intervals = []

    qk_load_intervals = []
    p_load_intervals = []
    pv_load_intervals = []
    gu_load_intervals = []

    qk_compute_intervals = []
    p_compute_intervals = []
    pv_compute_intervals = []
    gu_compute_intervals = []

    gu_store_intervals = []
    qk_store_intervals = []
    p_store_intervals = []
    pv_store_intervals = []

    qk_plot_compute_intervals = []
    p_plot_compute_intervals = []
    pv_plot_compute_intervals = []
    gu_plot_compute_intervals = []

    qk_plot_mte2_intervals = []
    p_plot_mte2_intervals = []
    pv_plot_mte2_intervals = []
    gu_plot_mte2_intervals = []

    qk_fifo_used = 0
    p_fifo_used = 0
    gu_fifo_used = 0
    # Single MTE2 engine: next cycle at which an initial stage MTE2 transfer may begin.
    mte2_available_at = 0.0
    # Single shared MTE3 engine for GU stores
    mte3_available_at = 0.0

    tile_states = [
        {
            "qk_start": 0.0,
            "qk_cube_end": 0.0,
            "qk_end": 0.0,
            "p_start": 0.0,
            "p_end": 0.0,
            "pv_start": 0.0,
            "pv_end": 0.0,
            "pv_load_end": 1000000.0,
            "pv_cube_end": 0.0,
            "gu_start": 0.0,
            "gu_vec_end": 0.0,
            "gu_end": 0.0,
            "skip_rescale": bool(skip_rescale_arr[i]),
        }
        for i in range(n_tiles)
    ]

    total_cycles += kernel_overhead_cycles
    compute_qk_start = total_cycles
    first_qk_cycles, first_qk_compute_cycles = compute_qk_theory_cycles(s0, h, cube_s1, datatype, True, mode)
    _qk_mte20, _qk_pre0, _qk_cube_dur0, _qk_store_dur0 = qk_timeline(s0, h, cube_s1, True, mode, datatype)
    compute_qk_start, mte2_available_at = reserve_mte2_stage_start(compute_qk_start, _qk_mte20, mte2_available_at)
    compute_qk_end = compute_qk_start + first_qk_cycles
    compute_qk_cube_end = compute_qk_start + first_qk_compute_cycles
    tile_states[0]["qk_start"] = compute_qk_start
    tile_states[0]["qk_end"] = compute_qk_end
    tile_states[0]["qk_cube_end"] = compute_qk_cube_end
    qk_intervals.append((compute_qk_start, first_qk_cycles))
    qk_compute_intervals.append((compute_qk_start, first_qk_compute_cycles))
    qk_plot_mte2_intervals.append((compute_qk_start, _qk_mte20))
    qk_plot_compute_intervals.append((compute_qk_start + _qk_pre0, _qk_cube_dur0))
    qk_store_intervals.append((compute_qk_end - _qk_store_dur0, _qk_store_dur0))

    compute_p_vec_end = 0
    compute_p_end = 0
    compute_gu_vec_end = 0
    compute_gu_end = 0
    compute_p_load_end = [1000000.0] * srcVecTNBuffers
    compute_pv_load_end = [1000000.0] * srcVecTNBuffers
    compute_pv_end_per_tile = [0.0] * n_tiles
    sm2pv_consume_idx = 0
    qk_fifo_used += 1

    if seralized:
        max_pv_end = 0.0  # Track the latest PV end time across all tiles
        for i in range(n_tiles):
            tile = tile_states[i]

            p_cycles, p_load, p_compute = compute_p_theory_cycles(vec_s0, cube_s1, mode, i == 0, datatype)
            tile["p_start"] = compute_p_start_time(compute_qk_end, p_fifo_used, compute_pv_load_end, compute_p_end)
            _pmte2_se, _, _, _p_store_dur_s = p_timeline(p_load, p_compute, vec_s0, cube_s1, mode, datatype)
            tile["p_start"], mte2_available_at = reserve_mte2_stage_start(tile["p_start"], _pmte2_se, mte2_available_at)
            tile["p_end"] = tile["p_start"] + p_cycles + (skip_rescale_cycles(vec_s0, cube_s1) if tile["skip_rescale"] else 0)
            compute_p_end = tile["p_end"]
            tile["p_load_end"] = tile["p_start"] + p_load

            for j in range(srcVecTNBuffers - 1):
                compute_p_load_end[j] = compute_p_load_end[j + 1]
            compute_p_load_end[srcVecTNBuffers - 1] = tile["p_load_end"]
            p_fifo_used = p_fifo_used + 1 if p_fifo_used + 1 <= srcVecTNBuffers else srcVecTNBuffers
            p_intervals.append((tile["p_start"], tile["p_end"] - tile["p_start"]))
            _pmte2_s, _p_off_s, _p_vec_s, _p_store_dur_s = p_timeline(p_load, p_compute, vec_s0, cube_s1, mode, datatype)
            p_plot_mte2_intervals.append((tile["p_start"], _pmte2_s))
            p_plot_compute_intervals.append((tile["p_start"] + _p_off_s, _p_vec_s))
            p_store_intervals.append((tile["p_start"] + p_cycles - _p_store_dur_s, _p_store_dur_s))

            pv_cycles, pv_load, pv_compute = compute_pv_theory_cycles(s0, h, cube_s1, datatype, False, mode)
            natural_pv = tile["p_end"]
            _pv_mte2_se, _, _, _pv_store_dur_s = pv_timeline(s0, h, cube_s1, mode, datatype)
            compute_pv_start, mte2_available_at = reserve_mte2_stage_start(natural_pv, _pv_mte2_se, mte2_available_at)
            tile["pv_start"] = compute_pv_start
            tile["pv_end"] = compute_pv_start + pv_cycles
            tile["pv_load_end"] = compute_pv_start + pv_load
            pv_store_intervals.append((tile["pv_end"] - _pv_store_dur_s, _pv_store_dur_s))

            for j in range(srcVecTNBuffers - 1):
                compute_pv_load_end[j] = compute_pv_load_end[j + 1]
            compute_pv_load_end[srcVecTNBuffers - 1] = tile["pv_load_end"]
            max_pv_end = max(max_pv_end, tile["pv_load_end"])
            compute_pv_end_per_tile[i] = tile["pv_end"]

            for k in range(sm2pv_consume_idx, i + 1):
                if compute_pv_end_per_tile[k] < tile["p_end"]:
                    sm2pv_consume_idx = k + 1
                    p_fifo_used = p_fifo_used - 1 if p_fifo_used - 1 >= 0 else 0
                    break

            tile["gu_start"] = tile["pv_end"]    # GU not time-consuming and kFaCvFifoSize=8
            if tile["skip_rescale"]:
                tile["gu_end"] = tile["gu_start"]
                tile["gu_vec_end"] = tile["gu_start"]
                gu_store_intervals.append((tile["gu_start"], 0.0))
            else:
                # GU has load + compute + store phases. Store uses shared MTE3 and must be serialized.
                _gu_mte2_s, _gu_off_s, _gu_vec_s, _gu_store_dur = gu_timeline(vec_s0, cube_s1, mode, i == n_tiles - 1, datatype)
                tile["gu_start"], mte2_available_at = reserve_mte2_stage_start(tile["gu_start"], _gu_mte2_s, mte2_available_at)
                gu_compute_start = tile["gu_start"] + _gu_off_s
                tile["gu_vec_end"] = gu_compute_start + _gu_vec_s
                gu_store_start = max(tile["gu_vec_end"], mte3_available_at)
                tile["gu_end"] = gu_store_start + _gu_store_dur
                mte3_available_at = tile["gu_end"]
                gu_store_intervals.append((gu_store_start, _gu_store_dur))

            if i < n_tiles - 1:
                compute_qk_start, qk_fifo_used = schedule_next_qk(compute_qk_cube_end, compute_p_load_end, qk_fifo_used)
                compute_qk_start = max(compute_qk_start, max_pv_end)  # Prevent overlap with any PV
                _qk_mte2_next, _qk_pre_s, _qk_cube_dur_s, _qk_store_dur_next = qk_timeline(s0, h, cube_s1, False, mode, datatype)
                compute_qk_start, mte2_available_at = reserve_mte2_stage_start(compute_qk_start, _qk_mte2_next, mte2_available_at)
                next_qk_tot, next_qk_comp = compute_qk_theory_cycles(s0, h, cube_s1, datatype, False, mode)
                compute_qk_end = compute_qk_start + next_qk_tot
                compute_qk_cube_end = compute_qk_start + next_qk_comp
                tile_states[i + 1]["qk_start"] = compute_qk_start
                tile_states[i + 1]["qk_end"] = compute_qk_end
                tile_states[i + 1]["qk_cube_end"] = compute_qk_cube_end
                qk_intervals.append((compute_qk_start, compute_qk_end - compute_qk_start))
                qk_plot_mte2_intervals.append((compute_qk_start, _qk_mte2_next))
                qk_plot_compute_intervals.append((compute_qk_start + _qk_pre_s, _qk_cube_dur_s))
                qk_store_intervals.append((compute_qk_end - _qk_store_dur_next, _qk_store_dur_next))
                if p_fifo_used == 0 or (p_fifo_used > 0 and compute_p_load_end[0] < compute_qk_end):
                    qk_fifo_used = qk_fifo_used - 1 if qk_fifo_used - 1 >= 0 else 0

        for ti, tile in enumerate(tile_states):
            _pv_mte2_s, _pv_pre_s, _pv_cube_dur_s, _pv_store_dur_s = pv_timeline(s0, h, cube_s1, mode, datatype)
            pv_plot_mte2_intervals.append((tile["pv_start"], _pv_mte2_s))
            pv_plot_compute_intervals.append((tile["pv_start"] + _pv_pre_s, _pv_cube_dur_s))
            if tile["skip_rescale"]:
                gu_plot_compute_intervals.append((tile["gu_start"], 0.0))
                gu_plot_mte2_intervals.append((tile["gu_start"], 0.0))
            else:
                _gu_mte2_s, _gu_off_s, _gu_vec_s, _ = gu_timeline(vec_s0, cube_s1, mode, ti == n_tiles - 1, datatype)
                gu_plot_mte2_intervals.append((tile["gu_start"], _gu_mte2_s))
                gu_plot_compute_intervals.append((tile["gu_start"] + _gu_off_s, _gu_vec_s))
            pv_intervals.append((tile["pv_start"], tile["pv_end"] - tile["pv_start"]))
            gu_intervals.append((tile["gu_start"], tile["gu_end"] - tile["gu_start"]))

        total_cycles = tile_states[-1]["gu_end"] + kernel_tail_cycles
    else:
        if preload > n_tiles:
            raise AssertionError("preload times must be smaller than tiles!")
        
        for i in range(preload):
            tile = tile_states[i]
            print("preload tiles: ", i)
            print("qk_fifo_used: ", qk_fifo_used)
            print("p_fifo_used: ", p_fifo_used)

            p_cycles, p_load, p_compute = compute_p_theory_cycles(vec_s0, cube_s1, mode, i == 0, datatype)
            tile["p_start"] = compute_p_start_time(compute_qk_end, p_fifo_used, compute_pv_load_end, compute_p_vec_end)
            tile["p_start"] = align_start_to_avoid_overlaps(tile["p_start"], p_compute, gu_compute_intervals)
            _pmte2_pl, _, _, _p_store_dur_pl = p_timeline(p_load, p_compute, vec_s0, cube_s1, mode, datatype)
            tile["p_start"], mte2_available_at = reserve_mte2_stage_start(tile["p_start"], _pmte2_pl, mte2_available_at)
            print("compute_p_start: ", tile["p_start"])
            tile["p_end"] = tile["p_start"] + p_cycles + (skip_rescale_cycles(vec_s0, cube_s1) if tile["skip_rescale"] else 0)
            compute_p_vec_end = tile["p_start"] + p_compute
            compute_p_end = tile["p_end"]
            tile["p_load_end"] = tile["p_start"] + p_load
            print("compute_p_load_end: ", tile["p_load_end"])
            print("compute_p_vec_end: ", compute_p_vec_end)
            print("compute_p_end: ", tile["p_end"])

            for j in range(srcVecTNBuffers - 1):
                compute_p_load_end[j] = compute_p_load_end[j + 1]
            compute_p_load_end[srcVecTNBuffers - 1] = tile["p_load_end"]
            p_fifo_used = p_fifo_used + 1 if p_fifo_used + 1 <= srcVecTNBuffers else srcVecTNBuffers
            p_intervals.append((tile["p_start"], tile["p_end"] - tile["p_start"]))
            p_compute_intervals.append((tile["p_start"], compute_p_vec_end - tile["p_start"]))
            _pmte2_p, _p_off_p, _p_vec_p, _p_store_dur_pl = p_timeline(p_load, p_compute, vec_s0, cube_s1, mode, datatype)
            p_plot_mte2_intervals.append((tile["p_start"], _pmte2_p))
            p_plot_compute_intervals.append((tile["p_start"] + _p_off_p, _p_vec_p))
            p_store_intervals.append((tile["p_start"] + p_cycles - _p_store_dur_pl, _p_store_dur_pl))

            if i < preload - 1:
                compute_qk_start, qk_fifo_used = schedule_next_qk(compute_qk_cube_end, compute_p_load_end, qk_fifo_used)
                _qk_mte2_pl, _qk_pre_pl, _qk_cube_dur_pl, _qk_store_dur_pl = qk_timeline(s0, h, cube_s1, False, mode, datatype)
                compute_qk_start, mte2_available_at = reserve_mte2_stage_start(compute_qk_start, _qk_mte2_pl, mte2_available_at)
                pl_tot, pl_comp = compute_qk_theory_cycles(s0, h, cube_s1, datatype, False, mode)
                compute_qk_end = compute_qk_start + pl_tot
                compute_qk_cube_end = compute_qk_start + pl_comp
                tile_states[i + 1]["qk_start"] = compute_qk_start
                tile_states[i + 1]["qk_end"] = compute_qk_end
                tile_states[i + 1]["qk_cube_end"] = compute_qk_cube_end
                print("compute_qk_start: ", tile_states[i + 1]["qk_start"])
                print("compute_qk_end: ", tile_states[i + 1]["qk_end"])
                print("------------------------------------------------")
                qk_intervals.append((compute_qk_start, compute_qk_end - compute_qk_start))
                qk_compute_intervals.append((compute_qk_start, compute_qk_cube_end - compute_qk_start))
                qk_plot_mte2_intervals.append((compute_qk_start, _qk_mte2_pl))
                qk_plot_compute_intervals.append((compute_qk_start + _qk_pre_pl, _qk_cube_dur_pl))
                qk_store_intervals.append((compute_qk_end - _qk_store_dur_pl, _qk_store_dur_pl))
                if p_fifo_used == 0 or (p_fifo_used > 0 and compute_p_load_end[0] < compute_qk_end):
                    qk_fifo_used = qk_fifo_used - 1 if qk_fifo_used - 1 >= 0 else 0

        for i in range(n_tiles):
            tile = tile_states[i]
            print("tiles: ", i)
            print("qk_fifo_used: ", qk_fifo_used)
            print("p_fifo_used: ", p_fifo_used)

            if i + preload < n_tiles:
                compute_qk_start, qk_fifo_used = schedule_next_qk(tile_states[i + preload - 1]["qk_cube_end"], compute_p_load_end, qk_fifo_used)
                for pv_start, pv_time in pv_intervals:
                    if compute_qk_start >= pv_start and compute_qk_start <= pv_start + pv_time:
                        compute_qk_start = pv_start + pv_time
                _qk_mte2_ml, _qk_pre_ml, _qk_cube_dur_ml, _qk_store_dur_ml = qk_timeline(s0, h, cube_s1, False, mode, datatype)
                compute_qk_start, mte2_available_at = reserve_mte2_stage_start(compute_qk_start, _qk_mte2_ml, mte2_available_at)
                ml_tot, ml_comp = compute_qk_theory_cycles(s0, h, cube_s1, datatype, False, mode)
                compute_qk_end = compute_qk_start + ml_tot
                compute_qk_cube_end = compute_qk_start + ml_comp
                tile_states[i + preload]["qk_start"] = compute_qk_start
                tile_states[i + preload]["qk_end"] = compute_qk_end
                tile_states[i + preload]["qk_cube_end"] = compute_qk_cube_end
                print("compute_qk_start: ", tile_states[i + preload]["qk_start"])
                print("compute_qk_end: ", tile_states[i + preload]["qk_end"])
                qk_intervals.append((compute_qk_start, compute_qk_end - compute_qk_start))
                qk_compute_intervals.append((compute_qk_start, compute_qk_cube_end - compute_qk_start))
                qk_plot_mte2_intervals.append((compute_qk_start, _qk_mte2_ml))
                qk_plot_compute_intervals.append((compute_qk_start + _qk_pre_ml, _qk_cube_dur_ml))
                qk_store_intervals.append((compute_qk_end - _qk_store_dur_ml, _qk_store_dur_ml))
                if p_fifo_used == 0 or (p_fifo_used > 0 and compute_p_load_end[0] < compute_qk_end):
                    qk_fifo_used = qk_fifo_used - 1 if qk_fifo_used - 1 >= 0 else 0

            compute_pv_start = tile["p_end"]
            for qk_start, qk_time in qk_compute_intervals:
                if compute_pv_start >= qk_start and compute_pv_start <= qk_start + qk_time:
                    compute_pv_start = qk_start + qk_time
            if i > 0:
                compute_pv_start = max(compute_pv_start, tile_states[i - 1]["pv_end"])
            tile["pv_start"] = compute_pv_start
            _pv_mte2_ml2, _pv_pre_ml2, _pv_cube_dur_ml2, _pv_store_dur_ml2 = pv_timeline(s0, h, cube_s1, mode, datatype)
            tile["pv_start"], mte2_available_at = reserve_mte2_stage_start(tile["pv_start"], _pv_mte2_ml2, mte2_available_at)
            compute_pv_start = tile["pv_start"]
            print("compute_pv_start: ", tile["pv_start"])

            pv_cycles, pv_load, pv_compute = compute_pv_theory_cycles(s0, h, cube_s1, datatype, False, mode)
            tile["pv_end"] = compute_pv_start + pv_cycles
            tile["pv_load_end"] = compute_pv_start + pv_load
            tile["pv_cube_end"] = compute_pv_start + pv_compute
            print("compute_pv_load_end: ", tile["pv_load_end"])
            print("compute_pv_end: ", tile["pv_end"])
            pv_intervals.append((tile["pv_start"], tile["pv_end"] - tile["pv_start"]))
            pv_compute_intervals.append((tile["pv_start"], tile["pv_cube_end"] - tile["pv_start"]))
            pv_plot_mte2_intervals.append((tile["pv_start"], _pv_mte2_ml2))
            pv_plot_compute_intervals.append((tile["pv_start"] + _pv_pre_ml2, _pv_cube_dur_ml2))
            pv_store_intervals.append((tile["pv_end"] - _pv_store_dur_ml2, _pv_store_dur_ml2))

            for j in range(srcVecTNBuffers - 1):
                compute_pv_load_end[j] = compute_pv_load_end[j + 1]
            compute_pv_load_end[srcVecTNBuffers - 1] = tile["pv_load_end"]
            compute_pv_end_per_tile[i] = tile["pv_end"]

            if i + preload < n_tiles:
                p_cycles, p_load, p_compute = compute_p_theory_cycles(vec_s0, cube_s1, mode, i == 0, datatype)
                tile_states[i + preload]["p_start"] = compute_p_start_time(compute_qk_end, p_fifo_used, compute_pv_load_end, compute_p_end)
                tile_states[i + preload]["p_start"] = align_start_to_avoid_overlaps(
                    tile_states[i + preload]["p_start"], p_compute, gu_compute_intervals
                )
                _pmte2_pr, _, _, _p_store_dur_x = p_timeline(p_load, p_compute, vec_s0, cube_s1, mode, datatype)
                tile_states[i + preload]["p_start"], mte2_available_at = reserve_mte2_stage_start(
                    tile_states[i + preload]["p_start"], _pmte2_pr, mte2_available_at
                )
                print("compute_p_start: ", tile_states[i + preload]["p_start"])
                tile_states[i + preload]["p_end"] = tile_states[i + preload]["p_start"] + p_cycles + (skip_rescale_cycles(vec_s0, cube_s1) if tile["skip_rescale"] else 0)
                compute_p_vec_end = tile_states[i + preload]["p_start"] + p_compute
                compute_p_end = tile_states[i + preload]["p_end"]
                
                tile_states[i + preload]["p_load_end"] = tile_states[i + preload]["p_start"] + p_load
                print("compute_p_load_end: ", tile_states[i + preload]["p_load_end"])
                print("compute_p_vec_end: ", compute_p_vec_end)
                print("compute_p_end: ", tile_states[i + preload]["p_end"])

                for j in range(srcVecTNBuffers - 1):
                    compute_p_load_end[j] = compute_p_load_end[j + 1]
                # compute_p_load_end[srcVecTNBuffers - 1] = tile["p_load_end"]
                compute_p_load_end[srcVecTNBuffers - 1] = tile_states[i + preload]["p_load_end"]
                p_fifo_used = p_fifo_used + 1 if p_fifo_used + 1 <= srcVecTNBuffers else srcVecTNBuffers
                p_intervals.append((tile_states[i + preload]["p_start"], tile_states[i + preload]["p_end"] - tile_states[i + preload]["p_start"]))
                p_compute_intervals.append((tile_states[i + preload]["p_start"], compute_p_vec_end - tile_states[i + preload]["p_start"]))
                _pmte2_x, _p_off_x, _p_vec_x, _p_store_dur_x = p_timeline(p_load, p_compute, vec_s0, cube_s1, mode, datatype)
                p_plot_mte2_intervals.append((tile_states[i + preload]["p_start"], _pmte2_x))
                p_plot_compute_intervals.append((tile_states[i + preload]["p_start"] + _p_off_x, _p_vec_x))
                p_store_intervals.append(
                    (tile_states[i + preload]["p_start"] + p_cycles - _p_store_dur_x, _p_store_dur_x)
                )

            for k in range(sm2pv_consume_idx, i + 1):
                if compute_pv_end_per_tile[k] < tile["p_end"]:
                    sm2pv_consume_idx = k + 1
                    p_fifo_used = p_fifo_used - 1 if p_fifo_used - 1 >= 0 else 0
                    break

            #TODO: pipeline optimization, vec can do Softmax or GU
            tile["gu_start"] = tile["pv_end"]    # GU not time-consuming and kFaCvFifoSize=8
            _gu_mte2_ml, _gu_off_ml, _gu_vec_ml, _gu_store_dur = gu_timeline(vec_s0, cube_s1, mode, i == n_tiles - 1, datatype)
            if tile["gu_start"] + _gu_off_ml < compute_gu_vec_end:
                tile["gu_start"] = compute_gu_vec_end - _gu_off_ml
            tile["gu_start"] = align_start_to_avoid_overlaps_with_offset(tile["gu_start"], _gu_off_ml, _gu_vec_ml, p_compute_intervals)
            gu_compute_start = tile["gu_start"] + _gu_off_ml
            if tile["skip_rescale"]:
                tile["gu_end"] = tile["gu_start"]
                tile["gu_vec_end"] = tile["gu_start"]
                gu_store_intervals.append((tile["gu_start"], 0.0))
                gu_plot_compute_intervals.append((gu_compute_start, 0.0))
                gu_plot_mte2_intervals.append((tile["gu_start"], 0.0))
                gu_compute_intervals.append((gu_compute_start, 0.0))
            else:
                tile["gu_start"], mte2_available_at = reserve_mte2_stage_start(
                    tile["gu_start"], _gu_mte2_ml, mte2_available_at
                )
                gu_compute_start = tile["gu_start"] + _gu_off_ml
                tile["gu_vec_end"] = gu_compute_start + _gu_vec_ml
                gu_store_start = max(tile["gu_vec_end"], mte3_available_at)
                tile["gu_end"] = gu_store_start + _gu_store_dur
                mte3_available_at = tile["gu_end"]
                gu_store_intervals.append((gu_store_start, _gu_store_dur))
                gu_plot_mte2_intervals.append((tile["gu_start"], _gu_mte2_ml))
                gu_plot_compute_intervals.append((gu_compute_start, _gu_vec_ml))
                gu_compute_intervals.append((gu_compute_start, _gu_vec_ml))
            print("compute_gu_start: ", tile["gu_start"])
            print("compute_gu_end: ", tile["gu_end"])
            gu_intervals.append((tile["gu_start"], tile["gu_end"] - tile["gu_start"]))

        total_cycles = tile_states[-1]["gu_end"] + kernel_tail_cycles

    # return total_cycles, qk_intervals, p_intervals, pv_intervals, gu_intervals, gu_store_intervals
    return (
        total_cycles,
        qk_compute_intervals,
        p_compute_intervals,
        pv_compute_intervals,
        gu_compute_intervals,
        qk_store_intervals,
        p_store_intervals,
        pv_store_intervals,
        gu_store_intervals,
        qk_plot_compute_intervals,
        p_plot_compute_intervals,
        pv_plot_compute_intervals,
        gu_plot_compute_intervals,
        qk_plot_mte2_intervals,
        p_plot_mte2_intervals,
        pv_plot_mte2_intervals,
        gu_plot_mte2_intervals,
    )

def compare_modes_cycles(h=128, s0=128, cube_s1=128, preload=2, serialized=False, datatype: str = "mxfp8"):
    """
    Compare total cycles for different modes (0,1,2) across S1 values from 128 to 16384, step 128.
    S0 is fixed at 128.
    """
    s1_values = [512, 1024, 2048, 4096, 8192, 16384, 32768, 65536]
    modes = [0, 1, 2]
    colors = ['b', 'r', 'g']
    markers = ['o', 's', '*']
    results = {mode: [] for mode in modes}
    
    vec_s0 = s0 / vec_cores
    
    for s1 in s1_values:
        n_s1 = math.ceil(s1 / cube_s1)
        skip_rescale_arr = np.zeros(n_s1)  # No skip rescale for comparison
        
        for mode in modes:
            total_cycles, *_ = calculate_total_cycles(
                s0, h, s1, vec_s0, cube_s1, skip_rescale_arr, preload, mode, serialized, datatype
            )
            results[mode].append(total_cycles)
    
    # Plot the results for all modes
    plt.figure(figsize=(12, 8))
    for i, mode in enumerate(modes):
        plt.plot(s1_values, results[mode], label=f'Mode {mode} ({MODES[mode]["name"]})', marker=markers[i], color=colors[i], markersize=6)

    plt.xlabel('S1 (Sequence Length)')
    plt.ylabel('Total Cycles')
    plt.title('Comparison of Total Cycles for Different Modes (S0=128)')
    plt.legend()
    plt.grid(True)
    plt.tight_layout()
    plt.savefig('mode_comparison.png', dpi=300)
    print("Mode comparison plot saved to mode_comparison.png")

    return s1_values, results


def compare_modes_utilization(
    h: int = 128,
    s0: int = 128,
    cube_s1: int = 128,
    preload: int = 2,
    serialized: bool = False,
    ghz: float = 1.65,
    cores: int = 1,
    s1_values: tuple[int, ...] = (512, 1024, 2048, 4096, 8192, 16384, 32768, 65536),
    output_path: str = "utilization_comparison.png",
    datatype: str = "mxfp8",
) -> tuple[list[int], dict[int, list[float]]]:
    """
    Compare ideal utilization (%) across modes 0/1/2 for fixed S1 grid (default 512, 1024, 2048).
    Uses the same utilization definition as main(): FLOPs / (task_duration * peak_tflops) * 100.
    """
    modes = [0, 1, 2]
    colors = ["#1f77b4", "#d62728", "#2ca02c"]
    markers = ["o", "s", "^"]
    mxfp8_compute_power = 16 * 32 * 16
    peak_tflops = cores * mxfp8_compute_power * ghz
    vec_s0 = s0 / vec_cores
    results: dict[int, list[float]] = {mode: [] for mode in modes}
    s1_list = list(s1_values)

    for s1 in s1_list:
        n_s1 = math.ceil(s1 / cube_s1)
        skip_rescale_arr = np.zeros(n_s1)
        flops = 4.0 * s0 * s1 * h
        for mode in modes:
            total_cycles, *_ = calculate_total_cycles(
                s0, h, s1, vec_s0, cube_s1, skip_rescale_arr, preload, mode, serialized, datatype
            )
            task_duration = total_cycles / ghz
            util = flops / task_duration / peak_tflops * 100 if task_duration > 0 else 0.0
            results[mode].append(util)

    plt.figure(figsize=(10, 6))
    for i, mode in enumerate(modes):
        plt.plot(
            s1_list,
            results[mode],
            label=f"Mode {mode} ({MODES[mode]['name']})",
            marker=markers[i],
            color=colors[i],
            markersize=8,
            linewidth=2,
        )
    plt.xlabel("S1 (sequence length)")
    plt.ylabel("Utilization (%)")
    plt.title(
        f"Mode utilization vs S1 (S0={s0}, H={h}, CUBE_S1={cube_s1}, "
        f"{ghz} GHz, {cores} core(s))"
    )
    plt.legend()
    plt.grid(True, alpha=0.3)
    plt.xticks(s1_list)
    plt.tight_layout()
    plt.savefig(output_path, dpi=300)
    print(f"Mode utilization comparison saved to {output_path}")
    return s1_list, results


def compare_skip_rescale_cycles(h=128, s0=128, cube_s1=128, preload=2, serialized=False, datatype: str = "mxfp8"):
    """
    Compare total cycles for skip_rescale enabled/disabled across different modes and S1 values.
    S0 is fixed at 128.
    """
    s1_values = [512, 1024, 2048, 4096, 8192, 16384, 32768, 65536]
    modes = [0, 1, 2]
    colors = ['b', 'r', 'g']
    markers_no_rescale = ['o', 's', '*']
    markers_with_rescale = ['^', 'D', 'v']
    
    results_no_rescale = {mode: [] for mode in modes}
    results_with_rescale = {mode: [] for mode in modes}
    skip_rescale_counts = []  # Track number of tiles with skip_rescale enabled
    
    vec_s0 = s0 / vec_cores
    
    for s1 in s1_values:
        n_s1 = math.ceil(s1 / cube_s1)
        
        # Test with skip_rescale disabled (all zeros)
        skip_rescale_arr_no_rescale = np.zeros(n_s1)
        
        # Test with skip_rescale enabled (random, but first and last tiles can't be skipped)
        skip_rescale_arr_with_rescale = np.random.randint(0, high=2, size=n_s1, dtype=int)
        skip_rescale_arr_with_rescale[0] = 0
        skip_rescale_arr_with_rescale[n_s1-1] = 0
        
        # Count how many tiles have skip_rescale enabled
        skip_rescale_count = int(np.sum(skip_rescale_arr_with_rescale))
        skip_rescale_counts.append(skip_rescale_count)
        
        for mode in modes:
            # Calculate without skip_rescale
            total_cycles_no_rescale, *_ = calculate_total_cycles(
                s0, h, s1, vec_s0, cube_s1, skip_rescale_arr_no_rescale, preload, mode, serialized, datatype
            )
            results_no_rescale[mode].append(total_cycles_no_rescale)
            
            # Calculate with skip_rescale
            total_cycles_with_rescale, *_ = calculate_total_cycles(
                s0, h, s1, vec_s0, cube_s1, skip_rescale_arr_with_rescale, preload, mode, serialized, datatype
            )
            results_with_rescale[mode].append(total_cycles_with_rescale)
    
    # Plot the results - subplots for each mode
    fig, axes = plt.subplots(1, 3, figsize=(18, 6))
    
    for idx, mode in enumerate(modes):
        ax = axes[idx]
        ax.plot(s1_values, results_no_rescale[mode], label='No skip_rescale', 
                marker=markers_no_rescale[idx], color=colors[idx], markersize=8, linewidth=2)
        ax.plot(s1_values, results_with_rescale[mode], label='With skip_rescale', 
                marker=markers_with_rescale[idx], color=colors[idx], linestyle='--', markersize=8, linewidth=2)
        
        # Add text annotations showing skip_rescale count for each data point
        for i, (s1, skip_count) in enumerate(zip(s1_values, skip_rescale_counts)):
            y_pos = results_with_rescale[mode][i]
            n_s1 = math.ceil(s1 / cube_s1)
            ax.text(s1, y_pos, f'  {skip_count}/{n_s1}', fontsize=8, va='center', color=colors[idx], fontweight='bold')
        
        ax.set_xlabel('S1 (Sequence Length)', fontsize=11)
        ax.set_ylabel('Total Cycles', fontsize=11)
        ax.set_title(f'Mode {mode}: {MODES[mode]["name"]}', fontsize=12, fontweight='bold')
        ax.legend(fontsize=10)
        ax.grid(True, alpha=0.3)
        # ax.set_xscale('log', base=2)
    
    plt.tight_layout()
    plt.savefig('skip_rescale_comparison.png', dpi=300)
    print("Skip rescale comparison plot saved to skip_rescale_comparison.png")
    
    # Print cycle differences
    print("\n=== Skip Rescale Performance Impact ===")
    for mode in modes:
        print(f"\nMode {mode} ({MODES[mode]['name']}):")
        for i, s1 in enumerate(s1_values):
            cycles_no_rescale = results_no_rescale[mode][i]
            cycles_with_rescale = results_with_rescale[mode][i]
            diff = cycles_no_rescale - cycles_with_rescale
            pct_diff = (diff / cycles_no_rescale * 100) if cycles_no_rescale > 0 else 0
            print(f"  S1={s1:6d}: No rescale={cycles_no_rescale:10.0f}, With rescale={cycles_with_rescale:10.0f}, "
                  f"Diff={diff:10.0f} ({pct_diff:+.2f}%)")
    
    return s1_values, results_no_rescale, results_with_rescale

def analyze_critical_path(qk_intervals, p_intervals, pv_intervals, gu_intervals, total_cycles, mode):
    """
    Analyze which stage is the critical path bottleneck and identify stall chain.
    
    Args:
        qk_intervals: List of (start, duration) for compute_qk stages
        p_intervals: List of (start, duration) for compute_p stages  
        pv_intervals: List of (start, duration) for compute_pv stages
        gu_intervals: List of (start, duration) for compute_gu stages
        total_cycles: Total kernel cycles
        mode: Current execution mode (0, 1, or 2)
    """
    stages = {
        'compute_qk': qk_intervals,
        'compute_p': p_intervals,
        'compute_pv': pv_intervals,
        'compute_gu': gu_intervals,
    }
    
    # Calculate total time spent in each stage
    stage_totals = {}
    stage_spans = {}
    
    for stage_name, intervals in stages.items():
        if not intervals:
            stage_totals[stage_name] = 0
            stage_spans[stage_name] = (0, 0)
        else:
            total_time = sum(duration for _, duration in intervals)
            start_times = [start for start, _ in intervals]
            end_times = [start + duration for start, duration in intervals]
            span = (min(start_times), max(end_times))
            stage_totals[stage_name] = total_time
            stage_spans[stage_name] = span
    
    # Print stage analysis
    print("\n" + "="*80)
    print("CRITICAL PATH ANALYSIS - Which Stage is the Bottleneck?")
    print("="*80)
    
    print(f"\nMode {mode}: {MODES[mode]['name']}")
    print(f"Total kernel cycles: {total_cycles:.0f}")
    print(f"\nStage-by-Stage Breakdown:")
    print("-"*80)
    print(f"{'Stage':<20} | {'Total Time (cyc)':<18} | {'Span (start-end)':<25} | {'% of kernel':<12}")
    print("-"*80)
    
    for stage_name in ['compute_qk', 'compute_p', 'compute_pv', 'compute_gu']:
        if stage_totals[stage_name] > 0 or len(stages[stage_name]) > 0:
            total_time = stage_totals[stage_name]
            span_start, span_end = stage_spans[stage_name]
            span_duration = span_end - span_start
            pct = (total_time / total_cycles * 100) if total_cycles > 0 else 0
            print(f"{stage_name:<20} | {total_time:>16.0f} | {span_start:>8.0f}-{span_end:>8.0f} ({span_duration:>6.0f}) | {pct:>10.1f}%")
    
    # Identify bottleneck: stage with longest span duration
    print("\n" + "="*80)
    print("BOTTLENECK IDENTIFICATION")
    print("="*80)
    
    max_span_stage = None
    max_span_duration = 0
    for stage_name, (span_start, span_end) in stage_spans.items():
        span_duration = span_end - span_start
        if span_duration > max_span_duration:
            max_span_duration = span_duration
            max_span_stage = stage_name
    
    if max_span_stage:
        span_start, span_end = stage_spans[max_span_stage]
        pct = (max_span_duration / total_cycles * 100) if total_cycles > 0 else 0
        print(f"\nCRITICAL PATH BOTTLENECK: {max_span_stage}")
        print(f"   - Occupies {pct:.1f}% of total kernel time ({max_span_duration:.0f} / {total_cycles:.0f} cycles)")
        print(f"   - Timeline: cycles {span_start:.0f} → {span_end:.0f}")
        print(f"   - Impact: ALL downstream stages must wait for this to complete")
    
    # Analyze dependency chain
    print(f"\n" + "="*80)
    print("DEPENDENCY & STALL CHAIN")
    print("="*80)
    print(f"\nPipeline dependency order:")
    print(f"  1. compute_qk (loads Q, K) → produces QK scores in L0C")
    print(f"  2. compute_pv (MMAD on P matrix) → FIXP converts output L0C→UB")
    print(f"  3. compute_p (Vec softmax+quant on P) → depends on compute_qk output")
    print(f"  4. compute_gu (Vec gradient update) → depends on compute_p output")
    
    print(f"\nStall chain (which stage stalls the later stages):")
    
    # QK to P dependency
    if qk_intervals and p_intervals:
        qk_end = max(end for end, _ in [(start + dur, start) for start, dur in qk_intervals])
        p_start = min(start for start, _ in p_intervals)
        qk_stall = max(0, p_start - qk_end)
        print(f"  • compute_qk → compute_p: qk ends at {qk_end:.0f}, p starts at {p_start:.0f}")
        if qk_stall > 0:
            print(f"compute_p stalled for {qk_stall:.0f} cycles waiting for QK output in L1")
    
    # PV to P dependency (output readiness)
    if pv_intervals and p_intervals:
        pv_end = max(end for end, _ in [(start + dur, start) for start, dur in pv_intervals])
        p_end = max(end for end, _ in [(start + dur, start) for start, dur in p_intervals])
        print(f"  • compute_pv → compute_p: pv ends at {pv_end:.0f}, p ends at {p_end:.0f}")
        if pv_end < p_end:
            print(f"PV completes before P ends (good overlap)")
        else:
            overlap_delay = pv_end - p_end
            print(f"PV output blocks P by {overlap_delay:.0f} cycles (output serialization bottleneck)")
    
    # P to GU dependency
    if p_intervals and gu_intervals:
        p_end = max(end for end, _ in [(start + dur, start) for start, dur in p_intervals])
        gu_start = min(start for start, _ in gu_intervals) if gu_intervals else 0
        p_to_gu_stall = max(0, gu_start - p_end)
        print(f"  • compute_p → compute_gu: p ends at {p_end:.0f}, gu starts at {gu_start:.0f}")
        if p_to_gu_stall > 0:
            print(f"compute_gu stalled for {p_to_gu_stall:.0f} cycles waiting for P output")
    
    print("\n" + "="*80)


def store_phase_row_labels(mode: int) -> tuple[str, str, str, str]:
    """Y-axis labels for store rows (GU, PV, P, QK blocks top→bottom), aligned with *_store_segments."""
    gu_l = "store_gu (MTE3 UB→GM)"
    pv_l = "store_pv (FIXP→GM)" if mode == 0 else "store_pv (TMOV→UB)"
    p_l = "store_p (MTE3 UB→GM)" if mode in (0, 2) else "store_p (UB→L1)"
    qk_l = "store_qk (FIXP→GM)" if mode == 0 else "store_qk (TMOV→UB)"
    return gu_l, pv_l, p_l, qk_l


def plot_timeline(
    gu_plot_compute_intervals,
    gu_plot_mte2_intervals,
    pv_plot_compute_intervals,
    pv_plot_mte2_intervals,
    p_plot_compute_intervals,
    p_plot_mte2_intervals,
    qk_plot_compute_intervals,
    qk_plot_mte2_intervals,
    mode: int,
    qk_store_intervals: list[tuple[float, float]],
    p_store_intervals: list[tuple[float, float]],
    pv_store_intervals: list[tuple[float, float]],
    gu_store_intervals: list[tuple[float, float]],
    output_path: str = "timeline.png",
    *,
    enable_store_gu: bool = True,
    enable_store_pv: bool = True,
    enable_store_p: bool = True,
    enable_store_qk: bool = True,
) -> None:
    """
    Per stage (GU → PV → P → QK, top to bottom): store / FIXP / MTE3 tail, cube or vec compute, MTE2 load.
    Store overlap summary is printed first (single-engine proxy vs overlapping bars).
    Keyword-only enable_store_* flags omit that stage's store row from the figure (compute + MTE2 rows remain).
    """
    # report_store_overlap(
    #     qk_store_intervals,
    #     p_store_intervals,
    #     pv_store_intervals,
    #     gu_store_intervals,
    #     mode,
    # )

    gu_sl, pv_sl, p_sl, qk_sl = store_phase_row_labels(mode)
    base_colors = ["#1f77b4", "#2ca02c", "#d62728", "#ff7f0e"]
    blocks = [
        (
            enable_store_gu,
            gu_sl,
            "compute_gu",
            "mte2_gu",
            gu_store_intervals,
            gu_plot_compute_intervals,
            gu_plot_mte2_intervals,
        ),
        (
            enable_store_pv,
            pv_sl,
            "compute_pv",
            "mte2_pv",
            pv_store_intervals,
            pv_plot_compute_intervals,
            pv_plot_mte2_intervals,
        ),
        (
            enable_store_p,
            p_sl,
            "compute_p",
            "mte2_p",
            p_store_intervals,
            p_plot_compute_intervals,
            p_plot_mte2_intervals,
        ),
        (
            enable_store_qk,
            qk_sl,
            "compute_qk",
            "mte2_qk",
            qk_store_intervals,
            qk_plot_compute_intervals,
            qk_plot_mte2_intervals,
        ),
    ]

    row_labels: list[str] = []
    intervals_per_row: list[list[tuple[float, float]]] = []
    row_kind: list[str] = []
    row_block: list[int] = []
    for block_idx, (
        store_on,
        store_lab,
        comp_lab,
        mte2_lab,
        store_i,
        comp_i,
        mte2_i,
    ) in enumerate(blocks):
        if store_on:
            row_labels.append(store_lab)
            intervals_per_row.append(store_i)
            row_kind.append("store")
            row_block.append(block_idx)
        row_labels.extend([comp_lab, mte2_lab])
        intervals_per_row.extend([comp_i, mte2_i])
        row_kind.extend(["compute", "mte2"])
        row_block.extend([block_idx, block_idx])

    fig, ax = plt.subplots(figsize=(14, 14))
    for i, (label, ints, kind) in enumerate(zip(row_labels, intervals_per_row, row_kind)):
        rgba = list(mcolors.to_rgba(base_colors[row_block[i]]))
        if kind == "mte2":
            rgba[3] = 0.5
        elif kind == "store":
            rgba[3] = 0.55
        fc = tuple(rgba)
        txt_color = "black" if kind in ("mte2", "store") else "white"
        for tile_id, (start, dur) in enumerate(ints):
            if dur <= 0:
                continue
            ax.broken_barh([(start, dur)], (i, 1), facecolors=fc)
            if kind == "store":
                bar_txt = f"store\ntile{tile_id}"
            elif kind == "mte2":
                bar_txt = f"mte2\ntile{tile_id}"
            else:
                bar_txt = f"{label}\ntile{tile_id}"
            ax.text(
                start + dur / 2,
                i + 0.5,
                bar_txt,
                ha="center",
                va="center",
                fontsize=6 if kind == "store" else 7,
                color=txt_color,
                weight="bold",
            )
    ax.set_yticks([i + 0.5 for i in range(len(row_labels))])
    ax.set_yticklabels(row_labels, fontsize=8)
    ax.set_xlabel("Cycles")
    ax.set_title("MODE %d — %s (store / compute / MTE2 per stage)" % (mode, MODES[mode]["name"]))
    plt.tight_layout()
    plt.savefig(output_path)
    print(f"Timeline saved to {output_path}")


def report_store_overlap(
    qk_store_intervals: list[tuple[float, float]],
    p_store_intervals: list[tuple[float, float]],
    pv_store_intervals: list[tuple[float, float]],
    gu_store_intervals: list[tuple[float, float]],
    mode: int,
) -> tuple[int, list[tuple[float, float, float]]]:
    """
    Sweep-line estimate of max concurrent store phases (FIXP / MTE3 / P UB→L1).
    Returns (max_concurrent_depth, list of (t_start, t_end, duration) overlaps where depth>=2).
    """
    rows = (
        ("qk_store", qk_store_intervals),
        ("p_store", p_store_intervals),
        ("pv_store", pv_store_intervals),
        ("gu_store", gu_store_intervals),
    )
    events: list[tuple[float, int]] = []
    for _name, ints in rows:
        for start, dur in ints:
            if dur <= 0:
                continue
            events.append((start, 1))
            events.append((start + dur, -1))
    events.sort(key=lambda x: (x[0], x[1]))
    depth = 0
    max_depth = 0
    for _, delta in events:
        depth += delta
        max_depth = max(max_depth, depth)

    # Pairwise overlaps across stages (half-open intervals)
    overlaps: list[tuple[float, float, float]] = []
    flat: list[tuple[float, float, str]] = []
    for name, ints in rows:
        for start, dur in ints:
            if dur <= 0:
                continue
            flat.append((start, start + dur, name))
    flat.sort(key=lambda x: x[0])
    for i, (a0, a1, na) in enumerate(flat):
        for j in range(i + 1, len(flat)):
            b0, b1, nb = flat[j]
            if b0 >= a1:
                break
            lo = max(a0, b0)
            hi = min(a1, b1)
            if hi > lo:
                overlaps.append((lo, hi, hi - lo))

    print("\n--- Store overlap (FIXP / MTE3 / P-out), MODE %d (%s) ---" % (mode, MODES[mode]["name"]))
    print(
        "Max concurrent store phases (instantaneous count, single-engine proxy): %d"
        % max_depth
    )
    if max_depth > 1:
        print(
            "Warning: model assumes stores may overlap in time; if MTE3/FIXP share one engine, "
            "schedule may need serialization like MTE2."
        )
    else:
        print("No overlapping store intervals in this sweep (pairwise timeline check below).")
    if overlaps:
        print("Pairwise overlapping time ranges (cycle):")
        for lo, hi, du in overlaps[:50]:
            print("  [%.0f, %.0f)  duration=%.0f" % (lo, hi, du))
        if len(overlaps) > 50:
            print("  ... (%d more)" % (len(overlaps) - 50))
    return max_depth, overlaps


def main() -> None:
    p = argparse.ArgumentParser(description="FA4 theory performance helper")
    p.add_argument("--h", type=int, default=128, help="Head size H")
    p.add_argument("--s0", type=int, default=128, help="Query rows S0, default 128 to simulate just 1 core in theory")
    p.add_argument("--s1", type=int, default=512, help="KV sequence length S1")
    p.add_argument("--cube-s1", type=int, default=128, help="Cube tile size along S1 (CUBE_S1)")
    p.add_argument("--datatype", type=str, default="mxfp8", help="datatype: fp16, mxfp8")
    p.add_argument(
        "--mode",
        type=int,
        choices=(0, 1, 2),
        default=0,
        help="fa_performance_dn_kernel MODE: 0=ALL_GM, 1=ALL_UB, 2=QK_PV_UB_ONLY (default 0)",
    )
    p.add_argument(
        "--preload",
        type=int,
        default=2,
        help="fa_performance_dn_kernel preload times",
    )
    p.add_argument(
        "--skip_rescale",
        type=bool,
        default=False,
        help="fa_performance_dn_kernel skip-rescale flag, the first tile and last tile cannot be skipped",
    )
    
    p.add_argument("--ghz", type=float, default=1.65, help="Clock in GHz (ticks per second)")
    p.add_argument("--cores", type=int, default=1, help="AI cores for ideal throughput scale")
    p.add_argument("--serialized", action="store_true", help="no parallelism")
    p.add_argument("--arch", type=str, default='a5', help="chip architecture for reference; informational only (e.g. a3, a5)")
    
    # plot timeline parameter
    p.add_argument(
        "--plot_timeline",
        action="store_true",
        help="plot timeline.png (MTE2, compute, and store/FIXP/MTE3 per stage) plus overlap report",
    )
    p.add_argument(
        "--omit-store-gu",
        action="store_true",
        help="exclude store_gu row from the timeline figure",
    )
    p.add_argument(
        "--omit-store-pv",
        action="store_true",
        help="exclude store_pv row from the timeline figure",
    )
    p.add_argument(
        "--omit-store-p",
        action="store_true",
        help="exclude store_p row from the timeline figure",
    )
    p.add_argument(
        "--omit-store-qk",
        action="store_true",
        help="exclude store_qk row from the timeline figure",
    )

    # performance comparison
    p.add_argument("--compare_modes", action="store_true", help="compare cycles for different modes")
    p.add_argument(
        "--compare_modes_utilization",
        action="store_true",
        help="plot cube utilization vs S1 for modes 0/1/2",
    )
    p.add_argument("--compare_skip_rescale", action="store_true", help="compare cycles for skip_rescale enabled/disabled across modes")
    p.add_argument("--analyze_bottleneck", action="store_true", help="Analyze critical path bottleneck")
    args = p.parse_args()
    args.datatype = args.datatype.strip().lower()

    if args.s0 != 128 or args.cores != 1:
        raise AssertionError(
            "Theory test: use S0=128 and cores=1 only (multi-core / long-short core latency not modeled)."
        )


    h, s0, s1 = args.h, args.s0, args.s1
    #FA TFlops and utilization
    fp16_compute_power = 16*16*16
    mxfp8_compute_power = 16*32*16
    flops = 4.0 * s0 * s1 * h
    peak_tflops = args.cores * mxfp8_compute_power * args.ghz
    n_s1 = math.ceil(s1 / args.cube_s1)
    vec_s0 = s0 / vec_cores

    skip_rescale_arr = np.zeros(n_s1)
    if args.skip_rescale:
        print("enable rescale")
        skip_rescale_arr = np.random.randint(0, high=2, size=n_s1, dtype=int)
        skip_rescale_arr[0] = 0
        skip_rescale_arr[n_s1-1] = 0
        print(skip_rescale_arr)

    if args.preload == 0:
        args.serialized = True

    print("=== FA4 theory estimate ===")
    print(f"H={h}, S0={s0}, S1={s1}, CUBE_S1={args.cube_s1}")
    print(f"FA4 Forward FLOPs: {flops:.6g}")
    print(f"Peak TFLOPs: {peak_tflops}")
    print(f"S1 tiles ceil(S1/CUBE_S1): {n_s1}")
    print(f"datatype: {args.datatype}")

    # print("compute qk cycles: ", compute_qk_theory_cycles(s0, h, args.cube_s1, args.datatype, True, args.mode)[0])
    # print("compute p cycles: ", compute_p_theory_cycles(vec_s0, args.cube_s1, args.mode, True, args.datatype)[0])
    # print("compute pv cycles: ", compute_pv_theory_cycles(s0, h, args.cube_s1, args.datatype, True, args.mode)[0])
    # print("compute gu cycles: ", compute_gu_theory_cycles(vec_s0, args.cube_s1, args.mode, False, args.datatype)[0])
    (
        total_cycles,
        qk_intervals,
        p_intervals,
        pv_intervals,
        gu_intervals,
        qk_store_intervals,
        p_store_intervals,
        pv_store_intervals,
        gu_store_intervals,
        qk_plot_compute_intervals,
        p_plot_compute_intervals,
        pv_plot_compute_intervals,
        gu_plot_compute_intervals,
        qk_plot_mte2_intervals,
        p_plot_mte2_intervals,
        pv_plot_mte2_intervals,
        gu_plot_mte2_intervals,
    ) = calculate_total_cycles(
        s0,
        h,
        s1,
        vec_s0,
        args.cube_s1,
        skip_rescale_arr,
        args.preload,
        args.mode,
        args.serialized,
        args.datatype,
    )
    print("total cycles: ", total_cycles)

    if args.analyze_bottleneck:
        analyze_critical_path(qk_intervals, p_intervals, pv_intervals, gu_intervals, total_cycles, args.mode)

    task_duration = total_cycles / args.ghz
    print("task_duration(ns): ", task_duration)
    utilization = flops / task_duration / peak_tflops * 100
    print(f"utilization(%): {utilization:.6g}")

    if args.plot_timeline:
        plot_timeline(
            gu_plot_compute_intervals,
            gu_plot_mte2_intervals,
            pv_plot_compute_intervals,
            pv_plot_mte2_intervals,
            p_plot_compute_intervals,
            p_plot_mte2_intervals,
            qk_plot_compute_intervals,
            qk_plot_mte2_intervals,
            args.mode,
            qk_store_intervals,
            p_store_intervals,
            pv_store_intervals,
            gu_store_intervals,
            enable_store_gu=not args.omit_store_gu,
            enable_store_pv=not args.omit_store_pv,
            enable_store_p=not args.omit_store_p,
            enable_store_qk=not args.omit_store_qk,
        )
    
    if args.compare_modes:
        compare_modes_cycles(
            h=args.h,
            cube_s1=args.cube_s1,
            preload=args.preload,
            serialized=args.serialized,
            datatype=args.datatype,
        )

    if args.compare_modes_utilization:
        compare_modes_utilization(
            h=args.h,
            s0=args.s0,
            cube_s1=args.cube_s1,
            preload=args.preload,
            serialized=args.serialized,
            ghz=args.ghz,
            cores=args.cores,
            datatype=args.datatype,
        )

    if args.compare_skip_rescale:
        compare_skip_rescale_cycles(
            h=args.h,
            s0=args.s0,
            cube_s1=args.cube_s1,
            preload=args.preload,
            serialized=args.serialized,
            datatype=args.datatype,
        )


if __name__ == "__main__":
    main()
