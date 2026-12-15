### TRACE-AGGREGATE: 聚合多变体 trace（仅 cake-evo 使用）

在 cake-evo 步骤 5（最终结果）中，聚合所有变体的 trace 生成全局分析：

```bash
python3 -c "
import json, os, glob

evo_dir = '${EVO_DIR}'
traces = []
for trace_file in sorted(glob.glob(os.path.join(evo_dir, 'round_*/parallel_*/skill_trace.json'))):
    with open(trace_file) as f:
        traces.append(json.load(f))

# 聚合分析
aggregate = {
    'version': '1.0',
    'op_name': '${OP_NAME}',
    'total_variants': len(traces),
    'variants': [],
    'skill_frequency': {},
    'skill_avg_duration': {},
    'skill_success_rate': {},
    'correlation_analysis': {
        'best_variant': None,
        'best_speedup': 0,
        'best_variant_skills': [],
        'worst_variant': None,
        'worst_speedup': float('inf'),
        'worst_variant_skills': []
    }
}

for t in traces:
    variant_info = {
        'variant_id': t.get('variant_id', 'unknown'),
        'total_duration_s': t.get('total_duration_s', 0),
        'speedup': t.get('final_result', {}).get('speedup', 0),
        'precision_passed': t.get('final_result', {}).get('precision_passed', False),
        'skills_called': [s['skill_name'] for s in t.get('skills', [])],
        'failed_skills': [s['skill_name'] for s in t.get('skills', []) if s.get('status') == 'failed'],
        'strategies': []
    }
    # 提取策略信息
    for s in t.get('skills', []):
        if s.get('metadata', {}).get('strategies_applied'):
            variant_info['strategies'] = s['metadata']['strategies_applied']
    aggregate['variants'].append(variant_info)

    # 统计技能频率和时长
    for s in t.get('skills', []):
        name = s['skill_name']
        aggregate['skill_frequency'][name] = aggregate['skill_frequency'].get(name, 0) + 1
        if name not in aggregate['skill_avg_duration']:
            aggregate['skill_avg_duration'][name] = []
        if s.get('duration_s'):
            aggregate['skill_avg_duration'][name].append(s['duration_s'])
        if name not in aggregate['skill_success_rate']:
            aggregate['skill_success_rate'][name] = {'success': 0, 'total': 0}
        aggregate['skill_success_rate'][name]['total'] += 1
        if s.get('status') == 'success':
            aggregate['skill_success_rate'][name]['success'] += 1

    # 找最佳/最差变体
    speedup = variant_info['speedup'] or 0
    if speedup > aggregate['correlation_analysis']['best_speedup']:
        aggregate['correlation_analysis']['best_speedup'] = speedup
        aggregate['correlation_analysis']['best_variant'] = variant_info['variant_id']
        aggregate['correlation_analysis']['best_variant_skills'] = variant_info['skills_called']
    if 0 < speedup < aggregate['correlation_analysis']['worst_speedup']:
        aggregate['correlation_analysis']['worst_speedup'] = speedup
        aggregate['correlation_analysis']['worst_variant'] = variant_info['variant_id']
        aggregate['correlation_analysis']['worst_variant_skills'] = variant_info['skills_called']

# 计算平均时长
for name in aggregate['skill_avg_duration']:
    durations = aggregate['skill_avg_duration'][name]
    aggregate['skill_avg_duration'][name] = round(sum(durations) / len(durations), 1) if durations else 0

# 计算成功率
for name in aggregate['skill_success_rate']:
    info = aggregate['skill_success_rate'][name]
    info['rate'] = round(info['success'] / info['total'], 2) if info['total'] > 0 else 0

output_path = os.path.join(evo_dir, 'skill_trace_aggregate.json')
with open(output_path, 'w') as f:
    json.dump(aggregate, f, indent=2, ensure_ascii=False)

print(f'TRACE-AGGREGATE: saved to {output_path}')
print(f'  Variants: {len(traces)}')
print(f'  Best: {aggregate[\"correlation_analysis\"][\"best_variant\"]} ({aggregate[\"correlation_analysis\"][\"best_speedup\"]}x)')
print(f'  Skill frequency: {dict(sorted(aggregate[\"skill_frequency\"].items(), key=lambda x: -x[1]))}')
"
```

