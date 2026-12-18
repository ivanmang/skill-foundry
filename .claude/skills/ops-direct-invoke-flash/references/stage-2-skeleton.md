### 阶段 2：可编译骨架

目标：得到一个可编译的骨架，以便开始 TDD。

> **simple 档：** 改走「simple 档快速路径」——阶段 2 只做 `cmake` 配置、不 `make`，把唯一一次 ASC 编译推迟到阶段 6。以下步骤 4 的 `make` 属默认（complex）路径。

1. 创建单文件 `{OP}.asc`：device kernel + tiling + host 入口 + `TORCH_LIBRARY` 注册的骨架（kernel 可留空，host 入口直接返回空输出张量）。
2. 创建 `CMakeLists.txt`（参照已完成算子：`find_package(ASC)` + torch_npu，产出 `libop_{OP}.so`）。
3. 创建带占位用例的 `test_{OP}.py`（先放一个接口存在性测试）。
4. 在算子工程根目录构建并运行：`mkdir -p build && cd build && cmake -DCMAKE_ASC_ARCHITECTURES=${NPU_ARCH} .. && make -j`，然后回到算子目录运行 `pytest test_{OP}.py -v`。这是**唯一**需要跑 `cmake` 配置的地方；后续阶段（3~6）改源码后只需 `cd build && make -j` 增量编译，不要 `rm -rf build`。干净重建仅留到阶段 7 做新鲜度验证（或结果可疑时）。

实现细节与代码模式：见 [references/implementation-patterns.md](references/implementation-patterns.md)。

**退出条件：** cmake/make 构建成功，`pytest` 可运行且占位测试出现在输出中。

