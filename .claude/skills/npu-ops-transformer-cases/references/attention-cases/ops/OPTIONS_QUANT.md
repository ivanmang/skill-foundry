# Quantization & dtype variants

| dtype | A2A3 (910B) | A5 (950) | Typical ops |
|-------|-------------|----------|-------------|
| float32 | ✅ | ✅ | FA reference |
| float16 | ✅ | ✅ | FA training |
| bfloat16 | ✅ | ✅ | FA / FIA |
| int8 | ✅ | ✅ | FIA decode, lightning indexer |
| float8_e4m3fn | ❌ | ✅ | FIA V5+ |
| hifloat8 | ❌ | ✅ | FIA V9 |
| int4 / float4_e2m1 | ❌ | ✅ | FIA V5+ inference |

| Quant mode | Granularity | Ops |
|------------|-------------|-----|
| Per-tensor INT8 | whole tensor | FIA, lightning |
| Per-channel INT8 | per channel | FA score, MLA |
| FP8 E4M3FN | per tensor | FIA (A5) |
| HIFLOAT8 | Huawei FP8 | FIA (A5) |
| INT4/FP4 | per tensor | FIA V5+ infer (A5) |

**Compute variant:** dequant → matmul in wider type → requant → downstream softmax/PV.
