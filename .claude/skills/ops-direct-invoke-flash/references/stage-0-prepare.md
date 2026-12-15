### 阶段 0：准备

> 注：本工作流中所有相对路径均相对于**算子工程根目录**（即包含 `CMakeLists.txt` 的目录，例如 `operators/{OP}/`）。如果该目录不是当前工作目录，请先进入它。

1. 对输入进行分类，并据此读取/解析 `$ARGUMENTS`：
   - **文件路径**（磁盘上存在）：读取该文件。分类为 PyTorch/Numpy 片段（`torch.*` / `numpy.*`）、CPU 参考实现（其他 `.py`/`.cpp`/`.c`/`.cu`），或规格说明文档（`.md`/`.txt`/`.rst`）。
   - **内联文本**（不是文件路径）：视为数学公式（包含 LaTeX 或数学记法）或文字描述。
2. 提取或推导算子名 `{OP}`：
   - 如果 `$ARGUMENTS` 是文件，从文件名推导。
   - 如果 `$ARGUMENTS` 是公式或描述，向用户询问一个简短的算子名，或从语义中推导一个。
3. 确认 `{OP}.asc` 尚不存在。
4. 创建 `docs/{OP}/plans/`。
5. 阅读算子工程根目录中一个已完成的算子以了解结构。如果不存在已完成的算子，阅读插件自带的参考算子 `${CLAUDE_SKILL_DIR}/operators/{add,mul,sqrt}`；若连它们也不可用，则仅依赖 [references/implementation-patterns.md](references/implementation-patterns.md)。
6. 探测目标芯片：运行 `python3 ${CLAUDE_SKILL_DIR}/scripts/detect_soc.py`，从输出中读取 `SocVersion` 与 `NpuArch`（形如 `dav-3510`）。据此判定后续路径——`NpuArch` 为 `dav-3510`（Ascend950）时走 `AscendC::Reg` 路径。若脚本因无 NPU 或环境缺失而失败，向用户询问目标芯片。这两个值会在阶段 1 记入 STATE.md。
7. 如果目标是 Ascend950 / `dav-3510`，阅读 [references/reg-api-guide.md](references/reg-api-guide.md) 和 [references/reg-api-patterns.yaml](references/reg-api-patterns.yaml)，并把 `${CLAUDE_SKILL_DIR}/operators/mul`（dav-3510 Reg 路径的最小参考算子）作为 Reg 计算形态的结构参考。同目录下的 `add`/`sqrt` 用的是经典 AscendC 计算 API，仅供 harness/CMake/test 结构参考。在设计前启动一个只读的 API 查询子 Agent，检视本地范例并确认允许/禁止的 Reg API 清单。
8. 判定算子复杂度档位（simple / complex，见上文「算子复杂度分档」），据此缩放后续评审强度。这将在阶段 1 记入 STATE.md。
9. 从 Team `AGENTS.md` frontmatter 读取 `harness.review`（`auto` / `on` / `off`，默认 `auto`），与步骤 8 的档位一起查「文档评审开关」表，确定阶段 3/4/6 是否发起评审 Agent。该取值也在阶段 1 记入 STATE.md。

**退出条件：** 已确定 `{OP}` 名称，`docs/{OP}/plans/` 已存在，已确定参考算子，已探测到目标芯片（`SocVersion` / `NpuArch`），已判定复杂度档位，已读取 `harness.review`。

