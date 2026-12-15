### TRACE-START: 记录 skill 开始

在每个 skill 执行**之前**，追加一条记录到 `skills` 数组：

```python
# 概念性 Python 伪代码 — 实际用 bash/jq 或直接在 JSON 中追加
trace_entry = {
    "skill_name": "{skill_name}",
    "stage": "{stage_id}",
    "started_at": "{now_iso}",
    "completed_at": None,
    "duration_s": None,
    "status": "running",
    "retry_count": 0,
    "input_summary": "{简要描述输入}",
    "output_summary": None,
    "output_files": [],
    "error_message": None
}
```

**实际执行方式**（使用 python3 单行脚本操作 JSON）：

```bash
python3 -c "
import json, datetime
with open('${TRACE_FILE}') as f: data = json.load(f)
data['skills'].append({
    'skill_name': '${SKILL_NAME}',
    'stage': '${STAGE_ID}',
    'started_at': datetime.datetime.now().isoformat() + 'Z',
    'completed_at': None,
    'duration_s': None,
    'status': 'running',
    'retry_count': 0,
    'input_summary': '${INPUT_SUMMARY}',
    'output_summary': None,
    'output_files': [],
    'error_message': None
})
with open('${TRACE_FILE}', 'w') as f: json.dump(data, f, indent=2, ensure_ascii=False)
print(f'TRACE: {\"${SKILL_NAME}\"} started')
"
```

