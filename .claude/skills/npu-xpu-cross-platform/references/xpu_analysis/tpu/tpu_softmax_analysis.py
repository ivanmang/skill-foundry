# TPU v5e Softmax Compilation Analysis
# Run this in Google Colab with TPU v5e runtime
# Runtime > Change runtime type > TPU v5e

import os

# Set XLA flags to dump all HLO passes
os.environ['XLA_FLAGS'] = (
    '--xla_dump_to=/tmp/xla_dump '
    '--xla_dump_hlo_as_text '
    '--xla_dump_hlo_pass_re=.* '  # Dump after every pass
    '--xla_dump_hlo_as_proto '
)

import jax
import jax.numpy as jnp
from jax import jit
import numpy as np

print(f"JAX version: {jax.__version__}")
print(f"Devices: {jax.devices()}")

# ============================================================
# Test 1: PTO-style staged softmax (separate functions)
# ============================================================

def stage1_rowmax(x):
    """Stage 1: Compute row max"""
    return jnp.max(x, axis=-1, keepdims=True)

def stage2_sub_exp(x, row_max):
    """Stage 2: Subtract max and exp"""
    return jnp.exp(x - row_max)

def stage3_rowsum(exp_x):
    """Stage 3: Compute row sum"""
    return jnp.sum(exp_x, axis=-1, keepdims=True)

def stage4_div(exp_x, row_sum):
    """Stage 4: Divide by sum"""
    return exp_x / row_sum

@jit
def softmax_staged(x):
    """PTO-style: 4 separate whole-tile stages"""
    row_max = stage1_rowmax(x)
    exp_x = stage2_sub_exp(x, row_max)
    row_sum = stage3_rowsum(exp_x)
    return stage4_div(exp_x, row_sum)

# ============================================================
# Test 2: JAX native softmax (for comparison)
# ============================================================

@jit
def softmax_native(x):
    """Native JAX softmax"""
    return jax.nn.softmax(x, axis=-1)

# ============================================================
# Test 3: Fixed size matching TPU tile (8 x 1024)
# TPU v5e MXU: 128x128 systolic, but vector ALU handles larger
# ============================================================

ROWS = 8
COLS = 1024  # Matches TPU vector register width

@jit
def softmax_fixed_staged(x):
    """Fixed 8x1024 tile - matches TPU register size"""
    # Force static shape
    assert x.shape == (ROWS, COLS)
    row_max = jnp.max(x, axis=-1, keepdims=True)
    exp_x = jnp.exp(x - row_max)
    row_sum = jnp.sum(exp_x, axis=-1, keepdims=True)
    return exp_x / row_sum

# ============================================================
# Run and dump HLO
# ============================================================

# Create test data
key = jax.random.PRNGKey(42)
x_small = jax.random.normal(key, (8, 1024))
x_large = jax.random.normal(key, (64, 4096))

print("\n" + "="*60)
print("Test 1: PTO-style staged softmax (8x1024)")
print("="*60)

# Lower to HLO (without running)
lowered = jax.jit(softmax_staged).lower(x_small)
print("\n--- Input HLO (StableHLO) ---")
print(lowered.as_text()[:2000])

# Compile and get optimized HLO
compiled = lowered.compile()
print("\n--- Compiled HLO info ---")
print(f"Cost analysis: {compiled.cost_analysis()}")

# Run to trigger compilation
result = softmax_staged(x_small)
print(f"\nResult shape: {result.shape}")
print(f"Result sum (should be 8.0): {jnp.sum(result)}")

print("\n" + "="*60)
print("Test 2: Native softmax (for comparison)")
print("="*60)

lowered_native = jax.jit(softmax_native).lower(x_small)
print("\n--- Native softmax HLO ---")
print(lowered_native.as_text()[:1500])

print("\n" + "="*60)
print("Test 3: Larger tile (64x4096) - check tiling behavior")
print("="*60)

@jit
def softmax_large(x):
    row_max = jnp.max(x, axis=-1, keepdims=True)
    exp_x = jnp.exp(x - row_max)
    row_sum = jnp.sum(exp_x, axis=-1, keepdims=True)
    return exp_x / row_sum

lowered_large = jax.jit(softmax_large).lower(x_large)
print("\n--- Large softmax HLO ---")
print(lowered_large.as_text()[:2000])

result_large = softmax_large(x_large)
print(f"\nLarge result shape: {result_large.shape}")

# ============================================================
# List dumped HLO files
# ============================================================
print("\n" + "="*60)
print("Dumped HLO files (check for fusion passes)")
print("="*60)

import subprocess
result = subprocess.run(['ls', '-la', '/tmp/xla_dump/'], capture_output=True, text=True)
print(result.stdout[:3000] if result.stdout else "No dump directory found")

# Show fusion-related passes
print("\n--- Key passes to look for ---")
key_passes = [
    "fusion",
    "reduce-window-rewriter", 
    "algebraic-simplifier",
    "layout-assignment",
    "memory-space-assignment",
    "schedule",
]
for pass_name in key_passes:
    print(f"  - *{pass_name}*")
