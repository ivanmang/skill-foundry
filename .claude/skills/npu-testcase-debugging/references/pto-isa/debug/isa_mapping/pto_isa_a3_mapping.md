# A3 PTO-ISA → A3 ISA Instruction → A3 CCE Instruction Mapping

This document maps each PTO-ISA operation to its corresponding A3 hardware ISA instruction and A3 CCE intrinsic function.

---

### Instruction Mapping Table

#### DMA & Sync (11)
| PTO-ISA | A3 ISA Instruction | A3 CCE Intrinsic | Pipe | Typical Latency |
|--------|-------------------|---------------------|------|-----------------|
| TLOAD (GM→UB) | MOV_SRC_TO_DST_ALIGN | copy_gm_to_ubuf_align_b8/b16/b32 | MTE2 | Variable (DMA) |
| TLOAD (GM→L1) | MOV_SRC_TO_DST_ALIGN | copy_gm_to_cbuf_multi_nd2nz_b8/b16/b32s, copy_gm_to_cbuf | MTE2 | Variable (DMA) |
| TSTORE (UB→GM) | MOV_SRC_TO_DST_ALIGN | copy_ubuf_to_gm_align_b8/b16/b32 | MTE3 | Variable (DMA) |
| TSTORE (L1→GM) | MOV_SRC_TO_DST_ALIGN | copy_cbuf_to_gm, copy_matrix_cc_to_gm | MTE3 | Variable (DMA) |
| TCOPY | COPY_UB_TO_UB | copy_ubuf_to_ubuf | VEC | TODO |
| TPREFETCH | MOV_SRC_TO_DST_ALIGN | copy_gm_to_ubuf_align_b8/b16/b32 (via TLoad) | MTE2 | Variable (DMA) |
| Event\<src,dst\> | SET_FLAG / WAIT_FLAG | set_flag / wait_flag | MTE2/VEC/MTE3 | Sync barrier |
| TPUSH (C2V, Acc→GM) | WAIT_FLAG_DEV + COPY_CC_TO_CBUF + MOV_SRC_TO_DST_ALIGN + FFTS_CROSS_CORE_SYNC | wait_flag_dev (allocate), copy_matrix_cc_to_gm (TSTORE Acc→GM), ffts_cross_core_sync (record) | FIXP/MTE3 | TODO |
| TPUSH (V2C, UB→GM) | WAIT_FLAG_DEV + MOV_SRC_TO_DST_ALIGN + FFTS_CROSS_CORE_SYNC | wait_flag_dev (allocate), copy_ubuf_to_gm_align (TSTORE UB→GM), ffts_cross_core_sync (record) | MTE3 | TODO |
| TPOP (C2V, GM→UB) | WAIT_FLAG_DEV + MOV_SRC_TO_DST_ALIGN + FFTS_CROSS_CORE_SYNC | wait_flag_dev (wait), copy_gm_to_ubuf_align (TLOAD GM→UB), ffts_cross_core_sync (free) | MTE2 | TODO |
| TPOP (V2C, GM→L1) | WAIT_FLAG_DEV + MOV_SRC_TO_DST_ALIGN + FFTS_CROSS_CORE_SYNC | wait_flag_dev (wait), copy_gm_to_cbuf (TLOAD GM→L1), ffts_cross_core_sync (free) | MTE2 | TODO |
| pipe_barrier | BAR | pipe_barrier | ALL | Sync barrier |
| TASSIGN | (no ISA — address binding only) | (compile-time address assignment) | — | 0 |

#### Binary Element-wise Ops (tile op tile)(9)
| PTO-ISA | A3 ISA Instruction | A3 CCE Intrinsic | Pipe | Typical Latency |
|--------|-------------------|---------------------|------|-----------------|
| TADD | VADD | vadd | VEC | 85 cycles (F16 16x256) |
| TSUB | VSUB | vsub | VEC | TODO |
| TMUL | VMUL | vmul | VEC | TODO |
| TDIV | VDIV | vdiv | VEC | TODO |
| TMAX | VMAX | vmax | VEC | TODO |
| TMIN | VMIN | vmin | VEC | TODO |
| TAND | VAND | vand | VEC | TODO |
| TOR | VOR | vor | VEC | TODO |
| TXOR | VOR + VAND + VNOT | vor, vand, vnot | VEC | TODO |

#### Scalar Ops (tile op scalar) (9)
| PTO-ISA | A3 ISA Instruction | A3 CCE Intrinsic | Pipe | Typical Latency |
|--------|-------------------|---------------------|------|-----------------|
| TADDS | VADDS | vadds | VEC | TODO |
| TSUBS | VADDS | vadds (negated scalar) | VEC | TODO |
| TMULS | VMULS | vmuls | VEC | TODO |
| TDIVS | VDIV + VCONV + VECTOR_DUP | vector_dup, vdiv, vmuls, vconv_s322f32, vconv_f322s32z, vconv_s162f16, vconv_f162s16z | VEC | TODO |
| TMAXS | VMAXS | vmaxs | VEC | TODO |
| TMINS | VMINS | vmins | VEC | TODO |
| TANDS | VECTOR_DUP + VAND | vector_dup, vand | VEC | TODO |
| TORS | VECTOR_DUP + VOR | vector_dup, vor | VEC | TODO |
| TXORS | VECTOR_DUP + VOR + VAND + VNOT | vector_dup, vor, vand, vnot | VEC | TODO |

#### Unary Ops (9)
| PTO-ISA | A3 ISA Instruction | A3 CCE Intrinsic | Pipe | Typical Latency |
|--------|-------------------|---------------------|------|-----------------|
| TABS | VABS | vabs | VEC | TODO |
| TRELU | VRELU | vrelu | VEC | TODO |
| TEXP | VEXP | vexp | VEC | TODO |
| TSQRT | VSQRT | vsqrt | VEC | TODO |
| TRSQRT | VRSQRT | vrsqrt (fast); vector_dup, vsqrt, vdiv (high-precision) | VEC | TODO |
| TLOG | VLN | vln | VEC | TODO |
| TNEG | VMULS | vmuls (scalar=-1) | VEC | TODO |
| TNOT | VNOT | vnot | VEC | TODO |
| TRECIP | VDIV | vector_dup, vdiv (1/src via TDIVS) | VEC | TODO |

#### Compare & Select Ops (4)
| PTO-ISA | A3 ISA Instruction | A3 CCE Intrinsic | Pipe | Typical Latency |
|--------|-------------------|---------------------|------|-----------------|
| TCMP | VCMPV_* | vcmpv_eq, vcmpv_ne, vcmpv_lt, vcmpv_gt, vcmpv_ge, vcmpv_le | VEC | TODO |
| TCMPS | VCMPVS_* | vcmpvs_eq, vcmpvs_ne, vcmpvs_lt, vcmpvs_gt, vcmpvs_ge, vcmpvs_le | VEC | TODO |
| TSEL | VSEL | vsel | VEC | TODO |
| TSELS | VSEL + VECTOR_DUP | vector_dup, vsel | VEC | TODO |

#### Special Vec Ops (11)
| PTO-ISA | A3 ISA Instruction | A3 CCE Intrinsic | Pipe | Typical Latency |
|--------|-------------------|---------------------|------|-----------------|
| TCI | VECTOR_DUP + VCONV + VADDS (multi-row); Scalar loop (single-row) | vector_dup, vconv_f322s32r, vconv_f322f16r, vconv_f162s16r, vadds | VEC/SCALAR | TODO |
| TAXPY | VAXPY | vaxpy | VEC | TODO |
| TLRELU | VLRELU | vlrelu | VEC | TODO |
| TEXPANDS (Vec) | VECTOR_DUP | vector_dup | VEC | TODO |
| TEXPANDS (Mat) | CREATE_CBUF_MATRIX | create_cbuf_matrix, create_cbuf_matrix_bf16 | CUBE | TODO |
| TCVT | VCONV_* | vconv_f322f16{a,c,f,o,r,z}, vconv_f162f32, vconv_s322f32, vconv_f322s32{a,c,f,r,z}, vconv_s162f16, vconv_f162s16{a,c,f,r,z}, vconv_bf162f32, vconv_f322bf16{a,c,f,r,z}, vconv_s82f16, vconv_u82f16, vconv_f162s8{a,c,f,r,z}, vconv_f162u8{a,c,f,r,z}, vconv_deq, ... | VEC | TODO |
| TSHLS | VSHL | vshl | VEC | TODO |
| TSHRS | VSHR | vshr | VEC | TODO |
| TFILLPAD | VECTOR_DUP + VCOPY | vector_dup, vcopy | VEC | TODO |
| TSHL (tile op tile) | Scalar loop (<<) | scalar shift (no dedicated VEC instruction) | SCALAR | TODO |
| TSHR (tile op tile) | Scalar loop (>>) | scalar shift (no dedicated VEC instruction) | SCALAR | TODO |

#### Gather & Sort Ops (5)
| PTO-ISA | A3 ISA Instruction | A3 CCE Intrinsic | Pipe | Typical Latency |
|--------|-------------------|---------------------|------|-----------------|
| TGATHER | VGATHER | vmuls, vgather, vreducev2 | VEC | TODO |
| TGATHERB | VGATHERB | vgatherb | VEC | TODO |
| TSCATTER | VECTOR_DUP + Scalar store | vector_dup (init), scalar indexed store | SCALAR/VEC | TODO |
| TSORT32 | VBS32 + MOV_UB_TO_UB + MOVEV | vbitsort, copy_ubuf_to_ubuf | VEC | TODO |
| TMRGSORT | VMS4V2 + MOV_UB_TO_UB | vmrgsort4, copy_ubuf_to_ubuf | VEC | TODO |

#### Row Reduce Ops (composite, multiple VEC instructions) (6)
| PTO-ISA | A3 ISA Instructions | A3 CCE Intrinsic | Pipe | Typical Latency |
|--------|---------------------|---------------------|------|-----------------|
| TROWSUM | VADD + VCADD + VCGADD | vadd, vcadd, vcgadd | VEC | TODO |
| TROWMAX | VMAX + VCMAX + VCGMAX | vmax, vcmax, vcgmax | VEC | TODO |
| TROWMIN | VMIN + VCMIN + VCGMIN | vmin, vcmin, vcgmin | VEC | TODO |
| TROWPROD | VMUL | vmul | VEC | TODO |
| TROWARGMAX | VCMAX + VREDUCEV2 | vcmax (index mode), vreducev2 | VEC | TODO |
| TROWARGMIN | VCMIN + VREDUCEV2 | vcmin (index mode), vreducev2 | VEC | TODO |

#### Col Reduce Ops (composite) (6)
| PTO-ISA | A3 ISA Instructions | A3 CCE Intrinsic | Pipe | Typical Latency |
|--------|---------------------|---------------------|------|-----------------|
| TCOLSUM | VADD | vadd, copy_ubuf_to_ubuf | VEC | TODO |
| TCOLMAX | VMAX | vmax, copy_ubuf_to_ubuf | VEC | TODO |
| TCOLMIN | VMIN | vmin, copy_ubuf_to_ubuf | VEC | TODO |
| TCOLPROD | VMUL | vmul, copy_ubuf_to_ubuf | VEC | TODO |
| TCOLARGMAX | VADDS + VCMPV + VSEL + VMAX | vadds, vmax, copy_ubuf_to_ubuf | VEC | TODO |
| TCOLARGMIN | VADDS + VCMPV + VSEL + VMIN | vadds, vmin, copy_ubuf_to_ubuf | VEC | TODO |

#### Row/Col Expand Ops (composite: broadcast + binary op) (14)
| PTO-ISA | A3 ISA Instructions | A3 CCE Intrinsic | Pipe | Typical Latency |
|--------|---------------------|---------------------|------|-----------------|
| TROWEXPANDADD | VBRCB + VADD | vbrcb, vadd | VEC | TODO |
| TROWEXPANDSUB | VBRCB + VSUB | vbrcb, vsub | VEC | TODO |
| TROWEXPANDMUL | VBRCB + VMUL | vbrcb, vmul | VEC | TODO |
| TROWEXPANDDIV | VBRCB + VDIV | vbrcb, vdiv | VEC | TODO |
| TROWEXPANDMAX | VBRCB + VMAX | vbrcb, vmax | VEC | TODO |
| TROWEXPANDMIN | VBRCB + VMIN | vbrcb, vmin | VEC | TODO |
| TROWEXPANDEXPDIF | VBRCB + VSUB + VEXP | vbrcb, vsub, vexp (via TROWEXPANDSUB + TEXP) | VEC | TODO |
| TCOLEXPANDADD | VADD | vadd | VEC | TODO |
| TCOLEXPANDSUB | VSUB | vsub | VEC | TODO |
| TCOLEXPANDMUL | VMUL | vmul | VEC | TODO |
| TCOLEXPANDDIV | VDIV | vdiv | VEC | TODO |
| TCOLEXPANDMAX | VMAX | vmax | VEC | TODO |
| TCOLEXPANDMIN | VMIN | vmin | VEC | TODO |
| TCOLEXPANDEXPDIF | VSUB + VEXP | vsub, vexp (via ColExpandExpdifOp) | VEC | TODO |

#### Partial Reduce Ops (composite) (4)
| PTO-ISA | A3 ISA Instructions | A3 CCE Intrinsic | Pipe | Typical Latency |
|--------|---------------------|---------------------|------|-----------------|
| TPARTADD | VADD | vadd, copy_ubuf_to_ubuf | VEC | TODO |
| TPARTMUL | VMUL | vmul, copy_ubuf_to_ubuf | VEC | TODO |
| TPARTMAX | VMAX | vmax, copy_ubuf_to_ubuf | VEC | TODO |
| TPARTMIN | VMIN | vmin, copy_ubuf_to_ubuf | VEC | TODO |

#### Other Composite Vec Ops (8)
| PTO-ISA | A3 ISA Instructions | A3 CCE Intrinsic | Pipe | Typical Latency |
|--------|---------------------|---------------------|------|-----------------|
| TPRELU | VMUL + VCMPVS + VSEL | vmul, vcmpvs_*, vsel | VEC | TODO |
| TREM | VDIV + VSUB + VMUL + VCMPVS + VSEL + VCONV | vdiv, vconv_f322f32f, vmul, vsub, vcmpvs_lt, vadd, vsel (int: +vconv_s322f32, vconv_f322s32r) | VEC | TODO |
| TREMS | VDIV + VSUB + VMULS + VCMPVS + VSEL + VCONV | vector_dup, vdiv, vconv_f322f32f, vmuls, vsub, vcmpvs_lt, vadds, vsel (int: +vconv_s322f32, vconv_f322s32r) | VEC | TODO |
| TFMOD | VDIV + VCONV + VMUL + VSUB | vdiv, vconv_f322f32z, vmul, vsub | VEC | TODO |
| TFMODS | VDIV + VCONV + VMULS + VSUB | vector_dup, vdiv, vconv_f322f32z, vmuls, vsub | VEC | TODO |
| TDEQUANT | VCONV + VADDS + VMULS | vconv_s162f32, vconv_s82f16, vconv_f162f32, vadds, vmuls | VEC | TODO |
| TQUANT | VMUL + VBRCB + VADD + VCONV_* | vmul, vbrcb, vadd, vconv_f322f16, vconv_f322s32r, vconv_s82f16 (via TROWEXPANDMUL + TROWEXPANDADD + TCVT) | VEC | TODO |
| TTRI | VECTOR_DUP + SET_VECTOR_MASK | vector_dup, set_vector_mask, pipe_barrier | VEC/SCALAR | TODO |

#### CUBE, MTE1 & FIXP Pipe Ops (13)
| PTO-ISA | A3 ISA Instruction | A3 CCE Intrinsic | Pipe | Typical Latency |
|--------|-------------------|---------------------|------|-----------------|
| TMATMUL | MMAD | mad | CUBE | TODO |
| TGEMV | MMAD | mad (via TMATMUL) | CUBE | TODO |
| TEXTRACT (L1→L0A) | LOAD_L1_TO_DST_3DV2 (Dst:L0A) | load_cbuf_to_ca, img2colv2_cbuf_to_ca | MTE1 | TODO |
| TEXTRACT (L1→L0B) | LOAD_L1_TO_DST_3DV2 (Dst:L0B), LOAD_L1_TO_DST_2D_TRANSPOSE (Dst:L0B) | load_cbuf_to_cb, load_cbuf_to_cb_transpose, img2colv2_cbuf_to_cb | MTE1 | TODO |
| TINSERT (Acc→L1) | COPY_CC_TO_CBUF | copy_matrix_cc_to_cbuf | MTE1 | TODO |
| TIMG2COL | LOAD_L1_TO_DST_3DV2 (Dst:L0A) | img2colv2_cbuf_to_ca, set_fmatrix, set_fmatrix_b | MTE1 | TODO |
| TSETFMATRIX | MOV_SPR_XN (SPR:FMATRIX / FMATRIX_B) | set_fmatrix, set_fmatrix_b | MTE1 (config) | TODO |
| TSETIMG2COLPADDING | SET_PADDING | set_padding | MTE1 (config) | TODO |
| TSETIMG2COLRPT | SET_L3D_RPT | set_l3d_rpt | MTE1 (config) | TODO |
| TMOV (L1→Bt/Fbuf) | MOV_SRC_TO_FB (Src:L1, Dst:FB) | copy_cbuf_to_bt, copy_cbuf_to_fbuf | FIXP | TODO |
| TMOV (Acc→L1) | COPY_CC_TO_CBUF | copy_matrix_cc_to_cbuf | MTE1 | TODO |
| TSTORE (Acc→GM) | FIX_L0C_TO_DST (Src:L0C32, Dst:OUT) | set_fpc, copy_matrix_cc_to_gm | FIXP | TODO |
| TSTORE (Acc→GM, config) | MOV_SPR_XN (SPR:FPC / ND_PARA) | set_fpc, set_nd_para | FIXP (config) | TODO |

#### Data Layout Ops (2)
| PTO-ISA | A3 ISA Instructions | A3 CCE Intrinsic | Pipe | Typical Latency |
|--------|---------------------|---------------------|------|-----------------|
| TCONCAT | COPY_UB_TO_UB + Scalar store | copy_ubuf_to_ubuf, scalar element copy | VEC/SCALAR | TODO |
| TTRANS | SCATTER_VNCHWCONV_B8/B16/B32 + VCOPY | scatter_vnchwconv_b8/b16/b32, vcopy | VEC | TODO |
