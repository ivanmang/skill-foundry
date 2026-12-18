#!/usr/bin/env python3
"""audit_output.py - independent reference check of a simulator run (step 7 of the search process).

Recomputes the expected output of a case from its INPUT files with numpy and compares it with the kernel's
`output_y.bin` bit for bit. It does not use the case golden: a golden can be wrong, and the harness can
refuse to read an oversized input (see workflows/runner.md, "A [ PASSED ] is evidence only if ...").
A wrong register layout shows up as an exact permutation of the reference, so the common ones are tested.

    audit_output.py <build dir> <case dir> <kind> <n_elements>
    audit_output.py cce/a5/DequantMXFp8Kernel/build91 DequantMXFp8Test.case0_fp8_fp32_128x128 e8m0_f32 16384

kind = <input>_<output>
  mx_f32 | mx_bf16 | mx_f16       fp8 e4m3fn data, ONE f32 scale per 256-value block (AntiMxQuantDintlvB8Vf)
  e8m0_f32 | e8m0_bf16           fp8 e4m3fn data, e8m0 scale per 32 values (AntiMxQuantDequant, DequantMXFp8)
  fp4_e8m0_bf16 | fp4_e8m0_f32   fp4 e2m1 data (two per byte, low nibble first), e8m0 scale per 32 (DequantMXFp4)
Output: f32 is the IEEE product; bf16 is its round-to-nearest-even; f16 numpy's astype (RNE).
Exit code 0 when every element matches, 1 otherwise. Needs numpy and ml_dtypes.
To support another kernel, add a reference function to REFERENCES (inputs -> f32 array) and a kind name."""
from __future__ import annotations

import os
import sys

import numpy as np
import ml_dtypes

DT = {"f32": np.float32, "bf16": np.uint16, "f16": np.float16}


def _rd(bdir, case, name, dtype):
    return np.fromfile(os.path.join(bdir, case, name), dtype=dtype)


def ref_mx(n, bdir, case):
    """fp8 data x one f32 scale per block of 256 values (file: input_x.bin u8, input_scale.bin f32)."""
    x = _rd(bdir, case, "input_x.bin", np.uint8)[:n]
    sc = _rd(bdir, case, "input_scale.bin", np.float32)[: (n + 255) // 256]
    return x.view(ml_dtypes.float8_e4m3fn).astype(np.float32) * np.repeat(sc, 256)[:n]


def _e8m0(bdir, case, n):
    raw = _rd(bdir, case, "input_scale.bin", np.uint8)
    return (raw.astype(np.uint32) << 23).view(np.float32)[: (n + 31) // 32]


def ref_e8m0(n, bdir, case):
    """fp8 data x 2^(e-127) per 32 values."""
    x = _rd(bdir, case, "input_x.bin", np.uint8)[:n]
    return x.view(ml_dtypes.float8_e4m3fn).astype(np.float32) * np.repeat(_e8m0(bdir, case, n), 32)[:n]


def ref_fp4(n, bdir, case):
    """fp4 e2m1 data (low nibble of byte b is element 2b) x 2^(e-127) per 32 values."""
    xb = _rd(bdir, case, "input_x.bin", np.uint8)[: (n + 1) // 2]
    nib = np.stack([xb & 0xF, xb >> 4], axis=1).reshape(-1)[:n]
    return nib.view(ml_dtypes.float4_e2m1fn).astype(np.float32) * np.repeat(_e8m0(bdir, case, n), 32)[:n]


REFERENCES = {"mx": ref_mx, "e8m0": ref_e8m0, "fp4_e8m0": ref_fp4}


def to_bits(a, k):
    if k == "f32":
        return a.astype(np.float32).view(np.uint32)
    if k == "f16":
        return a.astype(np.float16).view(np.uint16)
    u = a.astype(np.float32).view(np.uint32)                       # bf16, round to nearest even
    return ((u + 0x7FFF + ((u >> 16) & 1)) >> 16).astype(np.uint16)


def permutations(ref_bits, n):
    """The layouts a wrong lane order usually produces."""
    G = ref_bits.reshape(-1, 128)
    h = np.empty_like(G)
    h[:, 0::2] = G[:, :64]
    h[:, 1::2] = G[:, 64:]
    return {"[x0 x64 x1 x65 ..] per 128 (PART_EVEN(f0)|PART_ODD(f1) on consecutive registers)": h.reshape(-1)}


def audit(bdir, case, kind, n):
    inp, _, out = kind.rpartition("_")
    ref = REFERENCES[inp](n, bdir, case)
    got = _rd(bdir, case, "output_y.bin", DT[out])
    if got.size < n:
        return False, f"output_y.bin holds {got.size} of {n} elements (or the file is stale)"
    got = got[:n].copy()
    rb = to_bits(ref, out)
    gb = got.view(rb.dtype)
    bad = np.where(rb != gb)[0]
    note = ""
    if bad.size and bad.size < n:
        for name, p in permutations(rb, n).items():
            if np.array_equal(p.view(rb.dtype), gb):
                note = f" = the reference permuted: {name}"
    same = bad.size == 0
    msg = (f"{bdir}/{case}: {'bit-identical' if same else 'DIFFERS'} to the numpy reference "
           f"({bad.size} of {n} differ){note}")
    return same, msg


def main(argv=None):
    a = (argv or sys.argv[1:])
    if len(a) != 4:
        sys.exit(__doc__)
    ok, msg = audit(a[0], a[1], a[2], int(a[3]))
    print(msg)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
