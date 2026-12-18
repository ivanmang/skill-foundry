# Key Algorithms in Tile Compilers

Complexity analysis and limitations of core compiler algorithms.

---

## 1. Register Allocation

### 1.1 Graph Coloring (Chaitin's Algorithm)

**Problem:** Assign K physical registers to N virtual registers.

```
Build interference graph:
  Nodes = virtual registers
  Edges = overlapping live ranges

Color with K colors = register allocation
```

**Algorithm:**
```python
def graph_color_allocate(graph, K):
    stack = []
    
    # Simplify: remove nodes with degree < K
    while graph.has_low_degree_node(K):
        node = graph.pop_low_degree()
        stack.push(node)
    
    # Potential spill: if all nodes have degree >= K
    if not graph.empty():
        node = graph.select_spill_candidate()
        stack.push(node)
        # Continue simplifying
    
    # Select: assign colors in reverse order
    while not stack.empty():
        node = stack.pop()
        color = first_available_color(node.neighbors, K)
        if color is None:
            spill(node)  # Must reload from memory
        else:
            assign(node, color)
```

**Complexity:**
- Build graph: O(N²) for N live ranges
- Simplify: O(N × avg_degree)
- Total: **O(N²)** worst case

**Limitation:** NP-complete for optimal allocation. Heuristics needed.

### 1.2 Linear Scan (Faster)

```python
def linear_scan(live_intervals, K):
    active = []  # Currently allocated
    
    for interval in sorted(live_intervals, key=start):
        # Expire old intervals
        active = [a for a in active if a.end > interval.start]
        
        if len(active) == K:
            spill(longest_in(active + [interval]))
        else:
            assign(interval, free_register())
            active.append(interval)
```

**Complexity:** **O(N log N)** — dominated by sorting

**Trade-off:** Faster but potentially worse allocation (more spills).

---

## 2. Instruction Scheduling

### 2.1 List Scheduling

**Problem:** Order instructions to minimize cycles while respecting dependencies.

```python
def list_schedule(dag):
    ready = [n for n in dag if n.preds_scheduled()]
    schedule = []
    cycle = 0
    
    while ready or pending:
        # Move completed to ready
        for p in pending:
            if p.complete_cycle <= cycle:
                ready.add(p.successors)
        
        # Pick highest priority ready node
        if ready:
            best = max(ready, key=priority_function)
            schedule.append((cycle, best))
            pending.add(best)
        
        cycle += 1
    
    return schedule
```

**Priority functions:**
- **Critical path:** Height in DAG
- **Resource pressure:** Prefer rare resources
- **Register pressure:** Balance live ranges

**Complexity:** **O(N²)** — N nodes, each may scan ready list

### 2.2 Trace Scheduling

For superblocks (basic blocks + branches):

```python
def trace_schedule(traces):
    for trace in traces:
        # Schedule trace as single block
        schedule = list_schedule(trace)
        
        # Insert compensation code at off-trace exits
        for exit in trace.side_exits:
            insert_compensation(exit, schedule)
```

**Complexity:** **O(N² × T)** where T = number of traces

**Limitation:** Compensation code explosion for many exits.

---

## 3. Modulo Scheduling (Software Pipelining)

### 3.1 Iterative Modulo Scheduling

**Goal:** Find minimum II (initiation interval) for loops.

```python
def modulo_schedule(loop_body):
    # Lower bound: resource constraint
    res_II = max(use_count[r] / available[r] for r in resources)
    
    # Lower bound: recurrence constraint
    rec_II = max(latency(cycle) / distance(cycle) for cycle in recurrences)
    
    II = max(res_II, rec_II)
    
    while True:
        # Try to schedule with current II
        schedule = try_schedule(loop_body, II)
        if schedule:
            return schedule, II
        II += 1
        if II > MAX_II:
            return None  # Give up, no pipeline
```

**Complexity:** **O(N² × II_range)** per attempt

### 3.2 Swing Modulo Scheduling (SMS)

Optimized version:
1. Order nodes by priority (height + depth)
2. Schedule in order, using modulo reservation table
3. Backtrack on conflict

**Complexity:** **O(N² × II)** typically, but can explode with backtracking

**Limitation:** 
- Exponential worst case
- May not find optimal II
- Struggles with complex recurrences

---

## 4. Memory Allocation (Scratchpad/Shared Memory)

### 4.1 Interval Coloring (Buffer Sharing)

**Problem:** Assign N buffers to M memory slots given lifetime intervals.

```python
def interval_color(buffers):
    # Sort by start time
    buffers.sort(key=lambda b: b.start)
    
    slots = []  # Each slot has current_end
    
    for buf in buffers:
        # Find slot that's free (ended before buf.start)
        slot = find_free_slot(slots, buf.start)
        if slot:
            assign(buf, slot)
            slot.current_end = buf.end
        else:
            # Need new slot
            new_slot = allocate_slot(buf.size)
            assign(buf, new_slot)
            new_slot.current_end = buf.end
            slots.append(new_slot)
```

**Complexity:** **O(N log N)** with priority queue

### 4.2 Offset Assignment (1D Packing)

Given buffer sizes and lifetimes, assign offsets in linear memory:

```python
def offset_assign(buffers, memory_size):
    # Sort by size (decreasing) for first-fit
    buffers.sort(key=lambda b: -b.size)
    
    for buf in buffers:
        # Find first gap that fits
        offset = find_first_fit(allocated, buf.size, buf.lifetime)
        if offset + buf.size > memory_size:
            raise OutOfMemory()
        allocate(buf, offset)
```

**Complexity:** **O(N²)** for first-fit scan

**Limitation:** Fragmentation, suboptimal for complex lifetimes.

---

## 5. Dependency Analysis

### 5.1 Data Dependence Graph (DDG)

```python
def build_ddg(basic_block):
    ddg = Graph()
    
    for i, inst in enumerate(basic_block):
        for def_reg in inst.defs:
            # RAW: Read-after-write
            for j, later in enumerate(basic_block[i+1:], i+1):
                if def_reg in later.uses:
                    ddg.add_edge(inst, later, type='RAW', latency=get_latency(inst))
            
            # WAW: Write-after-write
            for j, later in enumerate(basic_block[i+1:], i+1):
                if def_reg in later.defs:
                    ddg.add_edge(inst, later, type='WAW', latency=0)
        
        for use_reg in inst.uses:
            # WAR: Write-after-read
            for j, later in enumerate(basic_block[i+1:], i+1):
                if use_reg in later.defs:
                    ddg.add_edge(inst, later, type='WAR', latency=0)
    
    return ddg
```

**Complexity:** **O(N²)** for N instructions

### 5.2 Polyhedral Analysis (Loop Nests)

For affine loops:
```python
# Loop: for i in range(N): for j in range(M): A[i+j] = B[i-j]

# Represent as integer polyhedron:
# Domain: {(i,j) : 0 <= i < N, 0 <= j < M}
# Access A: (i,j) → i+j
# Access B: (i,j) → i-j

# Dependence exists if:
# A[i1+j1] == B[i2-j2] for some (i1,j1), (i2,j2) in domain
# Solve: i1+j1 = i2-j2
```

**Complexity:** 
- Building: O(N × L) for N accesses, L loop depth
- Solving: **Exponential** in loop depth (integer linear programming)

**Limitation:** Only works for affine accesses. Non-affine → conservative.

---

## 6. Multi-Pipeline DSA Analysis

### 6.1 Resource Table

```
Cycle | LOAD | COMPUTE | STORE
------+------+---------+-------
  0   |  ✓   |         |
  1   |  ✓   |    ✓    |
  2   |      |    ✓    |   ✓
  3   |  ✓   |    ✓    |   ✓
  4   |      |    ✓    |   ✓
```

### 6.2 Conflict Detection

```python
def detect_conflicts(schedule, resources):
    conflicts = []
    usage = defaultdict(list)  # cycle → [(instr, resource)]
    
    for instr, cycle in schedule:
        for res in instr.resources_used:
            for c in range(cycle, cycle + instr.latency[res]):
                if res in [r for (_, r) in usage[c]]:
                    conflicts.append((c, res, instr))
                usage[c].append((instr, res))
    
    return conflicts
```

**Complexity:** **O(N × L)** where L = max latency

### 6.3 Pipeline Stall Analysis

```python
def count_stalls(schedule, pipeline_depth):
    stalls = 0
    last_issue = {}  # resource → cycle
    
    for instr, cycle in schedule:
        for res in instr.resources:
            required_gap = resource_gap[res]
            if res in last_issue:
                actual_gap = cycle - last_issue[res]
                if actual_gap < required_gap:
                    stalls += required_gap - actual_gap
            last_issue[res] = cycle
    
    return stalls
```

---

## 7. Complexity Summary

| Algorithm | Time Complexity | Space | NP-Hard? |
|-----------|-----------------|-------|----------|
| Graph coloring | O(N²) | O(N²) | Yes |
| Linear scan | O(N log N) | O(N) | No |
| List scheduling | O(N²) | O(N) | Yes* |
| Modulo scheduling | O(N² × II) | O(N × II) | Yes |
| Interval coloring | O(N log N) | O(N) | No |
| DDG construction | O(N²) | O(N²) | No |
| Polyhedral dep | Exponential | Exponential | Yes |

*Optimal scheduling is NP-hard; list scheduling is a heuristic.

---

## 8. Practical Limits

| Problem | Practical Limit | Fallback |
|---------|-----------------|----------|
| Register allocation | ~1000 live ranges | Spill aggressively |
| Instruction scheduling | ~1000 instructions/block | Split blocks |
| Modulo scheduling | II ≤ 64 | Give up pipelining |
| Polyhedral | Loop depth ≤ 4 | Conservative analysis |
| Memory allocation | ~100 buffers | Hierarchical allocation |

**Key insight:** AI compilers deal with **tiles** (not scalars), so N is typically small (10s-100s of tile ops per kernel), making O(N²) algorithms tractable.
