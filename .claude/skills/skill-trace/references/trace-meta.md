### TRACE-META: 附加元数据（可选）

对于需要记录额外信息的 skill（如 dsl-lowering 的策略选择），追加 metadata 字段：

```bash
python3 -c "
import json
with open('${TRACE_FILE}') as f: data = json.load(f)
entry = data['skills'][-1]
entry.setdefault('metadata', {})
entry['metadata']['strategies_applied'] = ${STRATEGIES_JSON}
with open('${TRACE_FILE}', 'w') as f: json.dump(data, f, indent=2, ensure_ascii=False)
"
```

