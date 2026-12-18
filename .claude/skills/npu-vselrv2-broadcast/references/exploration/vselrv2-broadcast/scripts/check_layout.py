#!/usr/bin/env python3
# ----------------------------------------------------------------------------------------------------------
# Copyright (c) 2026 Huawei Technologies Co., Ltd.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# ----------------------------------------------------------------------------------------------------------

"""在主机上用 (FP4 字节地址, 半字节编号, scale 字节地址) 检查布局。"""


def scalar_reference():
    expected = {}
    padding = set()
    destination = 0
    for panel in range(32):
        for row in range(33):
            for column in range(16 * panel, 16 * (panel + 1)):
                if row == 32:
                    padding.add(destination)
                else:
                    row_start = row * (512 // 2 + 512 // 16)
                    byte, nibble = divmod(column, 2)
                    scale = 512 // 2 + column // 16
                    expected[destination] = (
                        row_start + byte,
                        nibble,
                        row_start + scale,
                    )
                destination += 2
    return expected, padding


def baseline_writes():
    scales = [
        group * 4 * 288 + 256 + index + 256 * (index >> 5)
        for group in range(8)
        for index in range(128)
    ]
    panel_stride = 33 * 16  # 以 BF16 元素为单位
    pair_destination = 0
    for pair in range(16):
        for chunk in range(4):
            for pair_row in range(2):
                row = 2 * pair + pair_row
                packed_start = row * 288 + 64 * chunk
                scale_start = row * 32 + 8 * chunk
                for block in range(8):
                    scale = scales[scale_start + block]
                    destination = (
                        pair_destination + pair_row * 16 + block * panel_stride
                    )
                    for element in range(16):
                        byte, nibble = divmod(element, 2)
                        tag = (packed_start + 8 * block + byte, nibble, scale)
                        yield 2 * (destination + element), tag
            pair_destination += 8 * panel_stride
        pair_destination -= 33 * 512 - 32


def selector_index(selector, element):
    return (selector >> (4 * (element % 2))) & 0xF


def lookup_writes():
    # 表项记录相对四行组首个 scale 字节的偏移。
    table = [None] * 128
    for block in range(8):
        for chunk in range(4):
            for row in range(4):
                table[16 * block + 4 * chunk + row] = 288 * row + 8 * chunk + block

    for chunk in range(4):
        selectors = [0x11 * (4 * chunk + row) for row in range(4)]
        packed_start = chunk * 64
        row_destination = chunk * 33 * 128  # 以 BF16 元素为单位
        for group in range(8):
            group_start = group * 4 * 288
            for selector in selectors:
                for block in range(8):
                    destination = row_destination + block * 33 * 16
                    for element in range(16):
                        lane = 16 * block + selector_index(selector, element)
                        scale = group_start + 256 + table[lane]
                        byte, nibble = divmod(element, 2)
                        tag = (packed_start + 8 * block + byte, nibble, scale)
                        yield 2 * (destination + element), tag
                # 模拟 VLD 和 VSSTB 的 POST_UPDATE，下一组沿用这两个游标。
                packed_start += 288
                row_destination += 16


def verify(name, writes, expected, padding):
    seen = set()
    for destination, tag in writes:
        if destination in seen:
            raise ValueError(f"{name}在字节地址 {destination} 重复写入")
        if destination in padding:
            raise ValueError(f"{name}写入了填充字节地址 {destination}")
        if tag != expected.get(destination):
            raise ValueError(
                f"{name}在字节地址 {destination} 写入 {tag}，预期 {expected.get(destination)}"
            )
        seen.add(destination)
    if len(seen) != len(expected):
        raise ValueError(f"{name}遗漏了 {len(expected) - len(seen)} 个元素")


def main():
    # 用低、高半字节不同的选择器单独验证偶数、奇数位置的解码。
    if [selector_index(0xA3, element) for element in range(4)] != [3, 10, 3, 10]:
        raise ValueError("选择器半字节顺序错误")
    expected, padding = scalar_reference()
    verify("双行循环", baseline_writes(), expected, padding)
    verify("查表循环", lookup_writes(), expected, padding)
    print(
        f"双行循环和查表循环均通过校验，各覆盖 {len(expected)} 个元素，"
        f"并跳过 {len(padding)} 个 NZ 填充位置。"
    )


if __name__ == "__main__":
    main()
