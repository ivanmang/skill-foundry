## 输入

1. **`-doc` 待检查的文档**：用户输入需要检查质量的 API 文档文件（.md 格式）
2. **`-type` 质检类别**：指定需要执行的质检类别
   - `1` 规范性检查
   - `2` 完备性检查
   - `3` 可读性检查
   - `4` 正确性检查
   - `all` 全部检查（默认）
   - 多类别用逗号分隔，如 `-type 1,2,4`

### 示例

```
# 全部检查
/api-doc-qc-aclnn -doc "doc.md" -type all
或
/api-doc-qc-aclnn -doc "doc.md"

# 仅规范性
/api-doc-qc-aclnn -doc "doc.md" -type 1

# 规范性 + 完备性
/api-doc-qc-aclnn -doc "doc.md" -type 1,2
```

## 输出

输出一个质检结果JSON文件

- 默认输出目录：当前工作目录下创建 `/results/` （如果目录不存在则先创建目录）
- 文件命名规则：`{被检查文档名}-qc-result.json`

### 示例

- 待检查的文档 -doc：`/Users/aclnn/docs/aclnnAbs.md`
- 输出质检结果JSON文件到：`./results/aclnnAbs-qc-result.json`

