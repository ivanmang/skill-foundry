## 输入

1. **待检查的内容**：用户输入需要检查质量的 Markdown 内容，支持以下三种形式：
   - 一段 Markdown 内容（直接输入文本）
   - 一个 Markdown 文档的绝对路径
   - 多个 Markdown 文档路径（英文逗号分隔）或一个文档目录路径

2. **`-rules` 规则筛选**：指定需要执行的规则序号（可选）
   - 格式：`-rules 1,2,3`
   - 多个规则序号用英文逗号分隔
   - 不提供则执行全部规则

3. **`--skip-tag` 跳过标签检查**（可选）
   - 格式：`--skip-tag`（无值参数，存在即生效）
   - 作用：跳过标签检查步骤（步骤2.3），仅执行规则检查
   - 示例：`D:\markdown\doc.md --skip-tag`

4. **`--skip-encoding` 跳过MD编码格式检查**（可选）
   - 格式：`--skip-encoding`（无值参数，存在即生效）
   - 作用：跳过MD编码格式检查步骤（步骤2.4），仅执行规则检查
   - 示例：`D:\markdown\doc.md --skip-encoding`

### 示例

```
# 全部检查
/markdown-compliance-quality-checker "文档路径"

# 仅检查规则1和3
/markdown-compliance-quality-checker "文档路径" -rules 1,3

# 跳过标签检查
/markdown-compliance-quality-checker "文档路径" -skip-tag
```

## 输出

输出一个质检结果JSON文件

- 默认输出目录：当前项目根目录下创建 `/output/` （如果目录不存在则先创建目录）
- 文件命名规则：`compliance-markdown-check-result.json`

### 质检结果统一 JSON 格式

```json
[
  {
    "rule_group": "xxx",
    "rule_item": "xxx",
    "rule_type": "xxx",
    "rule_name": "xxx",
    "snippet": "xxx",
    "description": "xxx",
    "rule_level": "xxx",
    "file_name": "xxx",
    "line_number": "xxx",
    "location": "xxx",
    "suggestion": "xxx"
  }
]
```

#### 输出字段说明

| 字段名 | 类型 | 描述 | 要求 |
| --- | --- | --- | --- |
| rule_group | string | 问题大类 | 固定为"通用规则" |
| rule_item | string | 规则项名称 | 必须与规则文件中的规则项名称一致 |
| rule_type | string | 规则类型 | 必须与规则文件中的规则类型一致 |
| rule_name | string | 规则名称 | 必须与规则文件中的规则名称一致 |
| snippet | string | 问题内容片段 | 直接引用文档内容 |
| description | string | 问题的具体描述 | 清晰说明问题，不包含行号 |
| rule_level | string | 级别 | 必须与规则文件中的级别一致 |
| file_name | string | 文档名称 | 必须是用户输入的Markdown文档名称 |
| line_number | string | 问题行号 | 必须从带行号的文档内容中直接获取 |
| location | string | 问题所在的行链接 | vscode://file/绝对路径:行号 |
| suggestion | string | 问题的具体修改建议 | 直接给出正确形式，不包含行号 |

