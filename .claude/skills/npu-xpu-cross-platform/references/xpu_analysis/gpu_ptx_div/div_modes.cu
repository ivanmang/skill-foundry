#include <cuda_runtime.h>

#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <limits>
#include <random>
#include <vector>

#ifndef N_ELEMS
#define N_ELEMS 1048576
#endif

#define CUDA_CHECK(expr)                                                        \
    do {                                                                       \
        cudaError_t status = (expr);                                           \
        if (status != cudaSuccess) {                                           \
            std::fprintf(stderr, "CUDA error %s:%d: %s\n", __FILE__, __LINE__, \
                         cudaGetErrorString(status));                          \
            std::exit(1);                                                      \
        }                                                                      \
    } while (0)

extern "C" __global__ void operator_div_kernel(const float *a, const float *b,
                                                float *out, int n) {
    int idx = blockIdx.x * blockDim.x + threadIdx.x;
    if (idx < n) {
        out[idx] = a[idx] / b[idx];
    }
}

extern "C" __global__ void fdividef_kernel(const float *a, const float *b,
                                            float *out, int n) {
    int idx = blockIdx.x * blockDim.x + threadIdx.x;
    if (idx < n) {
        out[idx] = __fdividef(a[idx], b[idx]);
    }
}

extern "C" __global__ void fdiv_rn_kernel(const float *a, const float *b,
                                           float *out, int n) {
    int idx = blockIdx.x * blockDim.x + threadIdx.x;
    if (idx < n) {
        out[idx] = __fdiv_rn(a[idx], b[idx]);
    }
}

extern "C" __global__ void explicit_rcp_mul_kernel(const float *a, const float *b,
                                                    float *out, int n) {
    int idx = blockIdx.x * blockDim.x + threadIdx.x;
    if (idx < n) {
        float reciprocal;
        asm("rcp.approx.ftz.f32 %0, %1;" : "=f"(reciprocal) : "f"(b[idx]));
        out[idx] = a[idx] * reciprocal;
    }
}

extern "C" __global__ void refined_rcp_kernel(const float *a, const float *b,
                                               float *out, int n) {
    int idx = blockIdx.x * blockDim.x + threadIdx.x;
    if (idx < n) {
        float denominator = b[idx];
        float reciprocal;
        asm("rcp.approx.ftz.f32 %0, %1;" : "=f"(reciprocal) : "f"(denominator));

        float error0 = fmaf(-denominator, reciprocal, 1.0f);
        float refined0 = fmaf(reciprocal, error0, reciprocal);
        float error1 = fmaf(-denominator, refined0, 1.0f);
        float refined1 = fmaf(refined0, error1, refined0);

        float quotient = a[idx] * refined1;
        float residual = fmaf(-denominator, quotient, a[idx]);
        out[idx] = fmaf(residual, refined1, quotient);
    }
}

#ifdef BUILD_HOST_MAIN
static std::uint32_t ordered_bits(float value) {
    std::uint32_t bits;
    std::memcpy(&bits, &value, sizeof(bits));
    return (bits & 0x80000000u) ? ~bits : (bits | 0x80000000u);
}

static std::uint32_t ulp_distance(float actual, float expected) {
    std::uint32_t actual_bits = ordered_bits(actual);
    std::uint32_t expected_bits = ordered_bits(expected);
    return actual_bits > expected_bits ? actual_bits - expected_bits
                                       : expected_bits - actual_bits;
}

using Kernel = void (*)(const float *, const float *, float *, int);

static void run_kernel(const char *name, Kernel kernel, const std::vector<float> &a,
                       const std::vector<float> &b, const std::vector<float> &ref) {
    int n = static_cast<int>(a.size());
    float *d_a = nullptr;
    float *d_b = nullptr;
    float *d_out = nullptr;
    CUDA_CHECK(cudaMalloc(&d_a, n * sizeof(float)));
    CUDA_CHECK(cudaMalloc(&d_b, n * sizeof(float)));
    CUDA_CHECK(cudaMalloc(&d_out, n * sizeof(float)));
    CUDA_CHECK(cudaMemcpy(d_a, a.data(), n * sizeof(float), cudaMemcpyHostToDevice));
    CUDA_CHECK(cudaMemcpy(d_b, b.data(), n * sizeof(float), cudaMemcpyHostToDevice));

    int threads = 256;
    int blocks = (n + threads - 1) / threads;
    kernel<<<blocks, threads>>>(d_a, d_b, d_out, n);
    CUDA_CHECK(cudaGetLastError());
    CUDA_CHECK(cudaDeviceSynchronize());

    std::vector<float> out(n);
    CUDA_CHECK(cudaMemcpy(out.data(), d_out, n * sizeof(float), cudaMemcpyDeviceToHost));
    CUDA_CHECK(cudaFree(d_a));
    CUDA_CHECK(cudaFree(d_b));
    CUDA_CHECK(cudaFree(d_out));

    std::uint32_t max_ulp = 0;
    double sum_ulp = 0.0;
    for (int i = 0; i < n; ++i) {
        std::uint32_t ulp = ulp_distance(out[i], ref[i]);
        max_ulp = ulp > max_ulp ? ulp : max_ulp;
        sum_ulp += static_cast<double>(ulp);
    }
    std::printf("%-24s max_ulp=%u mean_ulp=%.6f\n", name, max_ulp,
                sum_ulp / static_cast<double>(n));
}

int main() {
    int n = N_ELEMS;
    std::vector<float> a(n);
    std::vector<float> b(n);
    std::vector<float> ref(n);
    std::mt19937 rng(12345);
    std::uniform_real_distribution<float> dist_a(-2.0f, 2.0f);
    std::uniform_real_distribution<float> dist_b(0.5f, 2.0f);

    for (int i = 0; i < n; ++i) {
        a[i] = dist_a(rng);
        b[i] = dist_b(rng);
        ref[i] = static_cast<float>(static_cast<double>(a[i]) / static_cast<double>(b[i]));
    }

    run_kernel("operator_div", operator_div_kernel, a, b, ref);
    run_kernel("__fdividef", fdividef_kernel, a, b, ref);
    run_kernel("__fdiv_rn", fdiv_rn_kernel, a, b, ref);
    run_kernel("explicit_rcp_mul", explicit_rcp_mul_kernel, a, b, ref);
    run_kernel("refined_rcp", refined_rcp_kernel, a, b, ref);
    return 0;
}
#endif