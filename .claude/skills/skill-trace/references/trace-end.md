### TRACE-END: 记录 skill 完成

在每个 skill 执行**之后**，更新最后一条记录：

```bash
python3 -c "
import json, datetime
with open('${TRACE_FILE}') as f: data = json.load(f)
entry = data['skills'][-1]
assert entry['skill_name'] == '${SKILL_NAME}', f'Trace mismatch: expected ${SKILL_NAME}, got {entry[\"skill_name\"]}'
now = datetime.datetime.now()
started = datetime.datetime.fromisoformat(entry['started_at'].rstrip('Z'))
entry['completed_at'] = now.isoformat() + 'Z'
entry['duration_s'] = round((now - started).total_seconds(), 1)
entry['status'] = '${STATUS}'  # success / failed / skipped
entry['retry_count'] = ${RETRY_COUNT}
entry['output_summary'] = '${OUTPUT_SUMMARY}'
entry['output_files'] = ${OUTPUT_FILES_JSON}  # e.g. [\"file1.json\", \"file2.py\"]
entry['error_message'] = ${ERROR_MSG}  # null or '\"error text\"'
with open('${TRACE_FILE}', 'w') as f: json.dump(data, f, indent=2, ensure_ascii=False)
print(f'TRACE: {\"${SKILL_NAME}\"} completed ({entry[\"duration_s\"]}s, {\"${STATUS}\"})')
"
```

