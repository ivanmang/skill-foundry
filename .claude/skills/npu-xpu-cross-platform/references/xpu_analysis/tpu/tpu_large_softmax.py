#!/usr/bin/env python3
"""
TPU Tiling & Scheduling Analysis - Large tensor to see tiling splits

This script runs a softmax on a large tensor (128x8192) to see:
1. Where tiling happens (HLO passes)
2. Where scheduling/loop ordering happens (LLO or late HLO)

Run on TPU VM with:
  XLA_FLAGS="--xla_dump_to=/tmp/tpu_large_dump --xla_dump_hlo_as_text --xla_dump_hlo_pass_re=.*" python tpu_large_softmax.py
"""

import os
import jax
import jax.numpy as jnp

def softmax_staged(x):
    """Softmax with explicit stages"""
    row_max = jnp.max(x, axis=-1, keepdims=True)
    x_shifted = x - row_max
    exp_x = jnp.exp(x_shifted)
    row_sum = jnp.sum(exp_x, axis=-1, keepdims=True)
    return exp_x / row_sum

def main():
    print("JAX devices:", jax.devices())
    print("JAX default backend:", jax.default_backend())
    
    # Large tensor: 128 rows x 8192 cols
    # This should require tiling since 128*8192*4 = 4MB >> VMEM
    key = jax.random.PRNGKey(0)
    x = jax.random.normal(key, (128, 8192), dtype=jnp.float32)
    
    softmax_jit = jax.jit(softmax_staged)
    
    # Compile and run
    result = softmax_jit(x)
    result.block_until_ready()
    
    print(f"\nInput shape: {x.shape}")
    print(f"Input size: {x.nbytes / 1024:.1f} KB")
    print(f"Output shape: {result.shape}")
    print(f"Output sum (should be ~128.0): {jnp.sum(result):.4f}")
    
    # Get HLO
    lowered = softmax_jit.lower(x)
    compiled = lowered.compile()
    
    print("\n" + "="*60)
    print("Compiled HLO (excerpt):")
    print("="*60)
    hlo_text = compiled.as_text()
    
    # Print first 3000 chars to see structure
    print(hlo_text[:3000])
    
    print(f"\n\nFull HLO length: {len(hlo_text)} chars")
    print(f"HLO dump written to: /tmp/tpu_large_dump/")

if __name__ == "__main__":
    main()
