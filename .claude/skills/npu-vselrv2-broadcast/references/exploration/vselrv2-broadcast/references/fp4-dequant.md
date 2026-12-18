# 打包 FP4 到 BF16 NZ 的分组反量化 VF

一次 VF 将 32 行 × 512 列打包的 E2M1 FP4 数据反量化为 BF16。每行的 32 个 E4M3 FP8 缩放系数紧跟在数据后面，每 16 列共享一个系数。两种实现都用 `VSSTB` 写入相同的 NZ 布局。

[完整 VF 源码](../assets/fp4_dequant.h)提供两种可在 A6 向量核中调用的内联实现。下文摘出影响加载、查表和写回的代码。下标从 0 开始，地址公式中的除法向下取整。

## 输入和输出布局

| 区域 | 布局与大小 |
| --- | --- |
| 输入 `raw` | 每行 288 B，前 256 B 为打包 FP4，低半字节对应偶数列，高半字节对应奇数列。后 32 B 为 FP8 系数。共 9 KiB |
| 输出 `dst` | 32 个 NZ 面板，每个面板有 33 行 × 16 个 BF16。前 32 行有效，最后一行保留。每个面板间距 1,056 B，共 33 KiB |
| 广播版暂存区 `scaleWrite` | 按行存放 32 × 32 个 BF16 系数，共 2 KiB |
| 查表版偏移表 `scaleIndices` | 128 个 `uint16_t`，共 256 B，按 256 B 对齐，调用前准备好 |

对逻辑位置 `(row, col)`，下面三个偏移都以**字节**为单位，分别相对输入或输出首地址计算。

```text
FP4   = 288 * row + col / 2
scale = 288 * row + 256 + col / 16
NZ    = 2 * (((col / 16) * 33 + row) * 16 + col % 16)
```

例如第 0 行第 15、16 列的输出字节偏移分别为 30 和 1,056。两列在逻辑上相邻，却属于不同的面板。把整行连续写出会改变结果布局和写回时序。

## 改造前用 E2B_B16 广播加载

`fp4_dequant::broadcast(raw, dst, scaleWrite)` 每次收集四行系数。相对该组首行的系数区，索引 `j + 256 * (j >> 5)` 跳过行与行之间的 FP4 数据。8 次收集、转换和暂存完成后，在同一 VF 中执行一次 `mem_bar(VST_VLD)`。

接着按行对遍历，每对处理 4 个 128 列分块。以下是内层循环，每条 `E2B_B16` 将 8 个系数分别广播到 16 个 lane。

```cpp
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
```

本例 `VSSTB` 的 `STORE_CONFIG` 高 16 位给出面板间距，低 16 位给出散写后游标的前进量，单位均为 32 B（16 个 BF16）。两个 BF16 游标从 `dst` 和 `dst + 16` 开始。`STORE_CONFIG = (33 << 16) | (8 * 33)` 使每次散写后游标前进 8 个面板。4 个分块完成后，各游标回退 `33 * 512 - 32` 个 BF16，落到下一对行的起点。

若按 32 个 bank、每 32 B 交错的简化模型计算，同一行跨面板的 bank 编号每次前进 `33 mod 32 = 1`。这能解释面板间距的影响，实际冲突仍要查看目标设备的写回计数器。

## 寄存器表布局

`fp4_dequant::lookup(raw, dst, scaleIndices)` 先用一次 `vlds(indices, scaleIndices, 0, NORM)` 读入固定偏移。每四行收集一张表，8 张表分开保存在寄存器里。每次 VF 都从当前输入重新收集系数。

每张表含 8 个独立的 32 B 块。设 `r = row % 4` 为组内行号，`c` 为列分块号（0–3），`b` 为分块内的块号（0–7）。每块的 16 项正好容纳 4 个列分块 × 4 行的系数。

| 要定位的值 | 下标或地址 |
| --- | --- |
| 行内系数号 | `8*c + b` |
| BF16 表内 lane | `j = 16*b + 4*c + r` |
| `scaleIndices[j]` | `288*r + 8*c + b`，相对组首行系数区的字节偏移 |
| 每块内共同选择的项 | `i = 4*c + r` |

推广到每行 `C` 个完整的 128 列分块、每张表 `R` 行时，若仍按每 16 列一个系数、每块独立查表，则块内下标为 `c*R + r`，需满足 `C*R <= 16`。还要检查偏移范围、对齐和尾块。增加常驻表或选择器后复核寄存器等待。

向仿真用例提供偏移表时，可在主机端生成下列 128 项，再搬入 UB。收集起点为 `raw + group * 4 * 288 + 256`，偏移中不再加 256。两版都保留 FP8 转换和 BF16 拼接。

```cpp
uint16_t offsets[128];
for (unsigned j = 0; j < 128; ++j) {
    offsets[j] = 288 * (j % 4) + 8 * ((j / 4) % 4) + j / 16;
}
```

另一种方式是在每个 AIV 启动时用独立 VF 在 UB 生成一次固定偏移表，省去这张表的 GM 搬运。首次使用前确保写入完成，整核计时按实际复用次数计入初始化成本。每次反量化仍从当前输入收集系数。

## 改造后用 VSELRV2 查表

外层循环依次处理 4 个列分块。每个分块只为 4 个组内行号生成选择器，在 8 张表上复用。因此 16 次 `VBR` 服务 128 次 `VSELRV2`。

```cpp
const uint16_t first = 4 * chunk * 0x11;
vbr(selectors.row0, first);
vbr(selectors.row1, uint16_t(first + 0x11));
vbr(selectors.row2, uint16_t(first + 0x22));
vbr(selectors.row3, uint16_t(first + 0x33));
```

B16 模式下，每对输出只读取一个 32 位选择器字的低字节。低 4 位选偶数 lane，高 4 位选奇数 lane，均在本块内索引。例如 `c=2, r=1` 时，`i=9`。用 `0x99` 让块 `b` 的 16 个输出都取表中 `16*b+9` 号 lane。写成 `0x09` 或 `0x0909` 会交替取块内第 9 项和第 0 项。

处理列分块 `c` 时，将输入字节指针设为 `raw + 64*c`，输出 BF16 指针设为 `dst + 33*128*c`，再按组逐行调用下方代码。FP4 加载与系数查表可独立执行，在乘法处汇合。

```cpp
constexpr uint32_t STORE_CONFIG = (NZ_ROWS << 16) | 1;
vector_u8 packed;
vector_bf16 value, scale;
vlds(packed, raw, RAW_STRIDE, UNPK4_B8, POST_UPDATE);
vselrv2(scale, table, selector);
vcvt(value, (vector_f4e2m1x2&)packed, all8, PART_P0);
vmul(value, value, scale, all16, MODE_ZEROING);
vsstb(value, dst, STORE_CONFIG, all16, POST_UPDATE);
```

`RAW_STRIDE = 288`，`NZ_ROWS = 33`。每处理一行，输入游标推进 288 B，输出游标推进 32 B。两版的面板间距相同，散写后的游标步长随循环顺序变化。查表版去掉每次 VF 内的 8 次系数暂存、相关屏障和 128 次系数回读，保留 128 次 FP4 加载和 128 次 NZ 散写。

## 仿真对照

头文件提供完整的 VF 计算体，调用者负责 UB 分配、输入搬运、同步、算子启动和结果回读。

**先核对生成代码。** 在同一个 A6 测试工程中，用相同的编译器和选项构建 `broadcast` 和 `lookup`。对照反汇编，确认查表版用 `VSELRV2` 取代了系数的 `E2B_B16` 广播加载，保留了 FP4 加载、转换和 `VSSTB` 散写。更换编译器后，重新构建并测量两版。

**再做配对测量。** 以下是可供新实验采用的配置。历史记录未提供完整的逐次调用日志。

1. 两版使用相同的仿真器配置、输入数据、输入输出 UB 地址和缓冲区轮转顺序。分别提供互不覆盖的暂存区和偏移表。查表版在首次调用前将偏移表搬到 UB，确认 MTE2 写入完成。将每次 VF 内读取偏移表的开销计入耗时。
2. 用已知值预填每个面板的填充行和输出缓冲区两侧的保护区。核对 16,384 个 BF16 元素与独立参考逐位一致，确认 512 个填充位置及保护区未写入。保留输入复用和 MTE3 读出所需的同步。
3. 可在同一 AIV 上用两组输入、输出缓冲区交替处理 6 份输入。精度测试逐次回读，计时测试只在最后两次调用后分别回读对应缓冲区。按[日志判读方法](vf-log.md#定位一次调用)提取每次调用的 `vf_real_execute_time`，单列首次调用，再逐次对齐后 5 次调用并比较总和。

[历史汇总](vf-log.md#与示例源码对应的耗时)中，广播版为 344 ticks，缓存偏移的八表查找版为 263 ticks。这两个单次稳态值来自不同轮次，不能用作新仿真的固定通过条件。
