### 1. Tile Types
```
enum class TileType
{
    Vec,         // Vec tile in UB buffer
    Mat,         // Mat tile in L1 buffer
    Left,        // Left tile in L0A buffer
    Right,       // Right tile tile in L0B buffer
    Acc,         // Acc tile in tile in L0C buffer
    Bias,        // Bias tile in L1 on A2A3 or Bias buffer in BT buffer on A5
    Scaling,     // micro-scaling tile in MX buffer
    ScaleLeft,   // ScaleLeft tile in the MX_L0A buffer
    ScaleRight,  // ScaleRight tile in the MX_L0B buffer
    Ctrl,        // Ctrl tile in GM(A2A3) or in scalar buffer on A5
};
```

### 2. Tile Layout
#### 2.1  Vec tile layout
- ND: BFractal_ = BLayout::RowMajor, SFractal_ = SLayout::NoneBox
- DN: BFractal_ = BLayout::ColMajor, SFractal_ = SLayout::NoneBox
#### 2.2 Mat tile layout
- NZ: BFractal_ = BLayout::ColMajor, SFractal_ = SLayout::RowMajor
- ZN: BFractal_ = BLayout::RowMajor, SFractal_ = SLayout::ColMajor
#### 2.3 Left tile layout
- NZ: BFractal_ = BLayout::RowMajor (A2A3/KIRINX90), BFractal_ = BLayout::ColMajor (others), SFractal_ = SLayout::RowMajor
- InnerRows = 16, InnerCols = 16, SFractalSize = 512 (fractalABSize)

#### 2.4 Right tile layout
- ZN: BFractal_ = BLayout::RowMajor, SFractal_ = SLayout::ColMajor
- InnerRows = 16, InnerCols = 16, SFractalSize = 512 (fractalABSize)

#### 2.5 Acc tile layout
- ZZ: BFractal_ = BLayout::ColMajor, SFractal_ = SLayout::RowMajor
- InnerRows = 16, InnerCols = 16, SFractalSize = 1024 (fractalCSize)

#### 2.6 Bias tile layout
- Located in L1 buffer on A2A3 or Bias buffer in BT buffer on A5
- No specialized layout template defined

#### 2.7 Scaling tile layout
- Located in MX buffer
- No specialized layout template defined

#### 2.8 ScaleLeft tile layout
- ZZ: BFractal_ = BLayout::RowMajor, SFractal_ = SLayout::RowMajor
- InnerRows = 16, InnerCols = 2, SFractalSize = 32 (fractalMxSize)

#### 2.9 ScaleRight tile layout
- NN: BFractal_ = BLayout::ColMajor, SFractal_ = SLayout::ColMajor
- InnerRows = 16, InnerCols = 2, SFractalSize = 32 (fractalMxSize)

#### 2.10 Ctrl tile layout
- Located in GM (A2A3) or scalar buffer on A5
- No specialized layout template defined
