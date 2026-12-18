## 标准工作流

### 步骤 1：判断执行模式

- 用户提供算子工程：默认 `full`；
- 用户只需要采集：使用 `collect`；
- 用户已有 `collection_manifest.json`：优先 `visualize`，不得重复采集；
- 只需要检查命令规划：先使用 `--dry-run`。

### 步骤 2：解析环境

稳定主机可建立可复用环境档案：

```bash
python scripts/environment_context.py init \
  --profile /stable/path/msopprof_environment.json \
  --base-dir /path/to/operator \
  --source 'source /usr/local/Ascend/ascend-toolkit/set_env.sh'
```

环境档案只允许复用稳定的 CANN 环境变量、`msprof` 路径和 CLI 能力信息。它不得跳过算子相关的可执行文件、Kernel、调试符号、插桩和产物校验。

涉及环境复用或失效时，读取 `references/environment-and-failure.md`。

### 步骤 3：执行短时预检

正式采集前默认执行一次 `BasicInfo` canary：

- `--launch-count=1`；
- 使用解析出的应用工作目录；
- 使用短时超时；
- 校验返回码和实际产物。

超时、非零返回或语义空产物均视为基础设施失败。立即中止，不得继续执行 Occupancy、Roofline、Timeline、Source 等昂贵采集。

所有 profiler 命令必须在独立进程组中运行。超时后先终止、再强制清理完整进程树，并保存日志和诊断信息。

### 步骤 4：选择最小采集计划

根据请求页面反推采集块，并执行语义去重：

- `Roofline` 已包含标准 Default 指标时，不额外执行相同 Default replay；
- `MemoryDetail` 缺失时，可在 Roofline 产物通过内存模块语义校验后复用；
- Raw Data 优先复用 MemoryDetail，其次复用 Roofline；
- 单次精确 Kernel、单次 launch 的成功 preflight 可复用为 Discovery；
- Timeline、Source、Occupancy 等语义独立模块不得仅因 CLI 支持逗号组合而合并。

详细规则读取 `references/collection-workflow.md`。

### 步骤 5：语义校验产物

命令返回码为 0 不等于采集成功。必须校验：

- profiler 输出目录存在；
- 必需文件存在；
- 产物中包含可解析、非空且符合模块语义的数据；
- alias/reuse 的来源和原因已写入 manifest；
- 顶层 `_internal/run_state.json` 为 `completed`，才允许后续复用。

Source 需要精确构建树中的 `.debug_line`。`-g` 是编译参数，不是 msprof 参数。不得把二进制 printable strings 当作完整源码映射。

### 步骤 6：独立构建报告模块

支持页面：

- `details`：基本信息、核占用率、计算、内存和建议；
- `roofline`：实测点、带宽线、算力上限和交互坐标；
- `timeline`：原生事件、lane、范围选择和切片详情；
- `cache`：Hit/Miss、Block、Cache family 和统计；
- `onchip-memory`：仅使用编译器 `memory_info.json`；
- `source`：源码文件、行、地址、指令和显式关联；
- `warp-stall`：仅使用 SIMT/PCSampling 证据；
- `instruction-timeline`：仅使用受支持的指令时间线产物；
- `raw-data`：原始 CSV 表格。

模块数据合同读取 `references/visualization-contract.md`。

### 步骤 7：生成完整特性报告

要在同一报告中展示所有支持页面，并对缺失模块保留诊断页，使用：

```bash
python scripts/visualize.py \
  --input /path/to/collection \
  --output /path/to/report \
  --feature details \
  --feature roofline \
  --feature timeline \
  --feature cache \
  --feature onchip-memory \
  --feature source \
  --feature warp-stall \
  --feature instruction-timeline \
  --feature raw-data \
  --unavailable-policy explain \
  --report-name msopprof_complete_report.html
```

报告较大时可用 `--compress-payload on` 将载荷以 gzip 内嵌（体积约降低一个数量级，需现代浏览器解压）；默认 `off` 为纯 JSON 内嵌，兼容性最好。两种模式渲染内容一致。

需要预估各 preset 的采集耗时（不重跑 profiler）时：

```bash
python scripts/estimate_runtime.py \
  --timing /path/to/output/_internal/timing_summary.json
```

### 步骤 8：验证与交付

运行结构和真实数据验证：

```bash
python scripts/self_check.py \
  --collection /path/to/collection \
  --output /path/to/validation-output
```

交付时至少说明：

- HTML 报告路径；
- `report_index.json`；
- 可用模块；
- 不可用模块及原因；
- 运行耗时和峰值内存；
- 验证是否通过。

不得让用户打开 `templates/report_template.html`。应打开由 `--report-name` 指定的最终报告，并返回其绝对路径。

