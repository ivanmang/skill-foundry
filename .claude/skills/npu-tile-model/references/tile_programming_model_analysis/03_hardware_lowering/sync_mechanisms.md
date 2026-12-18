# Hardware Synchronization Mechanisms

Synchronization primitives for multi-pipeline DSAs: NPU flags, GPU barriers, buffer IDs.

---

## 1. Why Sync Matters for Tiles

Multi-pipeline architectures have **decoupled units**:
```
┌─────────┐    ┌─────────┐    ┌─────────┐
│  DMA /  │───▶│ Compute │───▶│  DMA /  │
│  Load   │    │  Unit   │    │  Store  │
└─────────┘    └─────────┘    └─────────┘
     │              │              │
     ▼              ▼              ▼
  Pipeline 0    Pipeline 1    Pipeline 2
```

**Problem:** Pipelines run independently — need explicit sync:
- Load must complete before compute reads data
- Compute must complete before store writes results
- Double-buffering needs producer-consumer sync

---

## 2. NPU Set/Wait Flag Pattern

### 2.1 Ascend/DaVinci Architecture

```
┌─────────────────────────────────────────────────────┐
│                    AI Core                          │
├─────────┬─────────┬─────────┬─────────┬─────────────┤
│  MTE    │  Cube   │ Vector  │  MTE    │  Scalar     │
│ (Load)  │  Unit   │  Unit   │(Store)  │  Unit       │
├─────────┴─────────┴─────────┴─────────┴─────────────┤
│              Event/Flag Registers                   │
│         FLAG[0..7] — 1-bit sync signals             │
└─────────────────────────────────────────────────────┘
```

### 2.2 Set/Wait Flag API

```cpp
// Ascend TBE/AscendC pattern
// Producer: Load data, then SET flag
__aicore__ void load_tile() {
    DataCopy(dst_ub, src_gm, size);
    SetFlag<PIPE_MTE2>(FLAG_0);  // Signal: load complete
}

// Consumer: WAIT for flag, then compute
__aicore__ void compute_tile() {
    WaitFlag<PIPE_MTE2>(FLAG_0);  // Block until load done
    Compute(dst_ub);
    SetFlag<PIPE_V>(FLAG_1);      // Signal: compute complete
}

// Store: WAIT for compute, then write
__aicore__ void store_tile() {
    WaitFlag<PIPE_V>(FLAG_1);     // Block until compute done
    DataCopy(dst_gm, src_ub, size);
}
```

### 2.3 Double Buffering with Flags

```cpp
// Ping-pong buffer pattern
constexpr int BUFFER_NUM = 2;
LocalTensor<float> buffers[BUFFER_NUM];

for (int i = 0; i < num_tiles; i++) {
    int buf_id = i % BUFFER_NUM;
    int prev_buf = (i - 1 + BUFFER_NUM) % BUFFER_NUM;
    
    // Wait for previous compute to finish with this buffer
    if (i >= BUFFER_NUM) {
        WaitFlag<PIPE_V>(buf_id);
    }
    
    // Start load into buffer
    DataCopy(buffers[buf_id], src_gm + i * tile_size, tile_size);
    SetFlag<PIPE_MTE2>(buf_id);
    
    // Wait for load, compute
    WaitFlag<PIPE_MTE2>(buf_id);
    Compute(buffers[buf_id]);
    SetFlag<PIPE_V>(buf_id);
}
```

---

## 3. GPU Synchronization

### 3.1 Hierarchy of Sync

```
┌─────────────────────────────────────────────────────────┐
│                     GPU Grid                            │
│  ┌─────────────────────────────────────────────────┐   │
│  │              Thread Block (CTA)                  │   │
│  │  ┌─────────┐ ┌─────────┐ ┌─────────┐            │   │
│  │  │  Warp   │ │  Warp   │ │  Warp   │            │   │
│  │  │ (32 th) │ │ (32 th) │ │ (32 th) │            │   │
│  │  └─────────┘ └─────────┘ └─────────┘            │   │
│  │       ↓           ↓           ↓                  │   │
│  │  __syncwarp()  (warp-level)                      │   │
│  │       ↓           ↓           ↓                  │   │
│  │  __syncthreads()  (block-level)                  │   │
│  └─────────────────────────────────────────────────┘   │
│                                                         │
│  cooperative_groups::grid_sync()  (grid-level)         │
└─────────────────────────────────────────────────────────┘
```

### 3.2 Memory Barriers (mbarrier) — Hopper+

```cuda
// Hopper async copy with mbarrier
#include <cuda/barrier>
using barrier = cuda::barrier<cuda::thread_scope_block>;

__global__ void kernel(float* gmem) {
    __shared__ float smem[1024];
    __shared__ barrier bar;
    
    if (threadIdx.x == 0) {
        init(&bar, blockDim.x);
    }
    __syncthreads();
    
    // Async copy with barrier tracking
    cuda::memcpy_async(
        smem + threadIdx.x,
        gmem + threadIdx.x,
        sizeof(float),
        bar  // Track completion
    );
    
    // Wait for all copies
    bar.arrive_and_wait();
    
    // Now safe to use smem
    float val = smem[threadIdx.x];
}
```

### 3.3 TMA (Tensor Memory Accelerator) Barriers

```cuda
// Hopper TMA with mbarrier
__global__ void tma_kernel() {
    __shared__ __align__(128) float smem[TILE_M][TILE_N];
    __shared__ barrier bar;
    
    if (threadIdx.x == 0) {
        // Initialize barrier with expected transaction count
        init(&bar, 1);  // 1 TMA transaction
        
        // Issue async TMA load
        cute::copy(tma_load, gmem_tensor, smem_tensor);
        
        // Arrive at barrier (TMA will arrive when done)
    }
    
    // All threads wait
    bar.arrive_and_wait();
    
    // Safe to read smem
}
```

### 3.4 Warp-Level Sync

```cuda
// __syncwarp() — all lanes sync
__device__ void warp_reduce(float* data) {
    float val = data[threadIdx.x % 32];
    
    for (int offset = 16; offset > 0; offset /= 2) {
        val += __shfl_down_sync(0xFFFFFFFF, val, offset);
        // Implicit sync in __shfl
    }
}

// Explicit mask for partial warp
__device__ void partial_warp_op() {
    unsigned mask = __ballot_sync(0xFFFFFFFF, threadIdx.x < 16);
    if (threadIdx.x < 16) {
        // Only first 16 threads
        __syncwarp(mask);
    }
}
```

---

## 4. Buffer ID / Slot Pattern

### 4.1 Concept

Instead of binary flags, use **buffer IDs** to track multiple in-flight tiles:

```
Buffer slots: [0] [1] [2] [3]
               │   │   │   │
Producer:     Fill Fill ─── ───
Consumer:     ─── ─── Use  Use

Producer writes to slot, sets "slot ready"
Consumer waits for slot, consumes, marks "slot free"
```

### 4.2 Implementation (Ring Buffer)

```cpp
// Multi-stage pipeline with buffer IDs
constexpr int NUM_STAGES = 4;

struct BufferSlot {
    LocalTensor<float> data;
    int state;  // 0=FREE, 1=LOADING, 2=READY, 3=COMPUTING
};

BufferSlot slots[NUM_STAGES];
int produce_idx = 0;
int consume_idx = 0;

// Producer (DMA)
void produce() {
    int slot = produce_idx % NUM_STAGES;
    
    // Wait for slot to be free
    while (slots[slot].state != FREE) { /* spin */ }
    
    slots[slot].state = LOADING;
    DataCopy(slots[slot].data, src_gm, size);
    SetFlag<PIPE_MTE2>(slot);  // HW flag per slot
    slots[slot].state = READY;
    
    produce_idx++;
}

// Consumer (Compute)
void consume() {
    int slot = consume_idx % NUM_STAGES;
    
    // Wait for slot to be ready
    WaitFlag<PIPE_MTE2>(slot);
    while (slots[slot].state != READY) { /* spin */ }
    
    slots[slot].state = COMPUTING;
    Compute(slots[slot].data);
    slots[slot].state = FREE;
    
    consume_idx++;
}
```

### 4.3 TMA Multicast with Buffer ID

```cuda
// Hopper: Multiple CTAs share TMA loads via buffer ID
__global__ void multicast_kernel() {
    __shared__ float smem[NUM_BUFFERS][TILE_SIZE];
    __shared__ barrier bars[NUM_BUFFERS];
    
    int buffer_id = blockIdx.x % NUM_BUFFERS;
    
    if (is_leader_cta()) {
        // Only leader issues TMA
        cute::copy(tma_multicast, gmem, smem[buffer_id]);
    }
    
    // All CTAs wait on same barrier
    bars[buffer_id].arrive_and_wait();
}
```

---

## 5. TPU Synchronization

### 5.1 XLA HLO Sync Primitives

```
// All-reduce across TPU cores
%result = all-reduce(%input), channel_id=1, replica_groups={{0,1,2,3}}

// Send/Recv between cores
%token = send(%data, channel_id=42)
%received = recv(%token, channel_id=42)
```

### 5.2 Pipelining with Infeed/Outfeed

```python
# TPU infeed/outfeed for host-device sync
def tpu_step():
    # Infeed: host → TPU (async)
    x = tf.raw_ops.InfeedDequeue(dtype=tf.float32, shape=[batch, dim])
    
    # Compute
    y = model(x)
    
    # Outfeed: TPU → host (async)
    outfeed = tf.raw_ops.OutfeedEnqueue(y)
    
    return outfeed
```

---

## 6. Habana TPC Sync

### 6.1 Event-Based Sync

```cpp
// TPC-C: Events for pipeline sync
void kernel() {
    // Load phase
    tensor_load(dst_local, src_global);
    set_event(EVENT_LOAD_DONE);
    
    // Compute phase (different pipeline)
    wait_event(EVENT_LOAD_DONE);
    vector_compute(dst_local);
    set_event(EVENT_COMPUTE_DONE);
    
    // Store phase
    wait_event(EVENT_COMPUTE_DONE);
    tensor_store(dst_global, src_local);
}
```

### 6.2 MME-TPC Sync (Gaudi)

```
┌─────────────┐         ┌─────────────┐
│     MME     │◄───────▶│     TPC     │
│ (Matrix     │  Sync   │  (Vector    │
│  Engine)    │  via    │   Engine)   │
└─────────────┘ events  └─────────────┘
```

```cpp
// MME completes GEMM, signals TPC
mme_gemm(A, B, C);
set_mme_event(EVENT_GEMM_DONE);

// TPC waits, does activation
wait_mme_event(EVENT_GEMM_DONE);
tpc_relu(C);
```

---

## 7. IR Representation

### 7.1 MLIR GPU Dialect (Barriers)

```mlir
func.func @kernel() {
  gpu.launch blocks(%bx, %by, %bz) threads(%tx, %ty, %tz) {
    
    // Shared memory
    %smem = memref.alloc() : memref<128x128xf32, #gpu.address_space<workgroup>>
    
    // Async copy
    %token = gpu.memcpy async [%stream] %smem, %gmem : ...
    
    // Barrier
    gpu.barrier
    
    // Use smem
    %val = memref.load %smem[%tx, %ty]
    
    gpu.terminator
  }
}
```

### 7.2 Custom Sync Dialect (NPU-style)

```mlir
// Define sync operations for NPU
!flag_t = !npu.flag<pipe=MTE2, id=0>

func.func @npu_kernel() {
  // Load with flag
  npu.copy %dst, %src : memref<...>
  npu.set_flag %flag0 : !flag_t
  
  // Compute waits for flag
  npu.wait_flag %flag0 : !flag_t
  npu.compute %dst : memref<...>
  npu.set_flag %flag1 : !npu.flag<pipe=V, id=1>
  
  // Store waits
  npu.wait_flag %flag1 : !npu.flag<pipe=V, id=1>
  npu.copy %gmem, %dst : memref<...>
}
```

### 7.3 Buffer Slot in IR

```mlir
// Multi-buffer with explicit slot tracking
func.func @double_buffer_kernel() {
  %num_slots = arith.constant 2 : index
  %slots = memref.alloc(%num_slots) : memref<?x128x128xf32>
  %flags = npu.alloc_flags %num_slots : !npu.flag_array<MTE2>
  
  scf.for %i = %c0 to %num_tiles step %c1 {
    %slot = arith.remui %i, %num_slots : index
    %prev_slot = arith.remui (arith.subi %i, %c1), %num_slots : index
    
    // Wait for previous compute to release slot
    scf.if (arith.cmpi sge, %i, %num_slots) {
      npu.wait_flag %flags[%slot] : !npu.flag_array<V>
    }
    
    // Load into slot
    %slot_buf = memref.subview %slots[%slot, 0, 0] : ...
    npu.copy %slot_buf, %src[%i * 128 : 128] : ...
    npu.set_flag %flags[%slot] : !npu.flag_array<MTE2>
    
    // Compute previous slot (overlapped)
    scf.if (arith.cmpi sgt, %i, %c0) {
      npu.wait_flag %flags[%prev_slot] : !npu.flag_array<MTE2>
      npu.compute %slots[%prev_slot, *, *] : ...
      npu.set_flag %flags[%prev_slot] : !npu.flag_array<V>
    }
  }
}
```

---

## 8. Compiler Transformations

### 8.1 Auto-Pipelining with Sync Insertion

```
Input: Sequential loop
for i in range(N):
    load(buf, src[i])
    compute(buf)
    store(dst[i], buf)

Transform: Pipelined with sync
alloc buf[2]  // Double buffer

// Prologue
load(buf[0], src[0])
set_flag(LOAD, 0)

// Steady state
for i in range(1, N):
    slot = i % 2
    prev = (i-1) % 2
    
    wait_flag(COMPUTE, slot)   // Wait for prev compute to free buffer
    load(buf[slot], src[i])
    set_flag(LOAD, slot)
    
    wait_flag(LOAD, prev)      // Wait for prev load
    compute(buf[prev])
    set_flag(COMPUTE, prev)
    
    store(dst[i-1], buf[prev])

// Epilogue
wait_flag(LOAD, (N-1)%2)
compute(buf[(N-1)%2])
store(dst[N-1], buf[(N-1)%2])
```

### 8.2 Sync Optimization

```
// Remove redundant syncs
set_flag(0)
wait_flag(0)  // Immediately after set — remove both

// Combine syncs
wait_flag(0)
wait_flag(1)
→ wait_flags({0, 1})  // Single combined wait

// Hoist sync out of loop
for i in range(N):
    wait_flag(0)  // Same flag every iteration
    compute(i)
→ wait_flag(0)  // Hoist once
  for i in range(N):
    compute(i)
```

---

## 9. Summary Table

| Platform | Primitive | Scope | Granularity |
|----------|-----------|-------|-------------|
| **Ascend** | SetFlag/WaitFlag | Pipeline | Per-flag (8 flags) |
| **GPU (old)** | __syncthreads | Block | All threads |
| **GPU (Hopper)** | mbarrier | Block/Grid | Transaction count |
| **GPU TMA** | arrive/wait | Multi-CTA | Buffer slot |
| **TPU** | Send/Recv | Chip | Channel ID |
| **Gaudi TPC** | set/wait_event | Core | Event ID |
| **Gaudi MME-TPC** | mme_event | Cross-engine | Event ID |

---

## 10. Best Practices

1. **Match buffer count to pipeline depth** — Too few = stalls, too many = memory waste
2. **Use HW flags, not SW atomics** — Flags are single-cycle, atomics may stall
3. **Batch sync points** — Fewer coarse syncs > many fine syncs
4. **Overlap compute with memory** — The whole point of multi-pipeline!
5. **Profile sync overhead** — Excessive syncs can dominate runtime
