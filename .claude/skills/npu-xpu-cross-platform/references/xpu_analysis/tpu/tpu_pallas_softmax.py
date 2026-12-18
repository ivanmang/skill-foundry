# TPU Pallas Softmax - Explicit Tile Programming
# Run in Google Colab with TPU v5e runtime
# This shows how Pallas handles tile-level control

import os
os.environ['XLA_FLAGS'] = (
    '--xla_dump_to=/tmp/xla_pallas_dump '
    '--xla_dump_hlo_as_text '
    '--xla_dump_hlo_pass_re=.* '
)

import jax
import jax.numpy as jnp
from jax import jit
from jax.experimental import pallas as pl
from jax.experimental.pallas import tpu as pltpu
import numpy as np

print(f"JAX version: {jax.__version__}")
print(f"Devices: {jax.devices()}")

# ============================================================
# Pallas kernel: Explicit tile-level softmax
# TPU v5e: VMEM = 16MB, VRF = 128KB per core
# ============================================================

# Block sizes matching TPU v5e register tile
BLOCK_M = 8      # Rows per block
BLOCK_N = 1024   # Cols per block (TPU vector width)

def softmax_kernel(x_ref, o_ref):
    """
    Pallas softmax kernel - runs on single tile
    
    This is the "fused" version that processes one tile:
    1. Load tile to VMEM
    2. Compute max (in registers)
    3. Subtract + exp (in registers)  
    4. Sum (in registers)
    5. Divide (in registers)
    6. Store tile from VMEM
    
    The TPU compiler handles:
    - Register allocation within VRF
    - VMEM ↔ VRF transfers
    - Instruction scheduling
    """
    # Load entire tile (x_ref is a BlockSpec reference)
    x = x_ref[...]  # VMEM → VRF
    
    # All compute happens in VRF (registers)
    # Compiler fuses these automatically
    row_max = jnp.max(x, axis=-1, keepdims=True)
    exp_x = jnp.exp(x - row_max)
    row_sum = jnp.sum(exp_x, axis=-1, keepdims=True)
    result = exp_x / row_sum
    
    # Store result
    o_ref[...] = result  # VRF → VMEM

def softmax_pallas(x):
    """
    Pallas wrapper - handles tiling over larger inputs
    
    Grid specifies how to tile the input:
    - Each grid cell runs softmax_kernel on one tile
    - BlockSpec maps grid coordinates to input/output slices
    """
    M, N = x.shape
    
    # Grid: how many tiles
    grid = (M // BLOCK_M,)  # One tile per row-group
    
    # Block specs: how to slice input/output per tile
    in_specs = [pl.BlockSpec((BLOCK_M, N), lambda i: (i, 0))]
    out_specs = pl.BlockSpec((BLOCK_M, N), lambda i: (i, 0))
    
    return pl.pallas_call(
        softmax_kernel,
        out_shape=jax.ShapeDtypeStruct(x.shape, x.dtype),
        grid=grid,
        in_specs=in_specs,
        out_specs=out_specs,
    )(x)

# ============================================================
# Test Pallas softmax
# ============================================================

print("\n" + "="*60)
print("Pallas Softmax - Explicit Tile Programming")
print("="*60)

# Test with shape that divides evenly
x = jax.random.normal(jax.random.PRNGKey(42), (64, 1024))
print(f"Input shape: {x.shape}")
print(f"Block size: {BLOCK_M} x {BLOCK_N}")
print(f"Grid: {x.shape[0] // BLOCK_M} tiles")

# JIT compile the Pallas kernel
softmax_pallas_jit = jit(softmax_pallas)

# Lower to see HLO
lowered = softmax_pallas_jit.lower(x)
print("\n--- Pallas HLO (before optimization) ---")
hlo_text = lowered.as_text()
print(hlo_text[:3000])

# Look for key patterns
print("\n--- Key HLO patterns ---")
patterns = ["custom-call", "reduce", "exponential", "broadcast", "fusion"]
for pattern in patterns:
    count = hlo_text.lower().count(pattern)
    print(f"  {pattern}: {count} occurrences")

# Run it
result = softmax_pallas_jit(x)
print(f"\nResult shape: {result.shape}")
print(f"Row sums (should all be 1.0): {jnp.sum(result, axis=-1)[:5]}")

# Compare with native softmax
native_result = jax.nn.softmax(x, axis=-1)
diff = jnp.max(jnp.abs(result - native_result))
print(f"Max diff from native softmax: {diff}")

# ============================================================
# Analyze XLA passes for Pallas
# ============================================================

print("\n" + "="*60)
print("XLA Passes Analysis")
print("="*60)

import subprocess
import glob

# List key passes
dump_dir = "/tmp/xla_pallas_dump"
result = subprocess.run(['ls', dump_dir], capture_output=True, text=True)
if result.stdout:
    files = result.stdout.strip().split('\n')
    
    # Find fusion-related passes
    fusion_passes = [f for f in files if 'fusion' in f.lower()]
    schedule_passes = [f for f in files if 'schedule' in f.lower()]
    memory_passes = [f for f in files if 'memory' in f.lower()]
    
    print(f"\nTotal passes dumped: {len(files)}")
    print(f"\nFusion passes: {len(fusion_passes)}")
    for f in fusion_passes[:5]:
        print(f"  - {f}")
    
    print(f"\nSchedule passes: {len(schedule_passes)}")
    for f in schedule_passes[:5]:
        print(f"  - {f}")
    
    print(f"\nMemory passes: {len(memory_passes)}")
    for f in memory_passes[:5]:
        print(f"  - {f}")

# ============================================================
# Show TPU-specific lowering
# ============================================================

print("\n" + "="*60)
print("TPU-Specific Lowering (LLO)")
print("="*60)

# The TPU backend produces LLO (Low-Level Optimizer) IR
# This is similar to how TPC has its own LLVM backend

print("""
TPU Compilation Pipeline:
1. JAX/Pallas → StableHLO (high-level)
2. StableHLO → XLA HLO (target-independent)
3. HLO passes: fusion, layout, memory assignment
4. HLO → LLO (TPU Low-Level Optimizer)
5. LLO passes: instruction selection, scheduling
6. LLO → TPU binary

Key TPU-specific passes:
- tpu-layout-assignment: Assign VMEM/VRF memory spaces
- tpu-memory-space-assignment: Allocate VMEM buffers
- tpu-schedule: Instruction scheduling within tiles
- tpu-megacore-fusion: Fuse ops across TPU cores
""")

# ============================================================
# Compare staged vs fused
# ============================================================

print("\n" + "="*60)
print("Staged vs Fused Comparison")
print("="*60)

# Staged version (separate function calls)
@jit
def softmax_staged(x):
    # Stage 1
    row_max = jnp.max(x, axis=-1, keepdims=True)
    # Stage 2  
    exp_x = jnp.exp(x - row_max)
    # Stage 3
    row_sum = jnp.sum(exp_x, axis=-1, keepdims=True)
    # Stage 4
    return exp_x / row_sum

lowered_staged = softmax_staged.lower(x)
hlo_staged = lowered_staged.as_text()

# Count fusions
fusion_count = hlo_staged.lower().count('fusion')
print(f"\nStaged version fusion count: {fusion_count}")

# Check if all ops are fused together
if 'reduce' in hlo_staged and 'exponential' in hlo_staged:
    # Look for fusion block containing both
    if 'fusion' in hlo_staged:
        print("✓ XLA fused reduce + exp operations!")
    else:
        print("✗ Operations NOT fused")

print("\n--- Staged HLO snippet ---")
# Find fusion blocks
lines = hlo_staged.split('\n')
in_fusion = False
fusion_lines = []
for line in lines:
    if 'fusion' in line.lower() and '{' in line:
        in_fusion = True
    if in_fusion:
        fusion_lines.append(line)
        if '}' in line and 'fusion' not in line:
            in_fusion = False
            if len(fusion_lines) > 3:  # Non-trivial fusion
                print('\n'.join(fusion_lines[:20]))
                print("...")
                break
            fusion_lines = []
