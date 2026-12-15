### TRACE-FINALIZE: 任务完成时写入最终结果

在任务最后（cake 阶段 11 / cake-evo 步骤 5 / cake-partial 阶段 5）：

```bash
python3 -c "
import json, datetime
with open('${TRACE_FILE}') as f: data = json.load(f)

# 写入完成时间
now = datetime.datetime.now()
data['completed_at'] = now.isoformat() + 'Z'
started = datetime.datetime.fromisoformat(data['started_at'].rstrip('Z'))
data['total_duration_s'] = round((now - started).total_seconds(), 1)

# 写入最终结果（从 evaluation_results.json 读取）
try:
    eval_path = '${OUTPUT_DIR}/evaluation_results.json'
    with open(eval_path) as ef: eval_data = json.load(ef)
    data['final_result'] = {
        'compilation_success': eval_data.get('compilation_success', False),
        'precision_passed': eval_data.get('precision_passed', False),
        'speedup': eval_data.get('speedup', 0),
        'base_time_ms': eval_data.get('base_time_ms', 0),
        'gen_time_ms': eval_data.get('gen_time_ms', 0)
    }
except FileNotFoundError:
    data['final_result'] = {'compilation_success': False, 'precision_passed': False, 'speedup': 0}

# 生成影响摘要
skills = data['skills']
data['skill_impact_summary'] = {
    'total_skills_called': len(skills),
    'total_duration_s': round(sum(s.get('duration_s', 0) or 0 for s in skills), 1),
    'failed_skills': [s['skill_name'] for s in skills if s.get('status') == 'failed'],
    'retried_skills': [s['skill_name'] for s in skills if (s.get('retry_count', 0) or 0) > 0],
    'critical_path': [s['skill_name'] for s in skills if s.get('status') == 'success'],
    'optimization_skills': [s['skill_name'] for s in skills if s['skill_name'] in ('code-performance-advisor', 'dsl-optimization')],
    'debug_skills_used': [s['skill_name'] for s in skills if s['skill_name'] in ('ascendc-op-debug',)]
}

with open('${TRACE_FILE}', 'w') as f: json.dump(data, f, indent=2, ensure_ascii=False)
print('TRACE: finalized skill_trace.json')
print(f'  Total skills: {len(skills)}')
print(f'  Total time: {data[\"total_duration_s\"]}s')
print(f'  Failed: {data[\"skill_impact_summary\"][\"failed_skills\"]}')
print(f'  Final speedup: {data[\"final_result\"].get(\"speedup\", \"N/A\")}x')
"
```

