# Incremental attention update ops

| op_dir | layout_kind | Source |
|--------|-------------|--------|
| `attention_update` | standard_4d | `attention/attention_update/` |
| `ring_attention_update` | standard_4d (+ distributed) | `attention/ring_attention_update/` |

## `attention_update`

**Compute:** **Online KV / state update** after a partial attention step — fuses “write new KV + update running output” for incremental decoding (not full FA from scratch).

| Option | Role |
|--------|------|
| (TBD) | Cache slot, new K/V slice, prior O state |

**Variant:** single-step decode state machine.

## `ring_attention_update`

**Compute:** Same class as attention_update for **ring attention** (distributed sequence parallelism) — adds ring peer KV exchange semantics.

| variant_id | Description |
|------------|-------------|
| AUPD-V001 | B=2 S=1 |
| RING-V001 | B=2 S=64 |

## cases.yaml

`attn_upd_fwd_*`, `ring_attn_upd_fwd_*`  
