### TRACE-INIT: 初始化 trace 文件

在任务开始时（cake 阶段 0 / cake-evo 步骤 3 / cake-partial 前置阶段）创建 `skill_trace.json`：

```bash
TRACE_FILE="{output_dir}/skill_trace.json"
cat > ${TRACE_FILE} << 'TRACE_EOF'
{
  "version": "1.0",
  "op_name": "{op_name}",
  "mode": "{mode}",
  "agent_id": "{agent_id}",
  "variant_id": "{variant_id}",
  "started_at": "{timestamp_iso}",
  "completed_at": null,
  "total_duration_s": null,
  "skills": [],
  "final_result": null,
  "skill_impact_summary": null
}
TRACE_EOF
```

其中:
- `mode`: `"cake"` / `"cake-evo"` / `"cake-partial"`
- `agent_id`: agent 名称（如 `"cake-evo"`）
- `variant_id`: 变体标识（cake-partial 用 `"round_1/parallel_0"`，其余为 `"main"`）

