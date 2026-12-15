## 模块 1：Init（仓库初始化）

agent 启动、确认 op_name 和输出目录后，立即执行本模块。

### 1.1 确定仓库根目录

- **cake 模式**：`REPO_ROOT=output/{op_name}`
- **cake-evo 模式**：`REPO_ROOT=output/{op_name}_evo_{timestamp}`

### 1.2 初始化步骤

```bash
# 若目录不存在则创建
mkdir -p {REPO_ROOT}

# 检查是否已是 git 仓库，不是则初始化
if [ ! -d {REPO_ROOT}/.git ]; then
  git -C {REPO_ROOT} init -b main
fi
```

### 1.3 生成 .gitignore

若 `{REPO_ROOT}/.gitignore` 不存在，则创建。

**cake 模式**：

```
kernel_meta/
__pycache__/
*.pyc
build_out/
*.o
*.so
_msprof_work/
vendors/
ascend_op_pybind/
pybind_lib/
```

**cake-evo 模式**（额外忽略 worktree 目录和运行时产物）：

```
kernel_meta/
__pycache__/
*.pyc
build_out/
*.o
*.so
round_*/
_msprof_work/
vendors/
ascend_op_pybind/
pybind_lib/
```

### 1.4 初始 commit

```bash
# 用 git -C 指定仓库根，不依赖当前 shell 的 cwd —— 避免 Bash 调用之间
# cd 丢失导致 commit 落到上层 cake 代码仓（见下方「安全原则」）。
git -C {REPO_ROOT} add .gitignore
git -C {REPO_ROOT} commit -m "init: initialize {op_name} workspace"
```

若仓库已存在（已有 commit 历史）则跳过初始 commit。

### 1.5 安全原则（MUST）

以下规则适用于本 skill 每一处 `git add` / `git commit` 的调用：

1. **必须用 `git -C {REPO_ROOT} ...`** 指定仓库根，**禁止**使用 `cd {REPO_ROOT}` + 独立 `git` 行的写法。Bash tool 每次调用都是新 shell，`cd` 不跨调用保留；agent 若在不同 Bash 调用中先 `cd` 再 `git commit`，commit 会落到原 cwd（通常是上层 cake 代码仓），污染仓库历史。
2. **提交前必须验证仓库根**（guard）：

   ```bash
   # 把 {REPO_ROOT} 解成绝对路径，和 git 实际识别的 toplevel 做比对
   EXPECTED_ROOT=$(realpath {REPO_ROOT})
   ACTUAL_ROOT=$(git -C "$EXPECTED_ROOT" rev-parse --show-toplevel 2>/dev/null)
   if [ "$ACTUAL_ROOT" != "$EXPECTED_ROOT" ]; then
     echo "[git-vm] ABORT: expected repo root $EXPECTED_ROOT, got $ACTUAL_ROOT" >&2
     exit 1
   fi
   ```

   guard 触发即中止 commit，并回报 agent；不得忽略该错误继续提交。
3. **绝对不要在外层 cake 代码仓的 cwd 跑本 skill 的 `git commit`**。若发现 main cake repo 的 `git log` 里出现 `stage X: ...` 这种消息，即属于本规则被违反，需要 `git reset --mixed` 回退并重走流程。

---

