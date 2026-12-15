## 输出展示

### cake-evo 步骤 5 最终结果中的 Skill Trace 摘要

在最终结果展示中追加：

```
Skill 调用追踪:
  总技能调用: {total_skills_called}
  总耗时: {total_duration_s}s
  失败技能: {failed_skills}
  重试技能: {retried_skills}

  各技能平均耗时:
    op-desc-generation:     {avg_duration}s
    reference-generation:   {avg_duration}s
    dsl-lowering:           {avg_duration}s (成功率: {success_rate}%)
    ascendc-evaluation:     {avg_duration}s

  最佳变体 ({best_variant}, {best_speedup}x) 使用的技能:
    {skills_list}
    策略: {strategies_list}

  最差变体 ({worst_variant}, {worst_speedup}x) 差异:
    {diff_skills}

  详细数据: {evo_dir}/skill_trace_aggregate.json
```

### cake 阶段 11 总结中的 Skill Trace 摘要

```
Skill 调用追踪:
  总技能调用: {total_skills_called}
  总耗时: {total_duration_s}s
  关键路径: {critical_path}
  失败技能: {failed_skills}
  调试技能: {debug_skills_used}
  详细数据: output/{op_name}/skill_trace.json
```
