# Skill trace — file location and schema

## 文件位置

`skill_trace.json` 保存在任务输出目录下：
- **cake 模式**: `output/{op_name}/skill_trace.json`
- **cake-evo 模式**: `output/{op_name}_evo_{timestamp}/skill_trace.json`
- **cake-partial 模式**: `output/{op_name}_evo_{timestamp}/round_{r}/parallel_{p}/skill_trace.json`

## 数据结构

```json
{
  "version": "1.0",
  "op_name": "FastGELU",
  "mode": "cake | cake-evo | cake-partial",
  "agent_id": "cake-evo",
  "variant_id": "round_1/parallel_0",
  "started_at": "2026-03-31T10:00:00Z",
  "completed_at": "2026-03-31T10:30:00Z",
  "total_duration_s": 1800,
  "skills": [
    {
      "skill_name": "op-desc-generation",
      "stage": "stage_1",
      "started_at": "2026-03-31T10:00:00Z",
      "completed_at": "2026-03-31T10:02:30Z",
      "duration_s": 150,
      "status": "success",
      "retry_count": 0,
      "input_summary": "op_name=FastGELU, description='Compute x * sigmoid(1.702 * x)'",
      "output_summary": "Generated FastGELU_op_desc.json with 5 test cases",
      "output_files": ["FastGELU_op_desc.json"],
      "error_message": null
    },
    {
      "skill_name": "dsl-lowering",
      "stage": "stage_7",
      "started_at": "2026-03-31T10:10:00Z",
      "completed_at": "2026-03-31T10:18:00Z",
      "duration_s": 480,
      "status": "success",
      "retry_count": 1,
      "input_summary": "DSL file: FastGELU_dsl.py, strategies: [perf_01, perf_02, acc_01]",
      "output_summary": "Generated AscendC kernel, compiled successfully after 1 retry",
      "output_files": ["FastGELUCustom/op_kernel/FastGELU_custom.cpp"],
      "error_message": null,
      "metadata": {
        "strategies_applied": ["perf_01_double_buffer", "perf_02_adaptive_tiling", "acc_01_fp32_intermediate"],
        "compilation_attempts": 2
      }
    }
  ],
  "final_result": {
    "compilation_success": true,
    "precision_passed": true,
    "speedup": 2.3,
    "base_time_ms": 1.42,
    "gen_time_ms": 0.62
  },
  "skill_impact_summary": {
    "total_skills_called": 8,
    "total_duration_s": 1200,
    "failed_skills": [],
    "retried_skills": ["dsl-lowering"],
    "critical_path": ["op-desc-generation", "reference-generation", "functional-conversion", "ascend-call-generation", "dsl-baseline-generation", "dsl-lowering", "cake-code-review", "ascendc-evaluation"],
    "optimization_skills": ["code-performance-advisor", "dsl-optimization"],
    "debug_skills_used": ["ascendc-op-debug"]
  }
}
```

