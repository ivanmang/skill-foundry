## 输出合同

默认输出包括：

```text
OUTPUT/
├── collection_manifest.json
├── feature_catalog.json
├── 00_discovery/
├── 01_details/
├── 02_roofline/
├── 03_timeline/
├── 04_source/
├── 05_warp_stall/
├── 06_instruction_timeline/
├── 07_memory_detail/
├── 08_raw_data/
├── 09_timeline_detail/
├── 10_kernel_scale/
├── 11_onchip_memory/
├── _internal/
├── report_payload.json
├── report_index.json
└── report.html
```

`report_index.json` 是机器可读交付回执。`collection_manifest.json` 是采集真源。

## 强制规则

1. 不得伪造缺失指标或从不等价数据推导模块。
2. `memory_info.json` 缺失时，不得用 MemoryDetail 计数伪造片上内存分配寿命和地址。
3. 不得复用 `running`、`aborted`、超时、非零返回或语义空的采集结果。
4. 采集目录不得具有 group/other write 权限；发现后应修正并记录。
5. `--app` 一旦指定即为权威；未指定时必须记录候选排序和选择理由。
6. 应用工作目录默认是 `--operator-path`，不是调用命令时的 shell 目录。
7. Timeline 和 Source 成本较高；只有请求其独有证据时才执行。
8. 报告页面必须使用同一 canonical payload，不得为不同页面重复解析并产生不一致数据。
9. 完整报告允许模块不可用，但必须提供证据和下一步动作。
10. 所有正式提交不得包含 `.pytest_cache`、`__pycache__`、`*.pyc`、运行日志或历史验证结果。

## 参考资料

按需读取，避免一次性加载全部内容：

- `references/collection-workflow.md`：采集计划、参数和 replay 去重；
- `references/environment-and-failure.md`：环境档案、预检、超时和诊断；
- `references/data-contract.md`：manifest、alias、可用性和输出真源；
- `references/visualization-contract.md`：各可视化模块的数据与交互合同；
- `references/validation-and-performance.md`：验证、浏览器检查和性能门禁。
