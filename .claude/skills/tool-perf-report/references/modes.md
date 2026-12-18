## 输入模式

### 1. 完整采集并生成报告

需要：

- `--operator-path`：算子工程根目录；
- `--output`：采集和报告输出目录；
- 可自动发现或显式指定的 `--app`；
- 应用必需参数，使用可重复的 `--app-arg`；
- 可选的 `--kernel-name`。

```bash
python scripts/run_pipeline.py \
  --operator-path /path/to/operator \
  --output /path/to/output \
  --preset complete
```

### 2. 只使用已有采集结果生成报告

已有目录必须包含 `collection_manifest.json`。

```bash
python scripts/run_pipeline.py \
  --mode visualize \
  --output /path/to/collection \
  --preset complete
```

也可直接运行：

```bash
python scripts/visualize.py \
  --input /path/to/collection \
  --output /path/to/report \
  --preset complete
```

### 3. 定向生成模块

```bash
python scripts/visualize.py \
  --input /path/to/collection \
  --output /path/to/report \
  --feature roofline \
  --feature timeline \
  --feature cache
```

查看可用特性：

```bash
python scripts/visualize.py --list-features
python scripts/visualize.py --explain source
```

不得自行创造特性名称。

