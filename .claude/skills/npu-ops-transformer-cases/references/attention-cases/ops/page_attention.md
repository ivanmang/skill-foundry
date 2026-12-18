# PageAttention ops (`gather_pa_kv_cache`, `scatter_pa_kv_cache`)

| Field | Value |
|-------|-------|
| **layout_kind** | **`page_attention`** |
| **logical layout** | `PA_BSND` — `(B, S, N, D)` plus block metadata |
| **Source** | `attention/gather_pa_kv_cache/`, `scatter_pa_kv_cache/` |

## What these ops compute

**KV cache memory management** for paged inference — not full attention.

| Op | Compute |
|----|---------|
| **gather_pa_kv_cache** | Read K/V from **paged** physical cache into contiguous tensors for attention (FIA) |
| **scatter_pa_kv_cache** | Write new K/V token(s) into paged cache blocks |

### PageAttention model (conceptual)

- Logical sequence positions map to **(block_id, offset)** via block table.  
- Physical cache: `[num_blocks, block_size, N, D]` or vendor-specific layout.  

## Options / tensors (confirm in op_host)

| Tensor / attr | Role |
|---------------|------|
| block_table | Per-batch mapping logical pos → physical block |
| cache_lens / slot_mapping | Valid lengths per sequence |
| K_cache, V_cache | Paged GM buffers |

## Compute variants

| variant_id | Op | Description |
|------------|-----|-------------|
| PA-V001 | gather | Decode B=2 S=1 smoke |
| PA-V002 | scatter | Decode B=2 S=1 smoke |
| PA-V003 | gather | B=128 production decode |
| PA-V004 | pair | T3 gather + scatter same shape |

## Semantic golden steps (gather)

1. `step_resolve_block_indices` from block_table  
2. `step_copy_cache_blocks` → contiguous K_gathered, V_gathered  

## Semantic golden steps (scatter)

1. `step_locate_write_slot` for new token  
2. `step_write_kv_block`  

## Relation to FIA

FIA with `layout=PA_BSND` + `useCacheDecode` typically assumes PA cache already populated — use gather/scatter cases to test cache IO separately.

## cases.yaml

`gather_pa_*`, `scatter_pa_*`, T3 `pa_regr_*`  
