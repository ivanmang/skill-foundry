## 模块 3：Worktree（cake-evo 专用）

### 3.1 Shared 阶段（main branch）

完成步骤 3（共享前置文件生成）后，在 main branch 上 commit（走模块 1.5 的 `git -C` + guard 规则）：

```bash
EXPECTED_ROOT=$(realpath {REPO_ROOT})
ACTUAL_ROOT=$(git -C "$EXPECTED_ROOT" rev-parse --show-toplevel 2>/dev/null)
[ "$ACTUAL_ROOT" = "$EXPECTED_ROOT" ] || { echo "[git-vm] ABORT: wrong repo root"; exit 1; }

git -C "$EXPECTED_ROOT" add "{op_name}Custom/" "{op_name}.cpp" "*_custom.py" "*_functional.py" "*.json"
git -C "$EXPECTED_ROOT" commit -m "stage 4: generate shared files for {op_name}"
```

### 3.2 创建并行变体 Worktree

在步骤 4.1 创建轮次目录时（取代直接 mkdir + cp），对每个并行索引 p：

```bash
# ⚠️ 必须使用绝对路径防止 cd 后相对路径嵌套（WF-001/WF-002）
REPO_ROOT=$(realpath output/{op_name}_evo_{timestamp})

# 创建 worktree，基于 main 创建新 branch
git -C ${REPO_ROOT} worktree add ${REPO_ROOT}/round_{r}/parallel_{p} \
    -b evo/{op_name}/r{r}-p{p} main

# 复制 shared 文件到 worktree（使用绝对路径，避免 cd 后路径嵌套）
cp -r ${REPO_ROOT}/shared/* ${REPO_ROOT}/round_{r}/parallel_{p}/
```

> **注意**：`round_*/` 在 cake-evo 的 `.gitignore` 中被排除（防止主仓库追踪），每个 worktree 拥有独立的 `.git` 文件指向自身 branch，因此 `git -C ${REPO_ROOT}/round_{r}/parallel_{p}` 操作的是该 worktree 的 branch。

### 3.3 子 Agent 在 Worktree 中 commit

cake-partial 子 Agent 的工作目录为 `{REPO_ROOT}/round_{r}/parallel_{p}/`，所有 commit 操作走 `git -C` + guard：

```bash
# {output_dir} 为该变体的绝对路径，由 cake-evo 在 prompt 中传入
EXPECTED_ROOT=$(realpath {output_dir})
ACTUAL_ROOT=$(git -C "$EXPECTED_ROOT" rev-parse --show-toplevel 2>/dev/null)
[ "$ACTUAL_ROOT" = "$EXPECTED_ROOT" ] || { echo "[git-vm] ABORT: wrong worktree root"; exit 1; }

git -C "$EXPECTED_ROOT" add <该阶段对应文件模式>   # 见 2.4 表格
git -C "$EXPECTED_ROOT" commit -m "{commit_message}"
```

> **WF-004**：禁止使用 `git -C {EVO_DIR} add -A` 提交 worktree 文件——`{EVO_DIR}` 的 `.gitignore` 中排除了 `round_*/`，这样提交会落到 main branch 而非变体 branch。必须用 `git -C {output_dir}` 直接在 worktree 内提交（worktree 的 `.git` 文件指向自身 branch）。

### 3.4 轮次结束：Merge 最优变体

每轮结束，选出最优变体（精度通过 + 最高加速比）后，merge 到 main：

```bash
git -C {REPO_ROOT} merge --no-ff evo/{op_name}/r{r}-p{p} \
    -m "merge best variant r{r}-p{p} (speedup: {speedup}x)"
```

> **--no-ff 原因**：所有变体 branch 共享 stage4-7 的相同 commit 对象，直接 merge 会 fast-forward，导致 main 上看不到 merge 节点，无法区分哪些 stage9 来自哪个变体。`--no-ff` 强制生成 merge commit，保留拓扑可读性。

### 3.5 保留所有 Branch 和 Worktree

merge 完成后，**不清理任何 branch 或 worktree**，包括已 merge 的变体。所有历史保留供审计和灵感采样。

### 3.6 分支拓扑

```
main ── shared commit ── merge best r1 ── merge best r2 ── ...
            |                 ^                 ^
            +-- evo/{op}/r1-p0 +               |
            +-- evo/{op}/r1-p1 (archived)      |
            +-- evo/{op}/r2-p0 ----------------+
            +-- evo/{op}/r2-p1 (archived)
```

### 3.7 Remote-CANN-Development 模式兼容性

在 `remote-cann-development` 场景下，worktree 在**本地**创建，编译/评估通过远程执行：

- **Worktree 创建**：与本地模式相同，`git worktree add` 在本地机器执行
- **编译/评估命令**：通过 `uv run ${CLAUDE_SKILL_DIR}/scripts/npu.py exec <target> "<cmd>"` 在远程 NPU 机器执行，结果写回本地
- **代码同步**：使用 `npu.py -w <worktree_path>` 显式指定 worktree 源路径，远程侧会落到 `{repo}.worktrees/{worktree_name}/` 做隔离，避免多 worktree 间互相覆盖：

  ```bash
  # ✅ 正确：显式传 -w，远程路径自动变为 {repo}.worktrees/parallel_{p}/
  uv run ${CLAUDE_SKILL_DIR}/scripts/npu.py \
    -w {REPO_ROOT}/round_{r}/parallel_{p} sync push <target>

  # 或以 worktree 根目录为 cwd，脚本会自动识别为 worktree
  cd {REPO_ROOT}/round_{r}/parallel_{p}
  uv run ${CLAUDE_SKILL_DIR}/scripts/npu.py sync push <target>
  ```

- **Commit 时机**：仍在本地执行（所有 `git commit` 操作不涉及远程），与本地模式规则一致

---

