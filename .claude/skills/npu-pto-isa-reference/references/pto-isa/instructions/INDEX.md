# PTO-ISA Instructions Index

Per-instruction ISA reference. Currently **4 instructions fully documented** with operands, encoding details, and simulation behavior. 7 instructions are planned.

## Documented Instructions

### Data Movement

| Instruction | Description | Key Details |
|-------------|-------------|-------------|
| [TLOAD](tload.md) | Load from global memory to tile | Strided, multi-row; supports bf16/fp16/int8/int4b_t; A5 latency tables |
| [TASSIGN](tassign.md) | Assign tile to a memory address for later DMA | Address aliasing semantics; multi-core ordering constraints; cpusim aliasing bug journey |
| [TFILLPAD](tfillpad.md) | Fill padding region of tile with a value | 3 variants (FILLPAD, INPLACE, EXPAND); custom PadValue bit-encoding (⚠️ tricky); real bug fix documented |

### Quantization

| Instruction | Description | Key Details |
|-------------|-------------|-------------|
| [TQUANT MXFP8](tquant-mxfp8.md) | FP32 → MXFP8 (e4m3 + E8M0) quantization | ND→NZ/ZZ layout transformation; E8M0 scale encoding; block-level quantization |

---

### Layout Conversion (via TMOV)

| Instruction | Description | Key Details |
|-------------|-------------|-------------|
| TMOV ND→NZ (2-arg) | Convert FP8 data from ND to NZ fractal | Hardware TMOV tile engine; used after TQUANT |
| TMOV ND→ZZ (3-arg) | Convert E8M0 scale from ND to ZZ fractal | `vgather2`-based; BLK+E2B index construction; requires ND (row-major) input; see [TQUANT MXFP8](tquant-mxfp8.md) §5-6 |

### Applied: MXFP8 DN FlashAttention Data Flow

For a comprehensive reference on how FP8 data and E8M0 scales flow through
UB→L1→L0A/B→L0C→UB in the DN FlashAttention kernel, including the critical
MX group alignment analysis (why DN data requires DN-consistent scales and
ColMajor MatP for the PV matmul), see:
`flash_atten_mxfp8/DN_MXFP8_DATA_FLOW.md` in the pto-isa repo.

## Cross-References

- → [Case Writing](../../case-writing/INDEX.md) — Writing kernels from scratch (load/store dist modes, VF patterns)
- → [Load Dist Modes](../../case-writing/load-dist-modes.md) — All 21 VLD distribution modes (DINTLV, BRC, E2B, UNPK, SPLT, ...)
- → [Store Dist Modes](../../case-writing/store-dist-modes.md) — All 15 VST distribution modes (NORM, PK, INTLV, MRG, ...)
- → [Testing patterns](../testing/INDEX.md) — how to write ST testcases for instructions
- → [Architecture reference](../architecture/INDEX.md) — memory model and tile types
- → [Development journeys](../journeys/INDEX.md) — real-world bug cases for TASSIGN and TFILLPAD
- → [TADD tutorial](../testing/tadd-tutorial.md) — TADD worked example (testing guide, no dedicated instruction doc yet)

---

## Roadmap (Not Yet Documented)

| Instruction | Category |
|-------------|----------|
| TSTORE | Data movement: store tile to global memory |
| TMOV | Data movement: move data between tiles |
| TADD | Compute: element-wise addition |
| TMUL | Compute: element-wise multiplication |
| TMATMUL | Compute: matrix multiplication |
| TROWREDUCE | Reduction: row-wise |
| TCOLREDUCE | Reduction: column-wise |

> To add a new instruction doc: write `<instr>.md`, add a row to the **Documented Instructions** table above.
