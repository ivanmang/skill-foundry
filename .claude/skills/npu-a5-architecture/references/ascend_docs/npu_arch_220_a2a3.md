# NPU架构版本220 (A2/A3) - 硬件架构规格

**适用产品型号：**
- Atlas A3 训练系列产品 / Atlas A3 推理系列产品
- Atlas A2 训练系列产品 / Atlas 800I A2 推理产品 / A200I A2 Box 异构组件

## 硬件架构

本架构中AI Core分为AIC（AI Cube）和AIV（AI Vector）两个独立的核，分别用于矩阵计算和向量计算。每个核都有自己的Scalar单元，能独立加载自己的代码段。AIV与AIC之间通过Global Memory进行数据传递。

## 计算单元

### Cube计算单元和Vector计算单元分离部署

本架构中，Cube计算单元和Vector计算单元分别部署在AIC核和AIV核上，每个核都有自己的Scalar单元，能独立加载自己的代码段。

### Vector计算单元
- Vector计算单元的数据来源来自于Unified Buffer，要求32字节对齐。

### Cube计算单元
- Cube计算单元可以访问的存储单元有L0A Buffer、L0B Buffer、L0C Buffer
- L0A Buffer存储左矩阵
- L0B Buffer存储右矩阵
- L0C Buffer存储矩阵乘的结果和中间结果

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

### 跨卡数据搬运（Hccs物理链路）
在跨卡通信算子开发场景，DataCopy类接口支持跨卡数据搬运。在Atlas A2训练系列产品/Atlas 800I A2推理产品/A200I A2 Box异构组件设备上，仅支持Hccs物理链路。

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

支持三种模式：

- **模式0**：AI Core核间同步（所有AIC核或所有AIV核）
- **模式1**：AI Core内部，AIV核之间的同步
- **模式2**：AI Core内部，AIC与AIV之间的同步

CrossCoreSetFlag和CrossCoreWaitFlag接口配合使用，flagId取值范围0-10。

### 核间同步注意事项

- CrossCoreSetFlag和CrossCoreWaitFlag必须成对使用
- 模板参数和flagId必须完全一致
- 不允许连续设置同一个flagId
- 与Matmul高阶API可能存在flagId冲突
- 同一flagId的计数器最多可以设置16次
- CrossCoreWaitFlag默认使用PIPE_S

---
Source: https://www.hiascend.com/document/detail/zh/CANNCommunityEdition/83RC1alpha002/opdevg/Ascendcopdevg/atlas_ascendc_10_0011.html
