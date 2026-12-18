## 模块 2：Commit（逐阶段提交）

每个阶段成功完成后立即执行。**阶段失败不 commit，保持上次成功状态。**

### 2.1 Commit 操作

每个阶段使用该阶段**明确对应的文件模式**执行 add，不使用 `git add -A`（避免意外提交 profiling 中间文件或远程同步残留）。**必须使用 `git -C` 指定仓库根，见模块 1.5 安全原则**：

```bash
# 先做 guard：确保 {REPO_ROOT} 真的是我们要提交的 repo
EXPECTED_ROOT=$(realpath {REPO_ROOT})
ACTUAL_ROOT=$(git -C "$EXPECTED_ROOT" rev-parse --show-toplevel 2>/dev/null)
[ "$ACTUAL_ROOT" = "$EXPECTED_ROOT" ] || { echo "[git-vm] ABORT: wrong repo root"; exit 1; }

# 再做 add + commit（都带 -C，不依赖 cwd）
git -C "$EXPECTED_ROOT" add <该阶段对应文件模式>   # 见 2.2 表格
git -C "$EXPECTED_ROOT" commit -m "{commit_message}"
```

### 2.2 阶段与 Commit 消息映射（cake 模式）

| 阶段 | git add 目标 | Commit 消息 |
|------|-------------|------------|
| 阶段 0（环境检测） | — | **无 commit**（纯检测，无文件产出） |
| 阶段 1（op-desc-generation 完成） | `"*.json"` | `stage 1: generate op description for {op_name}` |
| 阶段 2（reference-generation 完成） | `"*_reference.py"` | `stage 2: generate PyTorch reference for {op_name}` |
| 阶段 3（functional-conversion 完成） | `"*_functional.py"` | `stage 3: convert to functional API for {op_name}` |
| 阶段 3.5（算子类型检测） | — | **无 commit**（纯检测，无文件变更） |
| 阶段 4（ascend-call-generation 完成） | `"{op_name}Custom/" "{op_name}.cpp" "*_custom.py"` | `stage 4: generate AscendC project for {op_name}` |
| 阶段 5（dsl-baseline-generation 完成） | `"*_dsl.py"` | `stage 5: generate DSL baseline for {op_name}` |
| 阶段 6（dsl-lowering 完成） | `"{op_name}Custom/"` | `stage 6: lower DSL to AscendC for {op_name}` |
| 阶段 7（cake-code-review 完成） | `"{op_name}Custom/"` | `stage 7: pass coding red-line for {op_name}` |
| 阶段 8（ascendc-evaluation 完成，精度未通过） | `"evaluation_results.json"` | `stage 8: code review complete for {op_name}` |
| 阶段 9（评估精度通过，含重试） | `"evaluation_results.json"` | `stage 9: evaluation complete for {op_name} (speedup: {speedup}x)` |
| 阶段 10（Advisor 精炼完成） | `"{op_name}Custom/" "evaluation_results.json"` | `stage 10: advisor refinement for {op_name} (speedup: {new_speedup}x)` |
| 阶段 11（总结） | — | **无 commit**（纯输出，无文件变更） |
| 阶段 12（看板生成，精度通过时执行） | `"dashboard.html"` | `stage 12: generate dashboard for {op_name}` |

> **阶段 8 说明**：若评估精度未通过（仍在重试中），commit 消息使用 `stage 8`；精度最终通过后使用 `stage 9`。每次重试通过后均执行一次 commit。

### 2.3 Commit Hash 嵌入 evaluation_results.json

不引入独立日志文件。在 stage 9 commit 完成后，将 commit hash 写入 `evaluation_results.json` 的 `commit_hash` 字段：

```bash
EXPECTED_ROOT=$(realpath {REPO_ROOT})

# 先执行 stage 9 commit（见 2.2 和 1.5 guard）
git -C "$EXPECTED_ROOT" add evaluation_results.json
git -C "$EXPECTED_ROOT" commit -m "stage 9: evaluation complete for {op_name} (speedup: {speedup}x)"

# 获取 hash 并绑定到 evaluation_results.json（用 -C 读 HEAD，路径相对 EXPECTED_ROOT）
HASH=$(git -C "$EXPECTED_ROOT" rev-parse HEAD)
python3 -c "
import json, pathlib
path = pathlib.Path('$EXPECTED_ROOT') / 'evaluation_results.json'
with open(path) as f: d = json.load(f)
d['commit_hash'] = '${HASH}'
with open(path, 'w') as f: json.dump(d, f, indent=2)
"
git -C "$EXPECTED_ROOT" add evaluation_results.json
git -C "$EXPECTED_ROOT" commit -m "stage 9.hash: bind commit hash for {op_name}"
```

`evaluation_results.json` 最终包含 `"commit_hash"` 字段，hash 与评估结果直接绑定，无需额外日志文件。

### 2.4 cake-partial 模式（cake-evo 子 Agent）

cake-partial 在自己所属的 worktree branch 上按同样规则 commit，从阶段 5 开始：

| 阶段 | git add 目标 | Commit 消息 |
|------|-------------|------------|
| 阶段 5（dsl-baseline-generation 完成） | `"*_dsl.py"` | `stage 5: generate DSL baseline for {op_name}` |
| 阶段 6（dsl-lowering 完成） | `"{op_name}Custom/"` | `stage 6: lower DSL to AscendC for {op_name}` |
| 阶段 7（cake-code-review 完成） | `"{op_name}Custom/"` | `stage 7: pass coding red-line for {op_name}` |
| 阶段 9（评估精度通过） | `"evaluation_results.json"` | `stage 9: evaluation complete for {op_name} (speedup: {speedup}x)` |

---

