#include "pto/pto-inst.hpp"
using namespace pto;

enum class PTOAutoSyncTailMode : int {
  kBarrierAll = 0,
  kSetWaitMte3ToSEvent0 = 1,
};

static AICORE inline void ptoas_auto_sync_tail(
    PTOAutoSyncTailMode mode = PTOAutoSyncTailMode::kBarrierAll) {
  switch (mode) {
  case PTOAutoSyncTailMode::kSetWaitMte3ToSEvent0:
    set_flag(PIPE_MTE3, PIPE_S, EVENT_ID0);
    wait_flag(PIPE_MTE3, PIPE_S, EVENT_ID0);
    break;
  case PTOAutoSyncTailMode::kBarrierAll:
  default:
    pipe_barrier(PIPE_ALL);
    break;
  }
}

__global__ AICORE void cube_matmul_4buf(__gm__ half* v1, __gm__ half* v2, __gm__ float* v3) {
  unsigned v4 = 256;
  unsigned v5 = 1;
  unsigned v6 = 1024;
  unsigned v7 = 0;
  const int64_t v8 = 0;
  const int32_t v9 = 0;
  const int32_t v10 = 1;
  const int32_t v11 = 16;
  const int32_t v12 = 64;
  const int32_t v13 = 4;
  const int32_t v14 = 2;
  const int64_t v15 = 8192;
  const int64_t v16 = 16384;
  const int64_t v17 = 24576;
  const int64_t v18 = 32768;
  using T = float;

  #if defined(__DAV_CUBE__)
  Tile<TileType::Mat, half, 16, 256, BLayout::RowMajor, 16, 256, SLayout::NoneBox, 512, PadValue::Null, CompactMode::Null> v19;
  TASSIGN(v19, v8);
  Tile<TileType::Mat, half, 16, 256, BLayout::RowMajor, 16, 256, SLayout::NoneBox, 512, PadValue::Null, CompactMode::Null> v20;
  TASSIGN(v20, v15);
  Tile<TileType::Mat, half, 16, 256, BLayout::RowMajor, 16, 256, SLayout::NoneBox, 512, PadValue::Null, CompactMode::Null> v21;
  TASSIGN(v21, v16);
  Tile<TileType::Mat, half, 16, 256, BLayout::RowMajor, 16, 256, SLayout::NoneBox, 512, PadValue::Null, CompactMode::Null> v22;
  TASSIGN(v22, v17);
  Tile<TileType::Right, half, 16, 256, BLayout::RowMajor, 16, 256, SLayout::NoneBox, 512, PadValue::Null, CompactMode::Null> v23;
  TASSIGN(v23, v16);
  Tile<TileType::Right, half, 16, 256, BLayout::RowMajor, 16, 256, SLayout::NoneBox, 512, PadValue::Null, CompactMode::Null> v24;
  TASSIGN(v24, v15);
  Tile<TileType::Right, half, 16, 256, BLayout::RowMajor, 16, 256, SLayout::NoneBox, 512, PadValue::Null, CompactMode::Null> v25;
  TASSIGN(v25, v8);
  Tile<TileType::Right, half, 16, 256, BLayout::RowMajor, 16, 256, SLayout::NoneBox, 512, PadValue::Null, CompactMode::Null> v26;
  TASSIGN(v26, v17);
  Tile<TileType::Mat, half, 32, 16, BLayout::RowMajor, 32, 16, SLayout::NoneBox, 512, PadValue::Null, CompactMode::Null> v27;
  TASSIGN(v27, v18);
  Tile<TileType::Left, half, 32, 16, BLayout::RowMajor, 32, 16, SLayout::NoneBox, 512, PadValue::Null, CompactMode::Null> v28;
  TASSIGN(v28, v8);
  Tile<TileType::Acc, float, 32, 256, BLayout::RowMajor, 32, 256, SLayout::NoneBox, 512, PadValue::Null, CompactMode::Null> v29;
  TASSIGN(v29, v8);
  set_flag(PIPE_M, PIPE_MTE1, EVENT_ID0);
  set_flag(PIPE_M, PIPE_MTE1, EVENT_ID1);
  set_flag(PIPE_M, PIPE_MTE1, EVENT_ID2);
  set_flag(PIPE_M, PIPE_MTE1, EVENT_ID3);
  set_flag(PIPE_M, PIPE_MTE1, EVENT_ID4);
  set_flag(PIPE_M, PIPE_MTE1, EVENT_ID5);
  set_flag(PIPE_M, PIPE_MTE1, EVENT_ID6);
  set_flag(PIPE_M, PIPE_MTE1, EVENT_ID7);
  set_flag(PIPE_MTE1, PIPE_MTE2, EVENT_ID0);
  set_flag(PIPE_MTE1, PIPE_MTE2, EVENT_ID1);
  set_flag(PIPE_MTE1, PIPE_MTE2, EVENT_ID2);
  set_flag(PIPE_MTE1, PIPE_MTE2, EVENT_ID3);
  set_flag(PIPE_MTE1, PIPE_MTE2, EVENT_ID4);
  set_flag(PIPE_MTE1, PIPE_MTE2, EVENT_ID5);
  set_flag(PIPE_MTE1, PIPE_MTE2, EVENT_ID6);
  set_flag(PIPE_MTE1, PIPE_MTE2, EVENT_ID7);
  for (size_t v30 = (size_t) v9; v30 < ((size_t) v12); v30 += (size_t) v10) {
    int32_t v31 = (int32_t) v30;
    int32_t v32 = (int32_t) ((uint32_t) v31 * (uint32_t) v11);
    int32_t v33 = (int32_t) ((uint32_t) v31 % (uint32_t) v13);
    pto::Shape<1, 1, 1, 32, 16> v34 = pto::Shape<1, 1, 1, 32, 16>();
    pto::Stride<32768, 32768, 32768, 1024, 1> v35 = pto::Stride<32768, 32768, 32768, 1024, 1>();
    GlobalTensor<half, pto::Shape<1, 1, 1, 32, 16>, pto::Stride<32768, 32768, 32768, 1024, 1>, pto::Layout::ND> v36 = GlobalTensor<half, pto::Shape<1, 1, 1, 32, 16>, pto::Stride<32768, 32768, 32768, 1024, 1>, pto::Layout::ND>(v1 + (v7 + v7 * v6 + (unsigned) v32 * v5), v34, v35);
    pto::Shape<1, 1, 1, 16, 256> v37 = pto::Shape<1, 1, 1, 16, 256>();
    pto::Stride<4096, 4096, 4096, 256, 1> v38 = pto::Stride<4096, 4096, 4096, 256, 1>();
    GlobalTensor<half, pto::Shape<1, 1, 1, 16, 256>, pto::Stride<4096, 4096, 4096, 256, 1>, pto::Layout::ND> v39 = GlobalTensor<half, pto::Shape<1, 1, 1, 16, 256>, pto::Stride<4096, 4096, 4096, 256, 1>, pto::Layout::ND>(v2 + (v7 + (unsigned) v32 * v4 + v7 * v5), v37, v38);
    bool v40 = v33 == v9;
    bool v41 = v33 == v10;
    bool v42 = v33 == v14;
    wait_flag(PIPE_MTE1, PIPE_MTE2, EVENT_ID0);
    wait_flag(PIPE_MTE1, PIPE_MTE2, EVENT_ID2);
    wait_flag(PIPE_MTE1, PIPE_MTE2, EVENT_ID4);
    wait_flag(PIPE_MTE1, PIPE_MTE2, EVENT_ID6);
    if (v40) {
      pipe_barrier(PIPE_MTE2);
      TLOAD(v19, v39);
    } else {
      if (v41) {
        pipe_barrier(PIPE_MTE2);
        TLOAD(v20, v39);
      } else {
        if (v42) {
          pipe_barrier(PIPE_MTE2);
          TLOAD(v21, v39);
        } else {
          pipe_barrier(PIPE_MTE2);
          TLOAD(v22, v39);
        };
      };
    };
    set_flag(PIPE_MTE2, PIPE_MTE1, EVENT_ID0);
    set_flag(PIPE_MTE2, PIPE_MTE1, EVENT_ID1);
    set_flag(PIPE_MTE2, PIPE_MTE1, EVENT_ID2);
    set_flag(PIPE_MTE2, PIPE_MTE1, EVENT_ID3);
    wait_flag(PIPE_MTE2, PIPE_MTE1, EVENT_ID0);
    wait_flag(PIPE_M, PIPE_MTE1, EVENT_ID0);
    wait_flag(PIPE_MTE2, PIPE_MTE1, EVENT_ID1);
    wait_flag(PIPE_M, PIPE_MTE1, EVENT_ID1);
    wait_flag(PIPE_MTE2, PIPE_MTE1, EVENT_ID2);
    wait_flag(PIPE_M, PIPE_MTE1, EVENT_ID2);
    wait_flag(PIPE_MTE2, PIPE_MTE1, EVENT_ID3);
    wait_flag(PIPE_M, PIPE_MTE1, EVENT_ID3);
    if (v40) {
      pipe_barrier(PIPE_MTE1);
      TMOV(v23, v19);
    } else {
      if (v41) {
        pipe_barrier(PIPE_MTE1);
        TMOV(v24, v20);
      } else {
        if (v42) {
          pipe_barrier(PIPE_MTE1);
          TMOV(v25, v21);
        } else {
          pipe_barrier(PIPE_MTE1);
          TMOV(v26, v22);
        };
      };
    };
    set_flag(PIPE_MTE1, PIPE_MTE2, EVENT_ID0);
    set_flag(PIPE_MTE1, PIPE_MTE2, EVENT_ID2);
    set_flag(PIPE_MTE1, PIPE_MTE2, EVENT_ID4);
    set_flag(PIPE_MTE1, PIPE_MTE2, EVENT_ID6);
    TLOAD(v27, v36);
    set_flag(PIPE_MTE2, PIPE_MTE1, EVENT_ID4);
    wait_flag(PIPE_MTE2, PIPE_MTE1, EVENT_ID4);
    wait_flag(PIPE_M, PIPE_MTE1, EVENT_ID4);
    wait_flag(PIPE_M, PIPE_MTE1, EVENT_ID5);
    wait_flag(PIPE_M, PIPE_MTE1, EVENT_ID6);
    wait_flag(PIPE_M, PIPE_MTE1, EVENT_ID7);
    TMOV(v28, v27);
    set_flag(PIPE_MTE1, PIPE_M, EVENT_ID0);
    wait_flag(PIPE_MTE1, PIPE_M, EVENT_ID0);
    if (v40) {
      TMATMUL(v29, v28, v23);
    } else {
      if (v41) {
        TMATMUL(v29, v28, v24);
      } else {
        if (v42) {
          TMATMUL(v29, v28, v25);
        } else {
          TMATMUL(v29, v28, v26);
        };
      };
    };
    set_flag(PIPE_M, PIPE_MTE1, EVENT_ID4);
    set_flag(PIPE_M, PIPE_MTE1, EVENT_ID0);
    set_flag(PIPE_M, PIPE_MTE1, EVENT_ID5);
    set_flag(PIPE_M, PIPE_MTE1, EVENT_ID1);
    set_flag(PIPE_M, PIPE_MTE1, EVENT_ID6);
    set_flag(PIPE_M, PIPE_MTE1, EVENT_ID2);
    set_flag(PIPE_M, PIPE_MTE1, EVENT_ID7);
    set_flag(PIPE_M, PIPE_MTE1, EVENT_ID3);
  }
  set_flag(PIPE_M, PIPE_FIX, EVENT_ID0);
  wait_flag(PIPE_MTE1, PIPE_MTE2, EVENT_ID0);
  wait_flag(PIPE_MTE1, PIPE_MTE2, EVENT_ID1);
  wait_flag(PIPE_MTE1, PIPE_MTE2, EVENT_ID2);
  wait_flag(PIPE_MTE1, PIPE_MTE2, EVENT_ID3);
  wait_flag(PIPE_MTE1, PIPE_MTE2, EVENT_ID4);
  wait_flag(PIPE_MTE1, PIPE_MTE2, EVENT_ID5);
  wait_flag(PIPE_MTE1, PIPE_MTE2, EVENT_ID6);
  wait_flag(PIPE_MTE1, PIPE_MTE2, EVENT_ID7);
  wait_flag(PIPE_M, PIPE_FIX, EVENT_ID0);
  using GTShape_200805146009056 = pto::Shape<1, 1, 1, 32, 256>;
  using GTStride_200805146009056 = pto::Stride<8192, 8192, 8192, 256, 1>;
  constexpr pto::Layout GT_200805146009056_layout = pto::Layout::ND;
  GTShape_200805146009056 v43 = GTShape_200805146009056();
  GTStride_200805146009056 v44 = GTStride_200805146009056();
  using GT_200805146009056 = GlobalTensor<float, GTShape_200805146009056, GTStride_200805146009056, GT_200805146009056_layout>;
  GT_200805146009056 v45 = GT_200805146009056(v3, v43, v44);
  TSTORE(v45, v29);
  wait_flag(PIPE_M, PIPE_MTE1, EVENT_ID0);
  wait_flag(PIPE_M, PIPE_MTE1, EVENT_ID1);
  wait_flag(PIPE_M, PIPE_MTE1, EVENT_ID2);
  wait_flag(PIPE_M, PIPE_MTE1, EVENT_ID3);
  wait_flag(PIPE_M, PIPE_MTE1, EVENT_ID4);
  wait_flag(PIPE_M, PIPE_MTE1, EVENT_ID5);
  wait_flag(PIPE_M, PIPE_MTE1, EVENT_ID6);
  wait_flag(PIPE_M, PIPE_MTE1, EVENT_ID7);
  #endif // __DAV_CUBE__

  ptoas_auto_sync_tail(PTOAutoSyncTailMode::kBarrierAll);
  return;
}
