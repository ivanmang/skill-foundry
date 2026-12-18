#!/usr/bin/env python3
"""
General-Purpose PTO Precision Checker for A3/A5 Simulator Dump Logs

Verifies data integrity at each stage of the hardware pipeline for any PTO-ISA
vector operation. Supports binary, unary, scalar, ternary, and composite ops,
plus CUBE-pipe TMATMUL paths.

Pipeline (VEC):  GM -> UB (TLOAD) -> VF compute -> UB -> GM (TSTORE)
Pipeline (CUBE): GM -> L1 (TLOAD) -> L0A/L0B (TEXTRACT) -> Acc (MMAD) -> GM (TSTORE)

Usage:
  python3 debug_precision.py --dump-dir <path> [options]

Examples:
  # Auto-detect op from dump logs
  python3 debug_precision.py --dump-dir build/TADDTest.case_float_64x64_64x64_64x64_64x64

  # Explicit op, float16, A5
  python3 debug_precision.py --dump-dir build/... --op tadd --dtype float16 --arch a5

  # Only check the VF compute stage, with custom tolerance
  python3 debug_precision.py --dump-dir build/... --check-stage vec_compute --atol 0.001

  # TMATMUL cube pipe check
  python3 debug_precision.py --dump-dir build/... --op tmatmul --pipe cube
"""

import argparse
import json
import os
import re
import struct
import sys
from collections import OrderedDict

import numpy as np

# ---------------------------------------------------------------------------
# Architecture config
# ---------------------------------------------------------------------------

ARCH_CONFIG = {
    'a5': {
        'vec_prefix': 'RV_',
        'dma_isa': 'MOV_SRC_TO_DST_ALIGNv2',
        'dma_l1_isa': 'MOV_OUT_TO_L1_MULTI_ND2NZ',
        'extract_isa': 'LOAD_2Dv2',
        'cube_isa': 'MMAD',
        'fixp_store_isa': 'FIX_L0C_TO_DST',
        'vec_instr_log': 'core0.veccore0.instr_log.dump',
        'cube_instr_log': 'core0.cubecore0.instr_log.dump',
        'biu_rd_log': 'core0.biu.brif.rd_log.dump',
        'biu_wr_log': 'core0.biu.bwif.wr_log.dump',
        'ub_wr_log': 'core0.veccore0.ub.wr_log.dump',
        'ub_rd_log': 'core0.veccore0.ub.rd_log.dump',
        'rvec_pv_log': 'core0.veccore0.rvec_pv.dump',
        'l1_rd_log': 'core0.cubecore0.l1.rd_log.dump',
        'l1_wr_log': 'core0.cubecore0.l1.wr_log.dump',
        'l0a_rd_log': 'core0.cubecore0.l0a.rd_log.dump',
        'l0b_rd_log': 'core0.cubecore0.l0b.rd_log.dump',
        'l0c_wr_log': 'core0.cubecore0.cube.l0c.wr_log.dump',
    },
    'a3': {
        'vec_prefix': '',
        'dma_isa': 'MOV_SRC_TO_DST_ALIGN',
        'dma_l1_isa': 'MOV_SRC_TO_DST_ALIGN',
        'extract_isa': 'LOAD_L1_TO_DST_3DV2',
        'cube_isa': 'MMAD',
        'fixp_store_isa': 'FIX_L0C_TO_DST',
        'vec_instr_log': 'core0.veccore0.instr_log.dump',
        'cube_instr_log': 'core0.cubecore0.instr_log.dump',
        'biu_rd_log': 'core0.biu.rd_log.dump',
        'biu_wr_log': 'core0.biu.wr_log.dump',
        'ub_wr_log': 'core0.veccore0.ub.wr_log.dump',
        'ub_rd_log': 'core0.veccore0.ub.rd_log.dump',
        'rvec_pv_log': None,
        'l1_rd_log': 'core0.cubecore0.l1.rd_log.dump',
        'l1_wr_log': 'core0.cubecore0.l1.wr_log.dump',
        'l0a_rd_log': 'core0.cubecore0.l0a.rd_log.dump',
        'l0b_rd_log': 'core0.cubecore0.l0b.rd_log.dump',
        'l0c_wr_log': 'core0.cubecore0.cube.l0c.wr_log.dump',
    },
}

# ---------------------------------------------------------------------------
# PTO-ISA -> hardware ISA mapping
# ---------------------------------------------------------------------------

PTO_TO_A5_ISA = {
    'tadd': 'RV_VADD', 'tsub': 'RV_VSUB', 'tmul': 'RV_VMUL',
    'tdiv': 'RV_VDIV', 'tmax': 'RV_VMAX', 'tmin': 'RV_VMIN',
    'tand': 'RV_VAND', 'tor': 'RV_VOR',
    'tabs': 'RV_VABS', 'trelu': 'RV_VRELU', 'texp': 'RV_VEXP',
    'tsqrt': 'RV_VSQRT', 'tlog': 'RV_VLN', 'tneg': 'RV_VMULS',
    'tnot': 'RV_VNOT',
    'tadds': 'RV_VADDS', 'tmuls': 'RV_VMULS', 'tmaxs': 'RV_VMAXS',
    'tmins': 'RV_VMINS',
    'taxpy': 'RV_VAXPY', 'tlrelu': 'RV_VLRELU',
    'tcvt': 'RV_VCVT', 'thistogram': 'RV_CHISTv2',
    'tmatmul': 'MMAD',
    'txor': ['RV_VOR', 'RV_VAND', 'RV_VNOT'],
}

PTO_TO_A3_ISA = {
    'tadd': 'VADD', 'tsub': 'VSUB', 'tmul': 'VMUL',
    'tdiv': 'VDIV', 'tmax': 'VMAX', 'tmin': 'VMIN',
    'tand': 'VAND', 'tor': 'VOR',
    'tabs': 'VABS', 'trelu': 'VRELU', 'texp': 'VEXP',
    'tsqrt': 'VSQRT', 'tlog': 'VLN', 'tneg': 'VMULS',
    'tnot': 'VNOT',
    'tadds': 'VADDS', 'tmuls': 'VMULS', 'tmaxs': 'VMAXS',
    'tmins': 'VMINS',
    'taxpy': 'VAXPY', 'tlrelu': 'VLRELU',
    'tcvt': 'VCONV', 'tmatmul': 'MMAD',
    'txor': ['VOR', 'VAND', 'VNOT'],
}

# Reverse map: A5 ISA name -> PTO op name
_A5_ISA_TO_PTO = {}
for pto, isa in PTO_TO_A5_ISA.items():
    if isinstance(isa, str):
        _A5_ISA_TO_PTO.setdefault(isa, pto)

_A3_ISA_TO_PTO = {}
for pto, isa in PTO_TO_A3_ISA.items():
    if isinstance(isa, str):
        _A3_ISA_TO_PTO.setdefault(isa, pto)

# ---------------------------------------------------------------------------
# Operation arity and verification functions
# ---------------------------------------------------------------------------

OP_ARITY = {
    'tadd': 'binary', 'tsub': 'binary', 'tmul': 'binary',
    'tdiv': 'binary', 'tmax': 'binary', 'tmin': 'binary',
    'tand': 'binary', 'tor': 'binary', 'txor': 'binary',
    'tabs': 'unary', 'trelu': 'unary', 'texp': 'unary',
    'tsqrt': 'unary', 'tlog': 'unary', 'tneg': 'unary', 'tnot': 'unary',
    'tadds': 'scalar', 'tmuls': 'scalar', 'tmaxs': 'scalar', 'tmins': 'scalar',
    'taxpy': 'ternary', 'tlrelu': 'ternary',
    'tmatmul': 'cube',
    'thistogram': 'composite', 'tcvt': 'composite',
}

OP_PIPE = {
    'tmatmul': 'cube',
}


def _safe_div(a, b):
    return np.where(b != 0, a / b, np.float64(0))


def _verify_tadd(vn, vm, **kw):    return vn + vm
def _verify_tsub(vn, vm, **kw):    return vn - vm
def _verify_tmul(vn, vm, **kw):    return vn * vm
def _verify_tdiv(vn, vm, **kw):    return _safe_div(vn, vm)
def _verify_tmax(vn, vm, **kw):    return np.maximum(vn, vm)
def _verify_tmin(vn, vm, **kw):    return np.minimum(vn, vm)
def _verify_tand(vn, vm, **kw):    return (vn.view(np.int32) & vm.view(np.int32)).view(vn.dtype)
def _verify_tor(vn, vm, **kw):     return (vn.view(np.int32) | vm.view(np.int32)).view(vn.dtype)
def _verify_txor(vn, vm, **kw):    return (vn.view(np.int32) ^ vm.view(np.int32)).view(vn.dtype)
def _verify_tabs(vn, **kw):        return np.abs(vn)
def _verify_trelu(vn, **kw):       return np.maximum(vn, 0)
def _verify_texp(vn, **kw):        return np.exp(vn.astype(np.float64)).astype(vn.dtype)
def _verify_tsqrt(vn, **kw):       return np.sqrt(np.abs(vn.astype(np.float64))).astype(vn.dtype)
def _verify_tlog(vn, **kw):        return np.log(np.maximum(vn.astype(np.float64), 1e-38)).astype(vn.dtype)
def _verify_tneg(vn, **kw):        return -vn
def _verify_tnot(vn, **kw):        return (~vn.view(np.int32)).view(vn.dtype)
def _verify_tadds(vn, scalar=0, **kw): return vn + scalar
def _verify_tmuls(vn, scalar=1, **kw): return vn * scalar
def _verify_tmaxs(vn, scalar=0, **kw): return np.maximum(vn, scalar)
def _verify_tmins(vn, scalar=0, **kw): return np.minimum(vn, scalar)
def _verify_taxpy(vn, vm, scalar=1, **kw): return vn * scalar + vm


VERIFY_FN = {
    'tadd': _verify_tadd, 'tsub': _verify_tsub, 'tmul': _verify_tmul,
    'tdiv': _verify_tdiv, 'tmax': _verify_tmax, 'tmin': _verify_tmin,
    'tand': _verify_tand, 'tor': _verify_tor, 'txor': _verify_txor,
    'tabs': _verify_tabs, 'trelu': _verify_trelu, 'texp': _verify_texp,
    'tsqrt': _verify_tsqrt, 'tlog': _verify_tlog, 'tneg': _verify_tneg,
    'tnot': _verify_tnot,
    'tadds': _verify_tadds, 'tmuls': _verify_tmuls,
    'tmaxs': _verify_tmaxs, 'tmins': _verify_tmins,
    'taxpy': _verify_taxpy,
}

# ---------------------------------------------------------------------------
# Per-operation and per-dtype tolerance
# ---------------------------------------------------------------------------

_BASE_TOL = {
    'tadd': 0, 'tsub': 0, 'tmul': 1e-6, 'tdiv': 1e-4,
    'tmax': 0, 'tmin': 0, 'tand': 0, 'tor': 0, 'txor': 0,
    'tabs': 0, 'trelu': 0, 'texp': 1e-3, 'tsqrt': 1e-5, 'tlog': 1e-3,
    'tneg': 0, 'tnot': 0,
    'tadds': 0, 'tmuls': 1e-6, 'tmaxs': 0, 'tmins': 0,
    'taxpy': 1e-5, 'tlrelu': 1e-5,
    'tmatmul': 1e-3, 'thistogram': 0, 'tcvt': 1e-3,
}


def get_tolerance(op_name, dtype, user_atol=None):
    if user_atol is not None and user_atol >= 0:
        return user_atol
    base = _BASE_TOL.get(op_name, 1e-5)
    if dtype in (np.float16,):
        base = max(base, 1e-2)
    if dtype in (np.int32, np.int16, np.int8):
        base = 0
    return base

# ---------------------------------------------------------------------------
# Compiled regexes
# ---------------------------------------------------------------------------

RE_HEX = re.compile(r'Address\s+[0-9a-fA-F]+\s*=\s*\[([0-9a-fA-F]{8})\]')
RE_CYCLE = re.compile(r'^\[info\]\s+\[\d+\]')
RE_ADDR_LINE = re.compile(r'^\s*(?:\[info\]\s+)?Address\s+')
RE_INSTR_ID = re.compile(r'\(ID:\s*(\d+)\)')
RE_VF = re.compile(r'PUSHQ\s+:.*VF\s+addr:\s*0x([0-9a-fA-F]+)')

# ---------------------------------------------------------------------------
# Low-level hex parsing
# ---------------------------------------------------------------------------


def parse_hex_lines(lines, start_idx):
    data = bytearray()
    idx = start_idx
    n = len(lines)
    while idx < n:
        line = lines[idx]
        if RE_CYCLE.match(line):
            break
        matches = RE_HEX.findall(line)
        if matches:
            for h in matches:
                data.extend(struct.pack('<I', int(h, 16)))
            idx += 1
        elif RE_ADDR_LINE.match(line):
            idx += 1
        else:
            break
    return bytes(data), idx


def parse_data_blocks_by_id(filepath, id_regex):
    if not os.path.exists(filepath):
        return {}
    with open(filepath, 'r') as f:
        lines = f.readlines()
    data_by_id = {}
    idx, n = 0, len(lines)
    while idx < n:
        m = id_regex.search(lines[idx])
        if m:
            isa_id = int(m.group(1))
            idx += 1
            while idx < n:
                if RE_ADDR_LINE.match(lines[idx]):
                    block, idx = parse_hex_lines(lines, idx)
                    if block:
                        if isa_id not in data_by_id:
                            data_by_id[isa_id] = bytearray()
                        data_by_id[isa_id].extend(block)
                elif RE_CYCLE.match(lines[idx]):
                    break
                else:
                    idx += 1
        else:
            idx += 1
    return {k: bytes(v) for k, v in data_by_id.items()}

# ---------------------------------------------------------------------------
# Instruction log parser (generalized for A3/A5, VEC/CUBE)
# ---------------------------------------------------------------------------


def parse_instr_log(dump_dir, arch_cfg, pipe):
    log_name = arch_cfg['vec_instr_log'] if pipe == 'vec' else arch_cfg['cube_instr_log']
    log_path = os.path.join(dump_dir, log_name)
    if not os.path.exists(log_path):
        alt = arch_cfg['cube_instr_log'] if pipe == 'vec' else arch_cfg['vec_instr_log']
        log_path = os.path.join(dump_dir, alt)
        if not os.path.exists(log_path):
            print(f"  [WARN] No instr_log found at {dump_dir}")
            return {}

    with open(log_path, 'r') as f:
        content = f.read()

    dma = arch_cfg['dma_isa']
    dma_l1 = arch_cfg['dma_l1_isa']
    fixp = arch_cfg['fixp_store_isa']
    prefix = arch_cfg['vec_prefix']

    re_mte2_ub = re.compile(
        rf'MTE2\s+:.*{re.escape(dma)}\s+Src:OUT,\s*Dst:UB,.*Id:(\d+)')
    re_mte3_ub = re.compile(
        rf'MTE3\s+:.*{re.escape(dma)}\s+Src:UB,\s*Dst:OUT,.*Id:(\d+)')
    re_mte2_l1 = re.compile(
        rf'MTE2\s+:.*{re.escape(dma_l1)}.*Id:(\d+)')
    re_fixp_store = re.compile(
        rf'FIXP\s+:.*{re.escape(fixp)}.*Id:(\d+)')

    result = {
        'tload_ub_ids': [], 'tstore_ub_ids': [],
        'tload_l1_ids': [], 'tstore_fixp_ids': [],
        'vec_ops': OrderedDict(), 'vf_id': None,
    }

    for line in content.splitlines():
        m = re_mte2_ub.search(line)
        if m:
            result['tload_ub_ids'].append(int(m.group(1)))
            continue
        m = re_mte3_ub.search(line)
        if m:
            result['tstore_ub_ids'].append(int(m.group(1)))
            continue
        m = re_mte2_l1.search(line)
        if m:
            result['tload_l1_ids'].append(int(m.group(1)))
            continue
        m = re_fixp_store.search(line)
        if m:
            result['tstore_fixp_ids'].append(int(m.group(1)))
            continue

        if 'RVECEX' in line or ('VEC' in line and 'Binary' in line):
            for isa_name in [
                'RV_VADD', 'RV_VSUB', 'RV_VMUL', 'RV_VDIV',
                'RV_VMAX', 'RV_VMIN', 'RV_VAND', 'RV_VOR', 'RV_VNOT',
                'RV_VABS', 'RV_VRELU', 'RV_VEXP', 'RV_VSQRT', 'RV_VLN',
                'RV_VMULS', 'RV_VADDS', 'RV_VMAXS', 'RV_VMINS',
                'RV_VAXPY', 'RV_VLRELU', 'RV_VCVT', 'RV_CHISTv2',
                'VADD', 'VSUB', 'VMUL', 'VDIV', 'VMAX', 'VMIN',
                'VAND', 'VOR', 'VNOT', 'VABS', 'VRELU', 'VEXP',
                'VSQRT', 'VLN', 'VMULS', 'VADDS', 'VMAXS', 'VMINS',
                'VAXPY', 'VLRELU', 'VCONV', 'MMAD',
            ]:
                if isa_name in line:
                    result['vec_ops'][isa_name] = result['vec_ops'].get(isa_name, 0) + 1

        m = RE_VF.search(line)
        if m:
            m2 = RE_INSTR_ID.search(line)
            if m2:
                result['vf_id'] = int(m2.group(1))

    return result


def detect_op(vec_ops, arch):
    """Auto-detect the primary PTO op from the VEC ISA instructions found."""
    isa_to_pto = _A5_ISA_TO_PTO if arch == 'a5' else _A3_ISA_TO_PTO
    best_op, best_count = None, 0
    ignore = {'RV_VLOOPv2', 'RV_SMOVI', 'RV_SMOV', 'RV_PLT', 'RV_SNOP',
              'RV_VLD', 'RV_VST', 'RV_SEND', 'RV_VAG'}
    for isa_name, count in vec_ops.items():
        if isa_name in ignore:
            continue
        pto = isa_to_pto.get(isa_name)
        if pto and count > best_count:
            best_op, best_count = pto, count
    return best_op

# ---------------------------------------------------------------------------
# rvec_pv parser (generalized: binary / unary / scalar)
# ---------------------------------------------------------------------------


def parse_rvec_pv(dump_dir, target_isa, arity, arch_cfg):
    log_name = arch_cfg.get('rvec_pv_log')
    if not log_name:
        return [], []
    log_path = os.path.join(dump_dir, log_name)
    if not os.path.exists(log_path):
        return [], []

    with open(log_path, 'r') as f:
        lines = f.readlines()

    if isinstance(target_isa, list):
        target_isa = target_isa[0]

    inputs_list = []
    outputs_list = []
    n = len(lines)
    idx = 0

    while idx < n:
        line = lines[idx]
        if target_isa in line and 'RVECEX' in line:
            vn_data = vm_data = vd_write = None
            idx += 1
            scan_limit = min(idx + 300, n)
            while idx < scan_limit:
                l = lines[idx]
                if 'Rd Vn:' in l:
                    idx += 1
                    vn_data, idx = parse_hex_lines(lines, idx)
                elif 'Rd Vm:' in l and arity in ('binary', 'ternary'):
                    idx += 1
                    vm_data, idx = parse_hex_lines(lines, idx)
                elif 'Wr Vd:' in l:
                    idx += 1
                    vd_write, idx = parse_hex_lines(lines, idx)
                    break
                elif target_isa in l or 'RV_VLD' in l or 'RV_VST' in l or 'RV_PLT' in l:
                    break
                else:
                    idx += 1

            if arity == 'unary' and vn_data:
                inputs_list.append({'vn': vn_data})
            elif arity in ('binary', 'ternary') and vn_data and vm_data:
                inputs_list.append({'vn': vn_data, 'vm': vm_data})
            elif arity == 'scalar' and vn_data:
                inputs_list.append({'vn': vn_data})
            elif vn_data:
                inputs_list.append({'vn': vn_data, 'vm': vm_data})

            if vd_write:
                outputs_list.append(vd_write)
        else:
            idx += 1

    return inputs_list, outputs_list

# ---------------------------------------------------------------------------
# Comparison & reporting
# ---------------------------------------------------------------------------


def compare_arrays(name, actual, expected, atol=1e-6):
    min_len = min(len(actual), len(expected))
    if min_len == 0:
        print(f"  [{name}] WARNING: empty array, skip")
        return {'name': name, 'status': 'SKIP', 'reason': 'empty'}
    a, e = actual[:min_len], expected[:min_len]
    diff = np.abs(a.astype(np.float64) - e.astype(np.float64))
    max_diff = float(np.max(diff))
    mismatches = int(np.sum(diff > atol))
    result = {
        'name': name, 'max_diff': max_diff,
        'elements': min_len, 'mismatches': mismatches,
        'atol': atol,
    }
    if mismatches == 0:
        result['status'] = 'PASS'
        print(f"  [{name}] PASS - max_diff={max_diff:.8f}, elements={min_len}")
    else:
        result['status'] = 'FAIL'
        fi = int(np.argmax(diff > atol))
        result['first_err_idx'] = fi
        result['first_err_actual'] = float(a[fi])
        result['first_err_expected'] = float(e[fi])
        print(f"  [{name}] FAIL - max_diff={max_diff:.8f}, "
              f"mismatches={mismatches}/{min_len}")
        print(f"           first mismatch [{fi}]: "
              f"actual={a[fi]}, expected={e[fi]}")
    return result


def save_bin(path, data, quiet=False):
    with open(path, 'wb') as f:
        f.write(data)
    if not quiet:
        print(f"  Saved: {os.path.basename(path)} ({len(data)} bytes)")

# ---------------------------------------------------------------------------
# Stage runners
# ---------------------------------------------------------------------------


def run_gm_load(dump_dir, arch_cfg, tload_ids, np_dtype, golden_dir,
                output_dir, report):
    print("[Stage: gm_load] Parsing GM read log (TLOAD from GM)...")
    dma = arch_cfg['dma_isa']
    re_id = re.compile(rf'{re.escape(dma)}.*id:\s*(\d+)')
    biu_rd = parse_data_blocks_by_id(
        os.path.join(dump_dir, arch_cfg['biu_rd_log']), re_id)
    for isa_id, data in biu_rd.items():
        save_bin(os.path.join(output_dir, f"TLOAD_biu_rd_{isa_id}.bin"), data)

    if golden_dir:
        for i, lid in enumerate(tload_ids[:3]):
            gname = f"input{i+1}.bin"
            gpath = os.path.join(golden_dir, gname)
            if os.path.exists(gpath) and lid in biu_rd:
                golden = np.fromfile(gpath, dtype=np_dtype)
                biu_arr = np.frombuffer(biu_rd[lid], dtype=np_dtype)
                r = compare_arrays(f"GM_read(src{i}) vs {gname}", biu_arr, golden)
                report['stages'].append(r)
    print()
    return biu_rd


def run_ub_write(dump_dir, arch_cfg, tload_ids, np_dtype, biu_rd,
                 output_dir, report):
    print("[Stage: ub_write] Parsing UB write log (TLOAD -> UB)...")
    dma = arch_cfg['dma_isa']
    re_id = re.compile(rf'{re.escape(dma)}.*id:\s*(\d+)')
    ub_wr = parse_data_blocks_by_id(
        os.path.join(dump_dir, arch_cfg['ub_wr_log']), re_id)
    for isa_id, data in ub_wr.items():
        save_bin(os.path.join(output_dir, f"TLOAD_ub_wr_{isa_id}.bin"), data)
    for lid in tload_ids:
        if lid in biu_rd and lid in ub_wr:
            a = np.frombuffer(ub_wr[lid], dtype=np_dtype)
            b = np.frombuffer(biu_rd[lid], dtype=np_dtype)
            r = compare_arrays(f"UB_write vs GM_read (TLOAD id:{lid})", a, b)
            report['stages'].append(r)
    print()
    return ub_wr


def run_vec_compute(dump_dir, arch_cfg, op_name, np_dtype, atol,
                    output_dir, report):
    arity = OP_ARITY.get(op_name, 'binary')
    pto_map = PTO_TO_A5_ISA if 'RV_' in (arch_cfg['vec_prefix'] or 'RV_') else PTO_TO_A3_ISA
    target_isa = pto_map.get(op_name, 'RV_VADD')
    isa_label = target_isa if isinstance(target_isa, str) else target_isa[0]

    print(f"[Stage: vec_compute] Parsing rvec_pv.dump ({isa_label}, arity={arity})...")

    inputs_list, outputs_list = parse_rvec_pv(
        dump_dir, target_isa, arity, arch_cfg)
    print(f"  Found {len(inputs_list)} input sets, {len(outputs_list)} outputs")

    all_vn = bytearray()
    all_vm = bytearray()
    all_vd = bytearray()

    for inp in inputs_list:
        all_vn.extend(inp.get('vn', b''))
        all_vm.extend(inp.get('vm', b''))
    for vd in outputs_list:
        all_vd.extend(vd)

    op_label = op_name.upper()
    save_bin(os.path.join(output_dir, f"{op_label}_rvec_input_vn.bin"), bytes(all_vn))
    if all_vm:
        save_bin(os.path.join(output_dir, f"{op_label}_rvec_input_vm.bin"), bytes(all_vm))
    save_bin(os.path.join(output_dir, f"{op_label}_rvec_output_vd.bin"), bytes(all_vd))

    verify_fn = VERIFY_FN.get(op_name)
    if verify_fn and all_vn and all_vd:
        vn_arr = np.frombuffer(bytes(all_vn), dtype=np_dtype)
        vd_arr = np.frombuffer(bytes(all_vd), dtype=np_dtype)
        if arity in ('binary', 'ternary') and all_vm:
            vm_arr = np.frombuffer(bytes(all_vm), dtype=np_dtype)
            n = min(len(vn_arr), len(vm_arr), len(vd_arr))
            expected = verify_fn(
                vn_arr[:n].astype(np.float64),
                vm_arr[:n].astype(np.float64)
            ).astype(np_dtype)
        elif arity == 'unary':
            n = min(len(vn_arr), len(vd_arr))
            expected = verify_fn(
                vn_arr[:n].astype(np.float64)
            ).astype(np_dtype)
        else:
            n = min(len(vn_arr), len(vd_arr))
            expected = verify_fn(
                vn_arr[:n].astype(np.float64)
            ).astype(np_dtype)

        r = compare_arrays(
            f"{isa_label} output vs expected ({op_label})",
            vd_arr[:n], expected, atol=atol)
        report['stages'].append(r)
    elif not verify_fn:
        print(f"  [INFO] No verify function for '{op_name}', skipping compute check")
    print()


def run_ub_read(dump_dir, arch_cfg, tstore_ids, np_dtype, output_dir, report):
    print("[Stage: ub_read] Parsing UB read log (TSTORE reads UB)...")
    dma = arch_cfg['dma_isa']
    re_id = re.compile(rf'{re.escape(dma)}.*id:\s*(\d+)')
    ub_rd = parse_data_blocks_by_id(
        os.path.join(dump_dir, arch_cfg['ub_rd_log']), re_id)
    for isa_id, data in ub_rd.items():
        save_bin(os.path.join(output_dir, f"TSTORE_ub_rd_{isa_id}.bin"), data)
    print()
    return ub_rd


def run_gm_write(dump_dir, arch_cfg, tstore_ids, np_dtype, golden_dir,
                 ub_rd, output_dir, atol, report):
    print("[Stage: gm_write] Parsing GM write log (TSTORE to GM)...")
    dma = arch_cfg['dma_isa']
    re_id = re.compile(rf'{re.escape(dma)}.*id:\s*(\d+)')
    biu_wr = parse_data_blocks_by_id(
        os.path.join(dump_dir, arch_cfg['biu_wr_log']), re_id)
    for isa_id, data in biu_wr.items():
        save_bin(os.path.join(output_dir, f"TSTORE_biu_wr_{isa_id}.bin"), data)

    for sid in tstore_ids:
        if ub_rd and sid in ub_rd and sid in biu_wr:
            a = np.frombuffer(ub_rd[sid], dtype=np_dtype)
            b = np.frombuffer(biu_wr[sid], dtype=np_dtype)
            r = compare_arrays(f"TSTORE UB_rd vs GM_wr (id:{sid})", a, b)
            report['stages'].append(r)

    if golden_dir and tstore_ids:
        gpath = os.path.join(golden_dir, "golden.bin")
        if os.path.exists(gpath):
            golden = np.fromfile(gpath, dtype=np_dtype)
            last_id = tstore_ids[-1]
            if last_id in biu_wr:
                out = np.frombuffer(biu_wr[last_id], dtype=np_dtype)
                r = compare_arrays("TSTORE GM_write vs golden", out, golden,
                                   atol=atol)
                report['stages'].append(r)
    print()
    return biu_wr

# ---------------------------------------------------------------------------
# CUBE pipe stages
# ---------------------------------------------------------------------------


def run_cube_gm_to_l1(dump_dir, arch_cfg, tload_l1_ids, np_dtype,
                       golden_dir, output_dir, report):
    print("[Stage: cube_gm_load] Parsing GM -> L1 (MTE2 DMA)...")
    dma_l1 = arch_cfg['dma_l1_isa']
    re_id = re.compile(rf'{re.escape(dma_l1)}.*id:\s*(\d+)')
    biu_rd = parse_data_blocks_by_id(
        os.path.join(dump_dir, arch_cfg['biu_rd_log']), re_id)
    for isa_id, data in biu_rd.items():
        save_bin(os.path.join(output_dir, f"TLOAD_L1_biu_rd_{isa_id}.bin"), data)
    if golden_dir:
        for i, lid in enumerate(tload_l1_ids[:3]):
            gname = f"input{i+1}.bin"
            gpath = os.path.join(golden_dir, gname)
            if os.path.exists(gpath) and lid in biu_rd:
                golden = np.fromfile(gpath, dtype=np_dtype)
                arr = np.frombuffer(biu_rd[lid], dtype=np_dtype)
                r = compare_arrays(f"L1_load(src{i}) vs {gname}", arr, golden)
                report['stages'].append(r)
    print()
    return biu_rd


def run_cube_gm_write(dump_dir, arch_cfg, tstore_fixp_ids, np_dtype,
                       golden_dir, output_dir, atol, report):
    print("[Stage: cube_gm_write] Parsing Acc -> GM (FIXP store)...")
    fixp = arch_cfg['fixp_store_isa']
    re_id = re.compile(rf'{re.escape(fixp)}.*id:\s*(\d+)')
    biu_wr = parse_data_blocks_by_id(
        os.path.join(dump_dir, arch_cfg['biu_wr_log']), re_id)
    for isa_id, data in biu_wr.items():
        save_bin(os.path.join(output_dir, f"TSTORE_FIXP_biu_wr_{isa_id}.bin"), data)
    if golden_dir and tstore_fixp_ids:
        gpath = os.path.join(golden_dir, "golden.bin")
        if os.path.exists(gpath):
            golden = np.fromfile(gpath, dtype=np_dtype)
            last_id = tstore_fixp_ids[-1]
            if last_id in biu_wr:
                out = np.frombuffer(biu_wr[last_id], dtype=np_dtype)
                r = compare_arrays("CUBE GM_write vs golden", out, golden,
                                   atol=atol)
                report['stages'].append(r)
    print()

# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


STAGES_ALL = ['gm_load', 'ub_write', 'vec_compute', 'ub_read', 'gm_write']
STAGES_CUBE = ['cube_gm_load', 'cube_gm_write']

ALL_PTO_OPS = sorted(set(list(PTO_TO_A5_ISA.keys()) + list(PTO_TO_A3_ISA.keys())))


def main():
    parser = argparse.ArgumentParser(
        description="General PTO Precision Checker for A3/A5 Dump Logs",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__)
    parser.add_argument('--dump-dir', required=True,
                        help='Path to dump log directory')
    parser.add_argument('--golden-dir', default=None,
                        help='Directory with input1.bin, input2.bin, golden.bin')
    parser.add_argument('--output-dir', default='./precision_output',
                        help='Output directory for .bin and .json')
    parser.add_argument('--dtype', default='float32',
                        choices=['float32', 'float16', 'int32', 'int16', 'int8'],
                        help='Element data type')
    parser.add_argument('--op', default='auto',
                        help=f'PTO operation (auto|{"|".join(ALL_PTO_OPS)})')
    parser.add_argument('--arch', default='a5', choices=['a3', 'a5'],
                        help='Architecture: a3 or a5')
    parser.add_argument('--pipe', default='auto', choices=['auto', 'vec', 'cube'],
                        help='Pipeline: auto (inferred from op), vec, or cube')
    parser.add_argument('--check-stage', default='all',
                        help='Stage(s) to check: all, or comma-separated from '
                             'gm_load,ub_write,vec_compute,ub_read,gm_write,'
                             'cube_gm_load,cube_gm_write')
    parser.add_argument('--atol', type=float, default=-1,
                        help='Absolute tolerance override (-1 = auto per op/dtype)')
    parser.add_argument('--json-report', default=None,
                        help='Path to write JSON report')
    args = parser.parse_args()

    dump_dir = args.dump_dir
    output_dir = args.output_dir
    os.makedirs(output_dir, exist_ok=True)

    dtype_map = {
        'float32': np.float32, 'float16': np.float16,
        'int32': np.int32, 'int16': np.int16, 'int8': np.int8,
    }
    np_dtype = dtype_map[args.dtype]
    arch_cfg = ARCH_CONFIG[args.arch]

    # Resolve pipe
    pipe = args.pipe
    if pipe == 'auto':
        pipe = 'cube' if args.op == 'tmatmul' else 'vec'

    # Parse instruction log
    info = parse_instr_log(dump_dir, arch_cfg, pipe)
    if not info:
        print("[ERROR] Could not parse instruction log")
        sys.exit(1)

    # Auto-detect op
    op_name = args.op.lower()
    if op_name == 'auto':
        op_name = detect_op(info['vec_ops'], args.arch)
        if not op_name:
            print("[WARN] Could not auto-detect op, defaulting to 'tadd'")
            op_name = 'tadd'

    if pipe == 'auto':
        pipe = OP_PIPE.get(op_name, 'vec')

    user_atol = args.atol if args.atol >= 0 else None
    atol = get_tolerance(op_name, np_dtype, user_atol)

    # Resolve stages
    if args.debug_stage == 'all':
        stages = STAGES_CUBE if pipe == 'cube' else STAGES_ALL
    else:
        stages = [s.strip() for s in args.debug_stage.split(',')]

    # Report
    report = {
        'testcase': dump_dir,
        'op': op_name,
        'arch': args.arch,
        'pipe': pipe,
        'dtype': args.dtype,
        'atol': atol,
        'stages': [],
        'files': [],
    }

    tload_ids = info['tload_ub_ids']
    tstore_ids = info['tstore_ub_ids']
    tload_l1_ids = info['tload_l1_ids']
    tstore_fixp_ids = info['tstore_fixp_ids']

    print("=" * 70)
    print("PTO Precision Checker")
    print("=" * 70)
    print(f"  Dump dir  : {dump_dir}")
    print(f"  Output dir: {output_dir}")
    print(f"  Operation : {op_name.upper()}")
    print(f"  Arch      : {args.arch.upper()}")
    print(f"  Pipe      : {pipe}")
    print(f"  Dtype     : {args.dtype}")
    print(f"  Tolerance : {atol}")
    print(f"  Stages    : {stages}")
    if pipe == 'vec':
        print(f"  TLOAD IDs : {tload_ids}")
        print(f"  TSTORE IDs: {tstore_ids}")
        print(f"  VEC ops   : {dict(info['vec_ops'])}")
        print(f"  VF ID     : {info['vf_id']}")
    else:
        print(f"  TLOAD L1  : {tload_l1_ids}")
        print(f"  TSTORE FXP: {tstore_fixp_ids}")
    print()

    # ---- VEC pipe stages ----
    biu_rd = {}
    ub_rd = {}

    if 'gm_load' in stages and pipe == 'vec':
        biu_rd = run_gm_load(dump_dir, arch_cfg, tload_ids, np_dtype,
                             args.golden_dir, output_dir, report)

    if 'ub_write' in stages and pipe == 'vec':
        if not biu_rd:
            dma = arch_cfg['dma_isa']
            re_id = re.compile(rf'{re.escape(dma)}.*id:\s*(\d+)')
            biu_rd = parse_data_blocks_by_id(
                os.path.join(dump_dir, arch_cfg['biu_rd_log']), re_id)
        run_ub_write(dump_dir, arch_cfg, tload_ids, np_dtype, biu_rd,
                     output_dir, report)

    if 'vec_compute' in stages and pipe == 'vec':
        run_vec_compute(dump_dir, arch_cfg, op_name, np_dtype, atol,
                        output_dir, report)

    if 'ub_read' in stages and pipe == 'vec':
        ub_rd = run_ub_read(dump_dir, arch_cfg, tstore_ids, np_dtype,
                            output_dir, report)

    if 'gm_write' in stages and pipe == 'vec':
        run_gm_write(dump_dir, arch_cfg, tstore_ids, np_dtype,
                     args.golden_dir, ub_rd, output_dir, atol, report)

    # ---- CUBE pipe stages ----
    if 'cube_gm_load' in stages and pipe == 'cube':
        run_cube_gm_to_l1(dump_dir, arch_cfg, tload_l1_ids, np_dtype,
                           args.golden_dir, output_dir, report)

    if 'cube_gm_write' in stages and pipe == 'cube':
        run_cube_gm_write(dump_dir, arch_cfg, tstore_fixp_ids, np_dtype,
                           args.golden_dir, output_dir, atol, report)

    # ---- Summary ----
    report['files'] = sorted(os.listdir(output_dir))

    pass_count = sum(1 for s in report['stages'] if s.get('status') == 'PASS')
    fail_count = sum(1 for s in report['stages'] if s.get('status') == 'FAIL')
    skip_count = sum(1 for s in report['stages'] if s.get('status') == 'SKIP')

    print("=" * 70)
    print(f"Results: {pass_count} PASS, {fail_count} FAIL, {skip_count} SKIP")
    print(f"Intermediate files in: {output_dir}")
    for fname in report['files']:
        fp = os.path.join(output_dir, fname)
        sz = os.path.getsize(fp) if os.path.isfile(fp) else 0
        print(f"  {fname:50s} {sz:>8d} bytes")
    print("=" * 70)

    if args.json_report:
        json_path = args.json_report
        with open(json_path, 'w') as jf:
            json.dump(report, jf, indent=2, default=str)
        print(f"JSON report: {json_path}")

    overall = 'PASS' if fail_count == 0 else 'FAIL'
    print(f"Overall: {overall}")
    sys.exit(0 if fail_count == 0 else 1)


if __name__ == '__main__':
    main()
