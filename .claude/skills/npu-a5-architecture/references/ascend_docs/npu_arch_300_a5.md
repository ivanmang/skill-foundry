# NPU架构版本300 (A5) - 硬件架构规格

**适用产品型号：**
- Atlas 200I/500 A2 推理产品

## 硬件架构

本架构包含AIC（AI Cube）和AIV（AI Vector）核，分别用于矩阵计算和向量计算。

## 存储单元

### 各存储单元的最小访问粒度（对齐要求）

| 核 | 存储单元 | 对齐要求 |
|---|---------|---------|
| AIV | Unified Buffer | 32Byte对齐 |
| AIC | L1 Buffer | 32Byte对齐 |
| AIC | L0A Buffer | 512Byte对齐 |
| AIC | L0B Buffer | 512Byte对齐 |
| AIC | L0C Buffer | 64Byte对齐 |
| AIC | BiasTable Buffer | 64Byte对齐 |

### 推荐数据排布格式

- L0A Buffer：FRACTAL_ZZ
- L0B Buffer：FRACTAL_ZN
- L0C Buffer：FRACTAL_NZ
- L1 Buffer：推荐FRACTAL_NZ格式（降低格式转换开销）
- Unified Buffer：对数据格式没有要求

### 避免Bank冲突

当多个操作尝试同时访问Unified Buffer同一个bank或者bank group时，可能会发生bank冲突（读写冲突、写写冲突、读读冲突），导致访问排队，降低性能。

## 搬运单元

### 对齐要求
- 搬运到Unified Buffer的数据大小需要按照DataBlock对齐
- 其余存储单元的数据搬运必须按分形要求进行搬运

## Fixpipe硬件化加速

Fixpipe是NPU将典型操作进行硬化的加速模块，位于AIC内部，配合Cube计算单元完成随路计算：

### 量化反量化
S322FP16、S322S32、S322S4、S322S8、S322S16、FP322FP16、FP322BF16、FP322S8、FP322S4、FP322FP32

### Relu功能
ReLu、PReLu、Leaky ReLu等激活函数

### 数据格式转换
- Int8 Channel merge：16x16 → 16x32 分形矩阵合并
- Int4 Channel merge：16x16 → 16x64 分形矩阵合并
- F32 Channel split：16x16 → 16x8 分形矩阵分裂
- NZ2ND数据格式转换

## 同步控制

### 核内同步

AI Core内部的执行单元（MTE2搬运单元、Vector计算单元等）以异步并行的方式运行。需通过同步控制协调操作时序：

1. GM→UB搬运完成后再启动Vector单元计算
2. Vector计算完成后再执行UB→GM的数据搬运
3. 前序计算完成后再启动新搬运
4. 前序数据搬出完成后再启动新计算

### EventID使用规则

- 通过AllocEventID或FetchEventID接口获取EventID
- EventID数量有限，使用后立即调用ReleaseEventID释放
- SetFlag和WaitFlag必须成对使用，参数必须完全一致
- 不允许连续设置同一个EventID
- 不建议手动插入TEventID，不能手动插入6和7的TEventID

### 核间同步

**该硬件架构不支持核间同步。**

这是A5架构与A2/A3架构的重要区别：A5不支持CrossCoreSetFlag/CrossCoreWaitFlag等核间同步机制。

---
Source: https://www.hiascend.com/document/detail/zh/CANNCommunityEdition/83RC1alpha002/opdevg/Ascendcopdevg/atlas_ascendc_10_00027.html
