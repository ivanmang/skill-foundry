# TPU dependent-add forwarding microbenchmark (offline compile)

This guide reproduces a 64-deep read-after-write (RAW) vector-add chain with JAX/libtpu's compile-only TPU topology API, emits XLA HLO and TPU LLO dumps, and distinguishes:

- **Forwarded issue interval:** distance between dependent `vadd.f32` instructions in final scheduled bundles.
- **Compiler-modeled result/dependency latency:** distance represented by adjacent `Length to end` values in the critical-path dump.

The experiment does not require access to TPU hardware. It was reproduced independently for:

```text
v4:2x2x1
v5e:2x2
v5p:2x2x1
v6e:2x2
tpu7x:2x2x1
```

## Result summary

With JAX/jaxlib `0.12.0.1` and libtpu `0.0.50.1`, all five targets compile one fusion containing 64 dependent `vadd.f32` instructions.

| Topology | Internal target | `estimated_cycles` for whole fusion | Final-bundle deltas | Longest settled `+1` run | Critical-path add delta |
|---|---|---:|---|---:|---:|
| `v4:2x2x1` | `TPU_VERSION_PUFFERFISH` | 1274 | 48 x `+1`, 15 x `+2` | 49 adds | 2 cycles |
| `v5e:2x2` | `TPU_VERSION_VIPERFISH`, `lite` | 2381 | 57 x `+1`, 6 x `+2` | 58 adds | 2 cycles |
| `v5p:2x2x1` | `TPU_VERSION_VIPERFISH` | 2534 | 57 x `+1`, 6 x `+2` | 58 adds | 2 cycles |
| `v6e:2x2` | `TPU_VERSION_GHOSTLITE` | 2420 | 57 x `+1`, 6 x `+2` | 58 adds | 2 cycles |
| `tpu7x:2x2x1` | `TPU_VERSION_6acc60406` | 2451 | 57 x `+1`, 6 x `+2` | 58 adds | 2 cycles |

**Conclusion:** each requested target reaches a **1-cycle forwarded dependent issue interval** in the settled tail, while the critical-path model assigns **2 cycles** to every add dependency. There is no observed architecture change in this specific forwarding behavior.

That statement needs two qualifications:

1. It is not literally true that every adjacent pair is one bundle apart. Operand-load/resource scheduling creates `+2` gaps in the prologue; v4 has more such gaps than the other targets.
2. This is compile-only evidence for `vadd.f32`, shape `f32[8,128]`, and these compiler versions. It does not prove that all instructions, end-to-end hardware latency, or future compiler versions are unchanged.

## 1. Create the Python environment

Python 3.11 or newer is required by the tested libtpu wheel. Python 3.12 was used here.

### Recommended: uv

Install `uv` if it is not already available:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
export PATH="$HOME/.local/bin:$PATH"
uv --version
```

Create a persistent environment and install the exact tested packages:

```bash
mkdir -p ~/tpu-add-ubm
cd ~/tpu-add-ubm
uv venv --python 3.12 .venv
source .venv/bin/activate
uv pip install 'jax==0.12.0.1' 'libtpu==0.0.50.1'
```

Verify the resolved versions:

```bash
python - <<'PY'
import jax
import jaxlib
import libtpu

print("jax:", jax.__version__)
print("jaxlib:", jaxlib.__version__)
print("libtpu:", libtpu.__file__)
PY
```

Expected version lines:

```text
jax: 0.12.0.1
jaxlib: 0.12.0.1
```

For a disposable environment, the equivalent command is:

```bash
uv run \
  --with 'jax==0.12.0.1' \
  --with 'libtpu==0.0.50.1' \
  python tpu_add_chain.py 'v5e:2x2'
```

After packages have been cached, add `--offline` to reproduce without network access.

### Plain pip alternative

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install 'jax==0.12.0.1' 'libtpu==0.0.50.1'
```

Do not install an arbitrary latest set when comparing results. Compiler scheduling and dump names can change between JAX/libtpu releases.

## 2. Write the dependent-add benchmark

Create `tpu_add_chain.py`:

```python
import os
import re
import sys
from pathlib import Path

if len(sys.argv) != 2:
    raise SystemExit(f"usage: {sys.argv[0]} <topology>")

topology = sys.argv[1]
slug = topology.replace(":", "_").replace("x", "_")
root = Path("/tmp/tpu_add_chain_validation") / slug
(root / "hlo").mkdir(parents=True, exist_ok=True)
(root / "llo").mkdir(parents=True, exist_ok=True)

# These variables must be set before importing JAX/libtpu.
os.environ["XLA_FLAGS"] = (
    f"--xla_dump_hlo_as_text "
    f"--xla_dump_to={root / 'hlo'} "
    "--xla_dump_hlo_pass_re=.*"
)
os.environ["LIBTPU_INIT_ARGS"] = (
    f"--xla_jf_dump_to={root / 'llo'} "
    "--xla_jf_dump_hlo_text=true "
    "--xla_jf_dump_llo_text=true "
    "--xla_jf_dump_llo_html=false "
    "--xla_jf_dump_llo_static_gaps=true "
    "--xla_jf_emit_annotations=true "
    "--xla_jf_debug_level=2"
)

import numpy as np
import jax
import jax.numpy as jnp
from jax.experimental import topologies
from jax.sharding import Mesh, NamedSharding, PartitionSpec as P

print(f"jax={jax.__version__} topology={topology}")
topo = topologies.get_topology_desc(
    platform="tpu", topology_name=topology
)
print("compile-only devices:", len(topo.devices))
print("platform version:", topo.devices[0].client.platform_version)

# Compile one device from the synthetic topology.
mesh = Mesh(np.array(topo.devices[:1]), ("x",))
sharding = NamedSharding(mesh, P())
spec = jax.ShapeDtypeStruct(
    (8, 128), jnp.float32, sharding=sharding
)

# True RAW chain:
# z0 = x + y0
# z1 = z0 + y1
# ...
# z63 = z62 + y63
#
# Returning only the last value keeps every preceding add live. Distinct y inputs
# prevent constant folding. Do not put an optimization barrier after every add:
# that splits the chain into separate computations and invalidates this test.
def chain(x, *ys):
    for y in ys:
        x = x + y
    return x

compiled = jax.jit(chain).lower(spec, *([spec] * 64)).compile()
text = compiled.as_text()
(root / "compiled_hlo.txt").write_text(text)

estimated = [
    int(x)
    for x in re.findall(r'"estimated_cycles":"(\d+)"', text)
]
print("cost analysis:", compiled.cost_analysis())
print("estimated_cycles:", estimated)
print("HLO files:", len(list((root / "hlo").glob("*"))))
print("LLO files:", len(list((root / "llo").glob("*"))))
print("output:", root)
```

Why this is a valid dependency test:

- Every add consumes the previous add's result.
- All 64 `y` operands are separate inputs.
- The final result depends on every add, so dead-code elimination cannot remove an intermediate operation.
- The compiler retains one fusion containing 64 `vadd.f32` instructions.

Avoid `lax.optimization_barrier(x + y)` inside the loop. In the tested build, that creates separate add computations/final-bundle files and no longer measures intra-fusion forwarding.

## 3. Compile each TPU target offline

With the persistent environment activated:

```bash
rm -rf /tmp/tpu_add_chain_validation
for topo in \
  'v4:2x2x1' \
  'v5e:2x2' \
  'v5p:2x2x1' \
  'v6e:2x2' \
  'tpu7x:2x2x1'
do
  echo "===== $topo ====="
  python tpu_add_chain.py "$topo" 2>&1 | tee "${topo//[:x]/_}.log"
done
```

Or use disposable uv environments:

```bash
rm -rf /tmp/tpu_add_chain_validation
for topo in \
  'v4:2x2x1' \
  'v5e:2x2' \
  'v5p:2x2x1' \
  'v6e:2x2' \
  'tpu7x:2x2x1'
do
  echo "===== $topo ====="
  uv run --offline \
    --with 'jax==0.12.0.1' \
    --with 'libtpu==0.0.50.1' \
    python tpu_add_chain.py "$topo" \
    2>&1 | tee "${topo//[:x]/_}.log"
done
```

Compile targets sequentially. Separate libtpu processes started concurrently can contend on `/tmp/libtpu_lockfile`.

On a non-TPU host, libtpu may print warnings about missing TPU worker hostnames and JAX may say its default execution backend falls back to CPU. These warnings do not invalidate compile-only topology generation. Confirm the TPU target using the generated `*.target_arguments.txt` file as shown below.

## 4. Locate final bundles (the disassembly-like schedule)

Set the output directory for one target. The script replaces both `:` and `x` with `_`:

```bash
OUT=/tmp/tpu_add_chain_validation/v5e_2_2
```

Find the final-bundle file containing all 64 vector adds:

```bash
FINAL=$(
  for f in "$OUT"/llo/*final_bundles.txt; do
    count=$(grep -c 'vadd\.f32' "$f" || true)
    [ "$count" -eq 64 ] && { echo "$f"; break; }
  done
)
printf 'FINAL=%s\n' "$FINAL"
grep 'vadd\.f32' "$FINAL"
```

Representative v5e output:

```text
0x317: ... %v948 = vadd.f32 %v882, %v881 ...
0x319: ... %v952 = vadd.f32 %v948, %v883 ...
...
0x323: ... %v972 = vadd.f32 %v968, %v888 ...
0x324: ... %v976 = vadd.f32 %v972, %v889 ...
0x325: ... %v980 = vadd.f32 %v976, %v890 ...
...
0x35c: ... %v1200 = vadd.f32 %v1196, %v945
```

The first source of each add after the first is the destination of the preceding add, proving this is the intended RAW chain in final LLO.

Count instructions and address deltas:

```bash
python - "$FINAL" <<'PY'
import collections
import re
import sys

lines = [line for line in open(sys.argv[1]) if "vadd.f32" in line]
addr = [
    int(re.search(r"^\s*0x([0-9a-fA-F]+)\s*:", line).group(1), 16)
    for line in lines
]
delta = [b - a for a, b in zip(addr, addr[1:])]

# Longest run of adds whose adjacent bundle deltas are +1.
longest = current = 1
for d in delta:
    current = current + 1 if d == 1 else 1
    longest = max(longest, current)

print("adds:", len(addr))
print("range:", hex(addr[0]), "..", hex(addr[-1]))
print("address-delta histogram:", collections.Counter(delta))
print("longest consecutive +1 run (adds):", longest)
PY
```

Interpret an address delta of `+1` as one scheduled bundle/cycle between issue positions. The settled tail, rather than the load-heavy prologue, exposes the forwarding throughput.

## 5. Extract the critical-path latency model

Find the critical-path dump containing all 64 adds:

```bash
CRIT=$(
  for f in "$OUT"/llo/*critical-path.txt; do
    count=$(grep -c 'vadd\.f32' "$f" || true)
    [ "$count" -eq 64 ] && { echo "$f"; break; }
  done
)
printf 'CRIT=%s\n' "$CRIT"
grep 'Length to end:.*vadd\.f32' "$CRIT"
```

All five targets produce this pattern:

```text
Length to end: 129, ... vadd.f32 ...
Length to end: 127, ... vadd.f32 ...
Length to end: 125, ... vadd.f32 ...
Length to end: 123, ... vadd.f32 ...
...
Length to end:   7, ... vadd.f32 ...
Length to end:   5, ... vadd.f32 ...
Length to end:   3, ... vadd.f32 ...
```

Every adjacent value decreases by 2. This is the compiler's 2-cycle dependency/result-latency model for the add chain.

Verify that mechanically:

```bash
python - "$CRIT" <<'PY'
import collections
import re
import sys

values = []
for line in open(sys.argv[1]):
    if "vadd.f32" not in line:
        continue
    match = re.search(r"Length to end:\s*(\d+)", line)
    if match:
        values.append(int(match.group(1)))

print("adds:", len(values))
print("values:", values)
print("latency-delta histogram:", collections.Counter(
    a - b for a, b in zip(values, values[1:])
))
PY
```

Expected histogram:

```text
Counter({2: 63})
```

## 6. Verify target metadata and schedule output

Confirm that each run compiled for the requested TPU architecture:

```bash
grep -E 'version:|variant:|chips_per_host_bounds|^[[:space:]]+[xyz]:' \
  "$OUT"/hlo/*.target_arguments.txt
```

Useful generated files are:

- `hlo/*.before_optimizations.txt`: source-side HLO before optimization.
- `hlo/*.after_optimizations.txt`: optimized/fused HLO.
- `hlo/*.target_arguments.txt`: internal TPU target and topology.
- `llo/*final_bundles.txt`: final scheduled bundles; use this as the disassembly-like issue schedule.
- `llo/*schedule-analysis_final_bundles.txt`: final bundle schedule analysis.
- `llo/*critical-path.txt`: dependency graph and `Length to end` values.
- `llo/*static_gap_analysis_final_bundles.txt`: final static-gap analysis.
- `compiled_hlo.txt`: compiled HLO text and backend-config estimates.

To inspect the schedule-analysis file for the same fusion, strip both the numeric pass suffix and the final-bundle suffix:

```bash
base=$(printf '%s\n' "$FINAL" \
  | sed -E 's/-[0-9]+-final_bundles\.txt$//')
SCHEDULE=$(find "$(dirname "$FINAL")" -maxdepth 1 -type f \
  -name "$(basename "$base")-*-schedule-analysis_final_bundles.txt" \
  | head -1)
printf 'SCHEDULE=%s\n' "$SCHEDULE"
cat "$SCHEDULE"
```

File-number suffixes are compiler-version dependent. Locate files by content instead of hard-coding numbers such as `-71`.

## 7. Reproduced per-architecture evidence

The exact files from the verified run were:

| Topology | Final bundle file | Add address range | Settled one-cycle range | Critical-path file |
|---|---|---|---|---|
| `v4:2x2x1` | `1793440845326355390-add_add_fusion-71-final_bundles.txt` | `0x483..0x4d1` | 49 adds, `0x4a1..0x4d1` | `1793440845326355390-add_add_fusion-20-critical-path.txt` |
| `v5e:2x2` | `1793440848517579694-add_add_fusion-71-final_bundles.txt` | `0x317..0x35c` | 58 adds, `0x323..0x35c` | `1793440848517579694-add_add_fusion-20-critical-path.txt` |
| `v5p:2x2x1` | `1793440853948246465-add_add_fusion-71-final_bundles.txt` | `0x3c4..0x409` | 58 adds, `0x3d0..0x409` | `1793440853948246465-add_add_fusion-20-critical-path.txt` |
| `v6e:2x2` | `1793440857841547934-add_add_fusion-71-final_bundles.txt` | `0x2b9..0x2fe` | 58 adds, `0x2c5..0x2fe` | `1793440857841547934-add_add_fusion-20-critical-path.txt` |
| `tpu7x:2x2x1` | `1793440862205205169-add_add_fusion-70-final_bundles.txt` | `0x3bd..0x402` | 58 adds, `0x3c9..0x402` | `1793440862205205169-add_add_fusion-19-critical-path.txt` |

The complete reproduced artifacts are under `/tmp/tpu_arch_validation/<target>/n64/{hlo,llo}` on the validation host. Those temporary paths are evidence from this run, not required paths for future users of this guide.

## 8. Why issue interval and latency differ

The critical path says that an ordinary producer-to-consumer add dependency contributes 2 cycles. The final schedule nevertheless places dependent adds in consecutive bundles after the prologue.

These observations are compatible:

- **Result/dependency latency = 2 cycles:** ordinary architectural/compiler-model availability of the result.
- **Forwarded issue interval = 1 cycle:** a bypass/forwarding path lets the next vector add consume the producer's result before ordinary writeback/availability.

Therefore a long RAW chain can sustain one dependent add issue per cycle after startup even though each operation is modeled with a two-cycle result latency.

The early `+2` bundle gaps are caused by operand readiness and resource scheduling in the fusion prologue. They do not define the settled forwarding interval. v4's longer prologue is a visible architectural/compiler scheduling difference, even though its tail reaches the same one-cycle forwarded interval.

## Final answer

For this reproducible microbenchmark and toolchain:

- `v4`, `v5e`, `v5p`, `v6e`, and `tpu7x` all reach a **1-cycle forwarded dependent `vadd.f32` issue interval**.
- All five have a **2-cycle compiler-modeled add dependency/result latency**.
- There is **no observed change in the settled forwarding interval** across these five targets.
- There **are** prologue scheduling differences, especially on v4, so “every add pair is one cycle apart” would be inaccurate.
