## 执行规则

1. git 管理是**内建行为**，agent 不得询问用户是否需要 git 管理
2. **只在阶段成功后 commit**，失败时不 commit
3. 所有编译产物（`.o`、`.so`、`build_out/`）通过 `.gitignore` 排除，不进入版本控制
4. **每阶段使用对应的显式文件模式执行 git add**（见 2.2/2.4 表格），不使用 `git add -A`
5. 初始化时若已是 git 仓库则跳过 init，不覆盖已有历史
6. **所有 `git add` / `git commit` 必须通过 `git -C {REPO_ROOT} ...` 显式指定仓库根**（见模块 1.5）。**禁止**依赖 `cd` + shell cwd；Bash tool 每次调用都是新 shell，cwd 不跨调用保留，写成 `cd ... ; git ...` 多行有可能让 commit 落到上层 cake 代码仓。违反此规则的典型征兆：`main` cake repo 的 `git log` 里出现 `stage X: ...` 消息。
