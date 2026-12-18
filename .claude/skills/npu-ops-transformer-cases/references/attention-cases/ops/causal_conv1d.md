# Causal Conv1d (Mamba local branch)

| op_dir | Phase | layout_kind |
|--------|-------|-------------|
| `fused_causal_conv1d` | forward | op_specific |
| `inplace_fused_causal_conv1d` | forward | op_specific |
| `masked_causal_conv1d` | forward | op_specific |
| `masked_causal_conv1d_backward` | backward | op_specific |

**Source:** `~/projects/ops-transformer/attention/fused_causal_conv1d/`  
**Relation to Mamba:** depthwise causal conv + activation before SSM; **not** selective scan.

## Compute

Causal 1D convolution along sequence (kernel size e.g. 4 in Mamba2 experimental doc):

\[
y_t = \mathrm{SiLU}\bigl(\sum_{i=0}^{k-1} w_i \cdot x_{t-i} + b\bigr)
\]

## Compute variants

| variant_id | op | Note |
|------------|-----|------|
| CCV1-V001 | fused_causal_conv1d | Standard fused |
| CCV1-V002 | masked | Masked sequence |
| CCV1-V003 | inplace | In-place GM |

## Full Mamba2 stack

Use `experimental/mamba/mamba2_*` — see [ops-transformer-linear-recurrent.md](../../benchmarks/ops-transformer-linear-recurrent.md).

## cases.yaml

T0 smoke: `fcc1d_fwd_*` (when added).
