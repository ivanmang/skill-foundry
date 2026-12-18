# PTO-ISA Debug Cases

Collection of debug experiences, issue investigations, and solutions.

## Index by Tags

| File | Tags | Contributor | Summary |
|------|------|-------------|---------|
| [layout_stride/int4b_t_multirow_stride_issue.md](layout_stride/int4b_t_multirow_stride_issue.md) | `layout` `stride` `s4` `int4` `tcvt` `multirow` | Ivan | INT4 multirow stride mismatch when aliasing uint8_t tiles for TLOAD/TSTORE with int4b_t tiles for TCVT |
| [board_only/board_only_correctness_playbook.md](board_only/board_only_correctness_playbook.md) | `board-only` `post-update` `vsts` `norm_b8` `predicate` `pad` `tquant` `mxfp8` | Ivan | Sim-passes/board-fails playbook: POST_UPDATE write hazard, full-VL NORM_B8 byte-0 drop at row boundaries, plt_b* vs pset(PAT_ALL), and "non-determinism = stacked deterministic bugs" diagnostic |
| [nz_stride/nz_plus_one_stride_issue.md](nz_stride/nz_plus_one_stride_issue.md) | `nz` `nz-plus-one` `stride` `vsstb` `copy_ubuf_to_gm_align_v2` `dma` `softmax` `flash-attention` `2vsstb` `overlap` `gm-layout` | jlchen | NZ+1 GM stride mismatch in `copy_ubuf_to_gm_align_v2` for 2VSSTB: burstDstStride must be RowPlusOne*32 (full NZ+1 column width), not vsstb half-block stride (S1/2+1)*32, else second copy overwrites NZ columns 1-3 |
| [nz_stride/nz_plus_one_layout_reference.md](nz_stride/nz_plus_one_layout_reference.md) | `nz` `nz-plus-one` `layout` `stride` `vsstb` `copy_ubuf_to_gm_align_v2` `dma` `softmax` `flash-attention` `golden-comparison` `data-layout` | jlchen | Comprehensive reference for NZ and NZ+1 data layout: ND→NZ→NZ+1 conversion, kernel per-tile vs golden full-matrix differences, copy_ubuf_to_gm_align_v2 parameters for 4VSSTB and 2VSSTB, and golden comparison strategy (skip +1 row for multi-tile) |
| [nz_stride/vsstb_ub_layout_and_tinsert_split2.md](nz_stride/vsstb_ub_layout_and_tinsert_split2.md) | `vsstb` `2vsstb` `tinsert` `split2` `row-split` `nz` `nz-plus-one` `ub-layout` `copy_ubuf_to_cbuf` `srcGap` `vsstb-half-block-stride` | jlchen | VSSTB mode 1 (2VSSTB) stores data in UB with half-block stride (65 blocks/NZ col = 2080 B), not full NZ column stride (129 blocks = 4128 B). TInsertSplitImpl<2> for RowPlusOne must use srcGap=1 (VSSTB stride) and halfSrcOffset=Vec_S0×HalfRowsPlusOne (virtual layout), not real NZ column offsets |

## Tag Legend

- `layout` — Memory layout issues
- `stride` — Stride calculation bugs  
- `s4` / `int4` — INT4/S4 data type related
- `multirow` — Multi-row tile issues
- `tload` — TLOAD instruction issues
- `tstore` — TSTORE instruction issues
- `tcvt` — TCVT (type conversion) issues
- `predicate` — Predication/masking issues
- `reduce` — Reduction operation issues
- `alias` — Tile aliasing issues
- `board-only` — Sim passes, board fails (timing/ordering hazards)
- `post-update` — POST_UPDATE `vstus` / `vstas` write hazards
- `vsts` — `vsts` store granularity / addressing issues
- `norm_b8` — `NORM_B8` byte-granularity store quirks
- `pad` — Source / destination padding issues
- `tquant` / `mxfp8` — TQuant MXFP8 quantization path
- `nz` / `nz-plus-one` — NZ / NZ+1 data layout format issues
- `vsstb` — VSSTB (vector structured store block) instruction issues
- `2vsstb` — 2VSSTB (2-block VSSTB mode) specific issues
- `tinsert` — TINSERT (UB→L1 copy) instruction issues
- `split2` — TInsertMode::SPLIT2 (half-block split) issues
- `row-split` — Row splitting for VSSTB half-blocks
- `ub-layout` — UB (Unified Buffer) memory layout issues
- `copy_ubuf_to_cbuf` — UB→L1 DMA transfer issues
- `srcGap` — Source gap/stride parameter issues
- `vsstb-half-block-stride` — VSSTB half-block stride (HalfRowsPlusOne × c0Size × sizeof(T))
- `dma` — DMA data transfer issues (`copy_ubuf_to_gm_align_v2`)
- `overlap` — Memory overlap / write collision issues
- `gm-layout` — Global memory layout stride issues

## Contributing

1. Create a folder under `debug/` grouped by category (e.g., `layout_stride/`, `reduce_ops/`)
2. Add your debug case `.md` file inside
3. Update this INDEX.md with tags, your name, and summary
