import pypto.language as pl
from pypto import passes, backend

# Set backend first - must be Ascend950 for ExpandMixedKernel
backend.set_backend_type(backend.BackendType.Ascend950)

# Mixed kernel with both matmul (cube) and softmax (vector)
@pl.program
class MixedAttention:
    @pl.function(type=pl.FunctionType.InCore)
    def attention(
        self,
        q: pl.Tensor[[64, 64], pl.FP32],
        k: pl.Tensor[[64, 64], pl.FP32],
        output: pl.Out[pl.Tensor[[64, 64], pl.FP32]],
    ) -> pl.Tensor[[64, 64], pl.FP32]:
        # CUBE: Q @ K^T
        q_l1 = pl.load(q, [0, 0], [64, 64], target_memory=pl.MemorySpace.Mat)
        q_l0a = pl.move(q_l1, target_memory=pl.MemorySpace.Left)
        k_l1 = pl.load(k, [0, 0], [64, 64], target_memory=pl.MemorySpace.Mat, transpose=True)
        k_l0b = pl.move(k_l1, target_memory=pl.MemorySpace.Right)
        scores = pl.matmul(q_l0a, k_l0b)  # In Acc (cube)
        
        # VECTOR: softmax ops
        scores_vec = pl.move(scores, target_memory=pl.MemorySpace.Vec)
        max_tmp = pl.create_tile([64, 1], dtype=pl.FP32, target_memory=pl.MemorySpace.Vec)
        row_max = pl.row_max(scores_vec, max_tmp)
        shifted = pl.row_expand_sub(scores_vec, row_max)
        exp_result = pl.exp(shifted)
        
        out = pl.store(exp_result, [0, 0], output)
        return out

    @pl.function(type=pl.FunctionType.Orchestration)
    def main(self, q: pl.Tensor[[64, 64], pl.FP32], k: pl.Tensor[[64, 64], pl.FP32], output: pl.Out[pl.Tensor[[64, 64], pl.FP32]]) -> pl.Tensor[[64, 64], pl.FP32]:
        return self.attention(q, k, output)


if __name__ == "__main__":
    program = MixedAttention
    
    print("=== INITIAL (InCore with mixed cube+vector) ===")
    print(program.as_python(concise=True))
    
    # Run passes up to ExpandMixedKernel
    p = program
    p = passes.unroll_loops()(p)
    p = passes.ctrl_flow_transform()(p)
    p = passes.convert_to_ssa()(p)
    p = passes.normalize_stmt_structure()(p)
    p = passes.flatten_call_expr()(p)
    p = passes.flatten_tile_nd_to_2d()(p)
    p = passes.infer_tile_memory_space()(p)
    p = passes.resolve_transpose_layout()(p)
    p = passes.resolve_backend_op_layouts()(p)
    p = passes.normalize_stmt_structure()(p)
    
    print("\n" + "="*60)
    print("=== BEFORE ExpandMixedKernel ===")
    print("="*60)
    print(p.as_python(concise=True))
    
    # Now run ExpandMixedKernel
    p = passes.expand_mixed_kernel()(p)
    
    print("\n" + "="*60)
    print("=== AFTER ExpandMixedKernel ===")
    print("="*60)
    print(p.as_python(concise=True))
