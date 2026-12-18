# A5 PTO-ISA → A5 ISA Instruction → A5 CCE Instruction Mapping

This document maps each PTO-ISA operation to its corresponding A5 hardware ISA instruction and A5 CCE intrinsic function.

**Key A5 vs A3 differences:**
- VEC pipe arithmetic ISA uses `RV_` prefix (e.g., `VADD` → `RV_VADD`)
- VEC pipe is split into sub-pipes: RVECLP (loop), RVECSU (scalar), RVECEX (execution), RVECLD (load), RVECST (store)
- MTE2/MTE3 DMA instructions use `v2` suffix: `MOV_SRC_TO_DST_ALIGNv2`
- MTE1 extract uses `LOAD_2Dv2` (was `LOAD_L1_TO_DST_3DV2` in A3)
- CCE: `vbr` replaces `vector_dup`, `vcmp_*` replaces `vcmpv_*`, `vcvt` replaces `vconv_*`, `vgather2` replaces `vgather`
- Cross-core sync uses `wait_intra_block`/`set_intra_block` (A5-specific)

---

### Instruction Mapping Table

#### DMA & Sync (11)
| PTO-ISA | A5 ISA Instruction | A5 CCE Intrinsic | Pipe |
|---------|-------------------|---------------------|------|
| TLOAD (GM→UB) | MOV_SRC_TO_DST_ALIGNv2 | copy_gm_to_ubuf_align_v2 | MTE2 |
| TLOAD (GM→L1, ND2NZ) | MOV_OUT_TO_L1_MULTI_ND2NZ | copy_gm_to_cbuf_multi_nd2nz, copy_gm_to_cbuf_align_v2 | MTE2 |
| TLOAD (GM→L1, DN2NZ) | MOV_OUT_TO_L1_MULTI_DN2NZ | copy_gm_to_cbuf_multi_dn2nz | MTE2 |
| TSTORE (UB→GM) | MOV_SRC_TO_DST_ALIGNv2 | copy_ubuf_to_gm_align_v2 | MTE3 |
| TSTORE (Acc→GM) | FIX_L0C_TO_DST | copy_matrix_cc_to_gm | FIXP |
| TPREFETCH | MOV_SRC_TO_DST_ALIGNv2 | copy_gm_to_ubuf_align_v2 (via TLoad) | MTE2 |
| Event\<src,dst\> | SET_FLAG / WAIT_FLAG | set_flag / wait_flag | MTE2/VEC/MTE3 |
| TPUSH (C2V, Acc→UB local) | WAIT_INTRA_BLOCK + COPY_CC_TO_UB + SET_INTRA_BLOCK | wait_intra_block (allocate), copy_matrix_cc_to_ub (TMOV Acc→UB), set_intra_block (record) | FIXP/MTE1 |
| TPUSH (V2C, UB→L1 local) | WAIT_INTRA_BLOCK + COPY_UB_TO_CBUF + SET_INTRA_BLOCK | wait_intra_block (allocate), copy_ubuf_to_cbuf (TINSERT UB→L1, NZ format), set_intra_block (record) | MTE1/MTE3 |
| TPUSH (C2V_GM, Acc→GM) | WAIT_INTRA_BLOCK + FIX_L0C_TO_DST + SET_INTRA_BLOCK | wait_intra_block (allocate), copy_matrix_cc_to_gm (TSTORE Acc→GM), set_intra_block (record) | FIXP |
| TPUSH (V2C_GM, UB→GM) | WAIT_INTRA_BLOCK + MOV_SRC_TO_DST_ALIGNv2 + SET_INTRA_BLOCK | wait_intra_block (allocate), copy_ubuf_to_gm_align_v2 (TSTORE UB→GM), set_intra_block (record) | MTE3 |
| TPOP (C2V, UB local) | WAIT_INTRA_BLOCK + (TASSIGN only, zero-copy) | wait_intra_block (wait), TASSIGN to UB FIFO slot (no data copy, needs explicit TFREE) | — |
| TPOP (V2C, L1 local) | WAIT_INTRA_BLOCK + (TASSIGN only, zero-copy) | wait_intra_block (wait), TASSIGN to L1 FIFO slot (no data copy, needs explicit TFREE) | — |
| TPOP (C2V_GM, GM→UB) | WAIT_INTRA_BLOCK + MOV_SRC_TO_DST_ALIGNv2 + SET_INTRA_BLOCK | wait_intra_block (wait), copy_gm_to_ubuf_align_v2 (TLOAD GM→UB), set_intra_block (free) | MTE2 |
| TPOP (V2C_GM, GM→L1) | WAIT_INTRA_BLOCK + MOV_OUT_TO_L1_MULTI_ND2NZ + SET_INTRA_BLOCK | wait_intra_block (wait), copy_gm_to_cbuf_multi_nd2nz (TLOAD GM→L1), set_intra_block (free) | MTE2 |
| TFREE | SET_INTRA_BLOCK | set_intra_block | Multiple |
| pipe_barrier | BAR | pipe_barrier | ALL |
| TASSIGN | (no ISA — address binding only) | (compile-time address assignment) | — |

#### Binary Element-wise Ops (tile op tile) (9)
| PTO-ISA | A5 ISA Instruction | A5 CCE Intrinsic | Pipe |
|---------|-------------------|---------------------|------|
| TADD | RV_VADD | vadd | VEC |
| TSUB | RV_VSUB | vsub | VEC |
| TMUL | RV_VMUL | vmul | VEC |
| TDIV | RV_VDIV | vdiv | VEC |
| TMAX | RV_VMAX | vmax | VEC |
| TMIN | RV_VMIN | vmin | VEC |
| TAND | RV_VAND | vand | VEC |
| TOR | RV_VOR | vor | VEC |
| TXOR | RV_VOR + RV_VAND + RV_VNOT | vor, vand, vnot | VEC |

#### Scalar Ops (tile op scalar) (9)
| PTO-ISA | A5 ISA Instruction | A5 CCE Intrinsic | Pipe |
|---------|-------------------|---------------------|------|
| TADDS | RV_VADDS | vadds | VEC |
| TSUBS | RV_VADDS | vadds (negated scalar) | VEC |
| TMULS | RV_VMULS | vmuls | VEC |
| TDIVS | RV_VDIV + RV_VBR + RV_VCVT | vbr, vdiv, vmuls, vcvt | VEC |
| TMAXS | RV_VMAXS | vmaxs | VEC |
| TMINS | RV_VMINS | vmins | VEC |
| TANDS | RV_VBR + RV_VAND | vbr, vand | VEC |
| TORS | RV_VBR + RV_VOR | vbr, vor | VEC |
| TXORS | RV_VBR + RV_VOR + RV_VAND + RV_VNOT | vbr, vor, vand, vnot | VEC |

#### Unary Ops (9)
| PTO-ISA | A5 ISA Instruction | A5 CCE Intrinsic | Pipe |
|---------|-------------------|---------------------|------|
| TABS | RV_VABS | vabs | VEC |
| TRELU | RV_VRELU | vrelu | VEC |
| TEXP | RV_VEXP | vexp | VEC |
| TSQRT | RV_VSQRT | vsqrt | VEC |
| TRSQRT | RV_VDIV + RV_VBR | vbr, vsqrt, vdiv (high-precision) | VEC |
| TLOG | RV_VLN | vln | VEC |
| TNEG | RV_VMULS | vmuls (scalar=-1) | VEC |
| TNOT | RV_VNOT | vnot | VEC |
| TRECIP | RV_VDIV + RV_VBR | vbr, vdiv (1/src via TDIVS) | VEC |

#### Compare & Select Ops (4)
| PTO-ISA | A5 ISA Instruction | A5 CCE Intrinsic | Pipe |
|---------|-------------------|---------------------|------|
| TCMP | RV_VCMP_* | vcmp_eq, vcmp_ne, vcmp_lt, vcmp_gt, vcmp_ge, vcmp_le | VEC |
| TCMPS | RV_VCMPS_* | vcmps_eq, vcmps_ne, vcmps_lt, vcmps_gt, vcmps_ge, vcmps_le | VEC |
| TSEL | RV_VSEL | vsel, plds, pintlv_b16, punpack | VEC |
| TSELS | RV_VSEL + RV_VBR | vbr, vsel, plds | VEC |

#### Special Vec Ops (11)
| PTO-ISA | A5 ISA Instruction | A5 CCE Intrinsic | Pipe |
|---------|-------------------|---------------------|------|
| TAXPY | RV_VAXPY | vaxpy | VEC |
| TLRELU | RV_VLRELU | vlrelu | VEC |
| TEXPANDS (Vec) | RV_VBR | vbr | VEC |
| TEXPANDS (Mat) | CREATE_CBUF_MATRIX | create_cbuf_matrix, create_cbuf_matrix_bf16 | CUBE |
| TCVT | RV_VCVT_* | vcvt (unified API: handles F2F, I2I, I2F, F2I conversions) | VEC |
| TCI | RV_VCI + RV_VMULS + RV_VADDS | vci, vmuls, vadds | VEC |
| TSHL | RV_VSHL | vshl | VEC |
| TSHLS | RV_VSHL | vshl | VEC |
| TSHR | RV_VSHR | vshr | VEC |
| TSHRS | RV_VSHR | vshr | VEC |
| TFILLPAD | RV_VBR + RV_VMOV | vbr, vmov | VEC |

#### Gather & Sort Ops (5)
| PTO-ISA | A5 ISA Instruction | A5 CCE Intrinsic | Pipe |
|---------|-------------------|---------------------|------|
| TGATHER | RV_VGATHER2 | vgather2 | VEC |
| TGATHERB | RV_VGATHER2_BC | vgather2_bc | VEC |
| TSCATTER | RV_VSCAT | vscat | VEC |
| TSORT32 | VBS32 + MOV_UB_TO_UB | vbitsort, copy_ubuf_to_ubuf | PUSHQ/VEC |
| TMRGSORT | VMS4V2 + MOV_UB_TO_UB | vmrgsort4, copy_ubuf_to_ubuf | PUSHQ/VEC |

#### Histogram (1)
| PTO-ISA | A5 ISA Instruction | A5 CCE Intrinsic | Pipe |
|---------|-------------------|---------------------|------|
| THISTOGRAM | RV_CHISTv2 + RV_VCVT_I2I + RV_VADD | chistv2, vcvt, vadd, vbr | VEC |

#### Row Reduce Ops (6)
| PTO-ISA | A5 ISA Instructions | A5 CCE Intrinsic | Pipe |
|---------|---------------------|---------------------|------|
| TROWSUM | RV_VADD + RV_VCADD | vadd, vcadd | VEC |
| TROWMAX | RV_VMAX + RV_VCMAX | vmax, vcmax | VEC |
| TROWMIN | RV_VMIN + RV_VCMIN | vmin, vcmin | VEC |
| TROWPROD | RV_VMUL | vmul | VEC |
| TROWARGMAX | RV_VCMAX + RV_VCMP_* | vcmax (index mode), vcmp_* | VEC |
| TROWARGMIN | RV_VCMIN + RV_VCMP_* | vcmin (index mode), vcmp_* | VEC |

#### Col Reduce Ops (6)
| PTO-ISA | A5 ISA Instructions | A5 CCE Intrinsic | Pipe |
|---------|---------------------|---------------------|------|
| TCOLSUM | RV_VADD | vadd | VEC |
| TCOLMAX | RV_VMAX | vmax | VEC |
| TCOLMIN | RV_VMIN | vmin | VEC |
| TCOLPROD | RV_VMUL | vmul | VEC |
| TCOLARGMAX | RV_VADDS + RV_VCMP_* + RV_VSEL + RV_VMAX | vadds, vcmp_*, vsel, vmax | VEC |
| TCOLARGMIN | RV_VADDS + RV_VCMP_* + RV_VSEL + RV_VMIN | vadds, vcmp_*, vsel, vmin | VEC |

#### Row/Col Expand Ops (14)
| PTO-ISA | A5 ISA Instructions | A5 CCE Intrinsic | Pipe |
|---------|---------------------|---------------------|------|
| TROWEXPANDADD | RV_VDUP + RV_VADD | vldas, vldus, vdup, vadd | VEC |
| TROWEXPANDSUB | RV_VDUP + RV_VSUB | vldas, vldus, vdup, vsub | VEC |
| TROWEXPANDMUL | RV_VDUP + RV_VMUL | vldas, vldus, vdup, vmul | VEC |
| TROWEXPANDDIV | RV_VDUP + RV_VDIV | vldas, vldus, vdup, vdiv | VEC |
| TROWEXPANDMAX | RV_VDUP + RV_VMAX | vldas, vldus, vdup, vmax | VEC |
| TROWEXPANDMIN | RV_VDUP + RV_VMIN | vldas, vldus, vdup, vmin | VEC |
| TROWEXPANDEXPDIF | RV_VEXPDIF / RV_VSUB + RV_VEXP | vexpdif (f32), vsub + vexp (f16) | VEC |
| TCOLEXPANDADD | RV_VADD | vadd | VEC |
| TCOLEXPANDSUB | RV_VSUB | vsub | VEC |
| TCOLEXPANDMUL | RV_VMUL | vmul | VEC |
| TCOLEXPANDDIV | RV_VDIV | vdiv | VEC |
| TCOLEXPANDMAX | RV_VMAX | vmax | VEC |
| TCOLEXPANDMIN | RV_VMIN | vmin | VEC |
| TCOLEXPANDEXPDIF | RV_VEXPDIF / RV_VSUB + RV_VEXP | vexpdif (f32), vsub + vexp (f16) | VEC |

#### Partial Reduce Ops (4)
| PTO-ISA | A5 ISA Instructions | A5 CCE Intrinsic | Pipe |
|---------|---------------------|---------------------|------|
| TPARTADD | RV_VADD | vadd | VEC |
| TPARTMUL | RV_VMUL | vmul | VEC |
| TPARTMAX | RV_VMAX | vmax | VEC |
| TPARTMIN | RV_VMIN | vmin | VEC |

#### Other Composite Vec Ops (7)
| PTO-ISA | A5 ISA Instructions | A5 CCE Intrinsic | Pipe |
|---------|---------------------|---------------------|------|
| TPRELU | RV_VMUL + RV_VCMPS_* + RV_VSEL | vmul, vcmps_*, vsel | VEC |
| TREM | RV_VDIV + RV_VSUB + RV_VMUL + RV_VCMPS_* + RV_VSEL + RV_VCVT | vdiv, vcvt, vmul, vsub, vcmps_*, vadd, vsel | VEC |
| TREMS | RV_VDIV + RV_VSUB + RV_VMULS + RV_VCMPS_* + RV_VSEL + RV_VCVT | vbr, vdiv, vcvt, vmuls, vsub, vcmps_*, vadds, vsel | VEC |
| TFMOD | RV_VDIV + RV_VCVT + RV_VMUL + RV_VSUB | vdiv, vcvt, vmul, vsub | VEC |
| TFMODS | RV_VDIV + RV_VCVT + RV_VMULS + RV_VSUB | vbr, vdiv, vcvt, vmuls, vsub | VEC |
| TDEQUANT | RV_VCVT + RV_VADDS + RV_VMULS | vcvt, vadds, vmuls | VEC |
| TTRI | RV_VBR + RV_VCMP_* + RV_VSEL | vbr, vcmp_*, vsel | VEC |

#### CUBE, MTE1 & FIXP Pipe Ops (19)
| PTO-ISA | A5 ISA Instruction | A5 CCE Intrinsic | Pipe |
|---------|-------------------|---------------------|------|
| TMATMUL | MMAD | mad | CUBE |
| TMATMUL_MX | MMAD_MX | mad_mx | CUBE |
| TGEMV | MMAD | mad (via TMATMUL) | CUBE |
| TEXTRACT (L1→L0A) | LOAD_2Dv2 (Dst:L0A) | load_cbuf_to_ca, load_cbuf_to_ca_mx, img2colv2_cbuf_to_ca | MTE1 |
| TEXTRACT (L1→L0B) | LOAD_2Dv2 (Dst:L0B) | load_cbuf_to_cb, load_cbuf_to_cb_mx | MTE1 |
| TEXTRACT (Acc→L1) | COPY_CC_TO_CBUF | copy_matrix_cc_to_cbuf | MTE1 |
| TEXTRACT (UB→UB) | MOV_UB_TO_UB / RV_VLDS + RV_VSTS | copy_ubuf_to_ubuf, vlds, vsts, vldas, vldus | VEC |
| TINSERT (Acc→L1) | COPY_CC_TO_CBUF | copy_matrix_cc_to_cbuf | MTE1 |
| TINSERT (UB→L1) | COPY_UB_TO_CBUF | copy_ubuf_to_cbuf | MTE1 |
| TINSERT (UB→UB) | MOV_UB_TO_UB / RV_VLDS + RV_VSTS | copy_ubuf_to_ubuf, vlds, vsts, vstas, vstus | VEC |
| TIMG2COL | LOAD_2Dv2 (Dst:L0A) | img2colv2_cbuf_to_ca, set_fmatrix, set_fmatrix_b | MTE1 |
| TSETFMATRIX | MOV_SPR_XN (SPR:FMATRIX) | set_fmatrix, set_fmatrix_b | MTE1 (config) |
| TSETIMG2COLPADDING | SET_PADDING | set_padding, set_padding_b | MTE1 (config) |
| TSETIMG2COLRPT | SET_L3D_RPT | set_l3d_rpt, set_l3d_rpt_b | MTE1 (config) |
| TGETSCALEADDR | (compiler intrinsic) | __cce_pto_get_mx_scale_tile | — (compile-time) |
| TMOV (L1→Bt/Fbuf) | MOV_SRC_TO_FB | copy_cbuf_to_bt, copy_cbuf_to_fbuf | FIXP |
| TMOV (Acc→L1) | COPY_CC_TO_CBUF | copy_matrix_cc_to_cbuf | MTE1 |
| TMOV (Acc→UB) | COPY_CC_TO_UB | copy_matrix_cc_to_ub | MTE1 |
| TMOV (UB→UB, ND→ND) | RV_VLD + RV_VST | vlds, vsts (via TMovVecToVec) | VEC |
| TMOV (UB→UB, ND→NZ) | RV_VLD + RV_VSTB | vlds, vsstb (via TMovToVecNd2Nz) | VEC |
| TMOV (UB→UB, ND→NZ RowPlusOne) | RV_VLD + RV_VSTB | vlds, vsstb (via TMovToVecNd2Nz, +1 row stride for bank conflict avoidance) | VEC |
| TQUANT | RV_VCVT + RV_VMUL + ... | vcvt, vmul, vadd, vbr (via VEC composite) | VEC |

#### Data Layout Ops (3)
| PTO-ISA | A5 ISA Instructions | A5 CCE Intrinsic | Pipe |
|---------|---------------------|---------------------|------|
| TCONCAT | RV_VLDS + RV_VSTS + RV_VGATHER2 | vlds, vsts, vgather2 | VEC |
| TTRANS | RV_VGATHER2 + RV_VLDS + RV_VSTS | vgather2, vlds, vsts, vci, vmuls, vadds | VEC |
| TPACK | RV_VLDS + RV_VSTS | vlds, vsts (with PK_B32/PK_B16 dist) | VEC |

#### A5-Only Ops (3)
| PTO-ISA | A5 ISA Instruction | A5 CCE Intrinsic | Pipe |
|---------|-------------------|---------------------|------|
| MGATHER | SIMT VF kernel (GM→UB indexed gather) | __simt_vf__ kernel (scalar GM load per thread) | PUSHQ (VF mode) |
| MSCATTER | SIMT VF kernel (UB→GM indexed scatter) | __simt_vf__ kernel (scalar GM store per thread) | PUSHQ (VF mode) |
| TRANDOM | RV_VCI + RV_VBR + RV_VMULL + RV_VXOR + RV_VADDC + RV_VADDCS + RV_VINTLV | vci, vbr, vmull, vxor, vaddc, vaddcs, vadds, vintlv (Philox PRNG) | VEC |

---

### Verified via Dump Logs

The following entries were confirmed by running A5 simulator tests (`python3 tests/script/run_st.py -r sim -v a5 -t <test> -g '<filter>'`) and inspecting `core0.veccore0.instr_log.dump` or `core0.cubecore0.instr_log.dump`:

| PTO-ISA | Test Case | A5 ISA (confirmed) | Log File |
|---------|-----------|-------------------|----------|
| TADD | tadd (TADDTest.case_float_64x64_64x64_64x64) | RV_VADD | veccore0 |
| TLOAD (GM→UB) | tadd | MOV_SRC_TO_DST_ALIGNv2 (Src:OUT, Dst:UB) | veccore0 |
| TSTORE (UB→GM) | tmrgsort | MOV_SRC_TO_DST_ALIGNv2 (Src:UB, Dst:OUT) | veccore0 |
| TSORT32 | tsort32 (TSort32Test.case1) | VBS32 | veccore0 (PUSHQ pipe) |
| TMRGSORT | tmrgsort (TMRGSORTTest.case_multi1) | VMS4V2 + MOV_UB_TO_UB | veccore0 (PUSHQ pipe) |
| THISTOGRAM | thistogram (THISTOGRAMTest.case_2x128_MSB) | RV_CHISTv2 | veccore0 |
| TMATMUL | tmatmul (TMATMULTest.case1) | MMAD | cubecore0 |
| TLOAD (GM→L1) | tmatmul | MOV_OUT_TO_L1_MULTI_ND2NZ | cubecore0 |
| TEXTRACT (L1→L0A) | tmatmul | LOAD_2Dv2 (Dst:L0A) | cubecore0 |
| TEXTRACT (L1→L0B) | tmatmul | LOAD_2Dv2 (Dst:L0B) | cubecore0 |
| TSTORE (Acc→GM) | tmatmul | FIX_L0C_TO_DST | cubecore0 |
| TCVT | thistogram | RV_VCVT_I2I | veccore0 |

Other VEC ops (TSUB, TMUL, TDIV, etc.) follow the same `RV_` prefix pattern and are inferred from the consistent naming convention.
