# TFILLPAD Instruction

Fill the padding region of a tile with a specified value.

## Variants

| Variant | Description |
|---------|-------------|
| `TFILLPAD(dst, src)` | Fill dst padding, copy src valid region |
| `TFILLPAD_INPLACE(dst, src)` | Same tile, fill padding only |
| `TFILLPAD_EXPAND(dst, src)` | Expand valid region from smaller src |

## PadValue Options

### Standard Values

| PadValue | Description |
|----------|-------------|
| `Null` | No padding (skip fill) |
| `Zero` | Fill with 0 |
| `Max` | Fill with type max (+inf for float) |
| `Min` | Fill with type min (-inf for float) |

### Custom Values

For arbitrary float padding (e.g., `-1.0f`):

**Encoding Format:**
```
(floatBits << 32) | 0x00000001
```

| Float | Bits | Encoded Value |
|-------|------|---------------|
| -1.0f | 0xBF800000 | 0xBF80000000000001 |
| 0.5f | 0x3F000000 | 0x3F00000000000001 |
| 1.0f | 0x3F800000 | 0x3F80000000000001 |

**⚠️ Common Mistake:**
```cpp
// WRONG - bytes swapped!
0xBF80000100000000ULL

// CORRECT
0xBF80000000000001ULL
```

**Usage:**

```cpp
// CPU/Host (runtime)
PadValue pv = PadValueCustom(-1.0f);

// NPU (constexpr required)
constexpr PadValue PadCustomNeg1 = static_cast<PadValue>(0xBF80000000000001ULL);

// In template
runTFILLPAD<float, ..., PadCustomNeg1, PadCustomNeg1>(...);
```

**Helper Functions:**
```cpp
bool isCustomPadValue(PadValue pv);      // Check if custom
uint32_t getCustomPadBits(PadValue pv);  // Extract float bits
```

→ See [Journey: TFILLPAD Custom PadValue](../journeys/tfillpad-custom-padvalue.md)

## How It Works

### TLOAD Padding

When `TLOAD` loads data smaller than tile size:
```cpp
if constexpr (TileData::PadVal != PadValue::Null) {
    set_mov_pad_val(GetPadValue<TileData>());
}
```

### TFILLPAD Flow

```
Global Memory → TLOAD (with LoadPadVal) → UB → TFILLPAD (with FillPadVal) → TSTORE → Global Memory
```

## Test Cases

| Case | Description |
|------|-------------|
| 1-11 | Standard Min/Max padding |
| 12 | Custom -1.0f for TFILLPAD only |
| 13 | Custom -1.0f for BOTH TLOAD and TFILLPAD |

→ See [Testing: TFILLPAD](../testing/skill.md)

## Related

- → [TLOAD](tload.md) - Loading with padding
- → [TASSIGN](tassign.md) - Memory assignment
- → [Memory Model](../architecture/memory-model.md)
