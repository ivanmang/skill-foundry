/**
Copyright (c) 2026 Huawei Technologies Co., Ltd.
This program is free software, you can redistribute it and/or modify it under the terms and conditions of
CANN Open Software License Agreement Version 2.0 (the "License").
Please refer to the License for details. You may not use this file except in compliance with the License.
THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
See LICENSE in the root of the software repository for the full text of the License.
*/

#pragma once

#include <stdint.h>

#ifdef __DAV_VEC__
namespace fp4_dequant {
using namespace __cce_simd;

constexpr uint32_t ROWS = 32;
constexpr uint32_t COLS = 512;
constexpr uint32_t SCALES = COLS / 16;
constexpr uint32_t RAW_STRIDE = COLS / 2 + SCALES;
constexpr uint32_t NZ_ROWS = ROWS + 1;
constexpr uint32_t NZ_ELEMENTS = NZ_ROWS * COLS;

// 输入为 32 条 288 B 记录，输出为 32 个 33 × 16 的 BF16 面板。
// 调用者提供 1024 个 BF16 的独立暂存区，负责 VF 外的搬运和同步。
[aicore] inline void broadcast(__ubuf__ uint8_t* raw, __ubuf__ bfloat16_t* dst0, __ubuf__ bfloat16_t* scaleWrite)
{
    auto* rawScales = raw + COLS / 2;
    auto* scales = scaleWrite;
    auto* dst1 = dst0 + 16;
    constexpr uint32_t STORE_CONFIG = (NZ_ROWS << 16) | (8 * NZ_ROWS);
    __VEC_SCOPE__
    {
        const auto all8 = pset_b8(PAT_ALL);
        const auto all16 = pset_b16(PAT_ALL);
        const auto all32 = pset_b32(PAT_ALL);
        vector_u16 indices, rows;
        vci((vector_s16&)indices, 0, INC_ORDER);
        vshrs(rows, indices, 5, all16, MODE_ZEROING);
        vshls(rows, rows, 8, all16, MODE_ZEROING);
        vadd(indices, indices, rows, all16, MODE_ZEROING);
#pragma unroll 1
        for (uint16_t row = 0; row < ROWS; row += 4) {
            vector_f8e4m3 packed;
            vector_f32 even, odd;
            vector_u32 low;
            vector_bf16 decoded;
            vgather2((vector_u16&)packed, rawScales, indices, all16);
            rawScales += 4 * RAW_STRIDE;
            vcvt(even, packed, all16, PART_P0);
            vcvt(odd, packed, all16, PART_P2);
            vshrs(low, (vector_u32&)even, 16, all32, MODE_ZEROING);
            vor((vector_u32&)decoded, low, (vector_u32&)odd, all32);
            vsts(decoded, scaleWrite, 128, NORM_B16, all16, POST_UPDATE);
        }
        mem_bar(VST_VLD);
#pragma unroll 1
        for (uint16_t pair = 0; pair < ROWS / 2; ++pair) {
#pragma unroll 1
            for (uint16_t chunk = 0; chunk < COLS / 128; ++chunk) {
                vector_u8 packed0, packed1;
                vector_bf16 first, second, scale0, scale1;
                vlds(scale0, scales, pair * 2 * SCALES + chunk * 8, E2B_B16);
                vlds(scale1, scales, (pair * 2 + 1) * SCALES + chunk * 8, E2B_B16);
                vlds(packed0, raw, pair * 2 * RAW_STRIDE + chunk * 64, UNPK4_B8);
                vlds(packed1, raw, (pair * 2 + 1) * RAW_STRIDE + chunk * 64, UNPK4_B8);
                vcvt(first, (vector_f4e2m1x2&)packed0, all8, PART_P0);
                vcvt(second, (vector_f4e2m1x2&)packed1, all8, PART_P0);
                vmul(first, first, scale0, all16, MODE_ZEROING);
                vmul(second, second, scale1, all16, MODE_ZEROING);
                vsstb(first, dst0, STORE_CONFIG, all16, POST_UPDATE);
                vsstb(second, dst1, STORE_CONFIG, all16, POST_UPDATE);
            }
            dst0 -= NZ_ELEMENTS - 32;
            dst1 -= NZ_ELEMENTS - 32;
        }
    }
}

struct Selectors {
    vector_u16 row0, row1, row2, row3;
};

__simd_callee__ inline void initSelectors(Selectors& selectors, uint16_t chunk)
{
    // 用相同的两个四位索引为每对输出选择同一系数。
    const uint16_t first = 4 * chunk * 0x11;
    vbr(selectors.row0, first);
    vbr(selectors.row1, uint16_t(first + 0x11));
    vbr(selectors.row2, uint16_t(first + 0x22));
    vbr(selectors.row3, uint16_t(first + 0x33));
}

__simd_callee__ inline vector_bf16 gatherScales(__ubuf__ uint8_t* raw, vector_u16 indices, vector_bool all16,
                                                vector_bool all32)
{
    // 表内第 16*b + 4*c + r 项存放组内第 r 行的第 8*c + b 个系数。
    vector_f8e4m3 packed;
    vector_f32 even, odd;
    vector_u32 low;
    vector_bf16 table;
    vgather2((vector_u16&)packed, raw + COLS / 2, indices, all16);
    vcvt(even, packed, all16, PART_P0);
    vcvt(odd, packed, all16, PART_P2);
    vshrs(low, (vector_u32&)even, 16, all32, MODE_ZEROING);
    vor((vector_u32&)table, low, (vector_u32&)odd, all32);
    return table;
}

__simd_callee__ inline void decodeRow(__ubuf__ uint8_t*& raw, __ubuf__ bfloat16_t*& dst, vector_bf16 table,
                                      vector_u16 selector, vector_bool all8, vector_bool all16)
{
    // 跨 8 个 NZ 面板写回，再向下一行推进 32 B。
    constexpr uint32_t STORE_CONFIG = (NZ_ROWS << 16) | 1;
    vector_u8 packed;
    vector_bf16 value, scale;
    vlds(packed, raw, RAW_STRIDE, UNPK4_B8, POST_UPDATE);
    vselrv2(scale, table, selector);
    vcvt(value, (vector_f4e2m1x2&)packed, all8, PART_P0);
    vmul(value, value, scale, all16, MODE_ZEROING);
    vsstb(value, dst, STORE_CONFIG, all16, POST_UPDATE);
}

__simd_callee__ inline void decodeGroup(__ubuf__ uint8_t*& raw, __ubuf__ bfloat16_t*& dst, vector_bf16 table,
                                        const Selectors& selectors, vector_bool all8, vector_bool all16)
{
    decodeRow(raw, dst, table, selectors.row0, all8, all16);
    decodeRow(raw, dst, table, selectors.row1, all8, all16);
    decodeRow(raw, dst, table, selectors.row2, all8, all16);
    decodeRow(raw, dst, table, selectors.row3, all8, all16);
}

__simd_callee__ inline void decodeTile(__ubuf__ uint8_t* raw, __ubuf__ bfloat16_t* dst, __ubuf__ uint16_t* scaleIndices)
{
    constexpr uint16_t GROUP_ROWS = 4;
    constexpr uint16_t CHUNK_COLS = 128;
    const auto all8 = pset_b8(PAT_ALL);
    const auto all16 = pset_b16(PAT_ALL);
    const auto all32 = pset_b32(PAT_ALL);
    vector_u16 indices;
    vlds(indices, scaleIndices, 0, NORM);

    // 每张四行表在 4 个列分块之间复用。
    const auto table0 = gatherScales(raw, indices, all16, all32);
    const auto table1 = gatherScales(raw + GROUP_ROWS * RAW_STRIDE, indices, all16, all32);
    const auto table2 = gatherScales(raw + 2 * GROUP_ROWS * RAW_STRIDE, indices, all16, all32);
    const auto table3 = gatherScales(raw + 3 * GROUP_ROWS * RAW_STRIDE, indices, all16, all32);
    const auto table4 = gatherScales(raw + 4 * GROUP_ROWS * RAW_STRIDE, indices, all16, all32);
    const auto table5 = gatherScales(raw + 5 * GROUP_ROWS * RAW_STRIDE, indices, all16, all32);
    const auto table6 = gatherScales(raw + 6 * GROUP_ROWS * RAW_STRIDE, indices, all16, all32);
    const auto table7 = gatherScales(raw + 7 * GROUP_ROWS * RAW_STRIDE, indices, all16, all32);
#pragma unroll 1
    for (uint16_t chunk = 0; chunk < COLS / CHUNK_COLS; ++chunk) {
        Selectors selectors;
        initSelectors(selectors, chunk);
        auto* rawChunk = raw + chunk * (CHUNK_COLS / 2);
        auto* dstChunk = dst + chunk * (NZ_ROWS * CHUNK_COLS);
        decodeGroup(rawChunk, dstChunk, table0, selectors, all8, all16);
        decodeGroup(rawChunk, dstChunk, table1, selectors, all8, all16);
        decodeGroup(rawChunk, dstChunk, table2, selectors, all8, all16);
        decodeGroup(rawChunk, dstChunk, table3, selectors, all8, all16);
        decodeGroup(rawChunk, dstChunk, table4, selectors, all8, all16);
        decodeGroup(rawChunk, dstChunk, table5, selectors, all8, all16);
        decodeGroup(rawChunk, dstChunk, table6, selectors, all8, all16);
        decodeGroup(rawChunk, dstChunk, table7, selectors, all8, all16);
    }
}

// scaleIndices 指向预先就绪的 128 个 uint16_t 偏移，从每组首行的系数区起算。
// j = 16*b + 4*c + r 时，scaleIndices[j] = 288*r + 8*c + b。
[aicore] inline void lookup(__ubuf__ uint8_t* raw, __ubuf__ bfloat16_t* dst, __ubuf__ uint16_t* scaleIndices)
{
    __VEC_SCOPE__
    {
        decodeTile(raw, dst, scaleIndices);
    }
}
} // namespace fp4_dequant
#endif // __DAV_VEC__
