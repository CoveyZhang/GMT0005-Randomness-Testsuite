#ifndef GMT0005_H
#define GMT0005_H

#include <stddef.h>
#include <stdint.h>

#ifdef _WIN32
  #ifdef GMT0005_BUILD_DLL
    #define GMT_API __declspec(dllexport)
  #else
    #define GMT_API __declspec(dllimport)
  #endif
#else
  #define GMT_API __attribute__((visibility("default")))
#endif

#ifdef __cplusplus
extern "C" {
#endif

/* Status codes */
#define GMT_OK            0
#define GMT_ERR_INVALID  -1
#define GMT_ERR_NOMEM    -2

/* Test method identifiers (matching GM/T 0005-2021 Section 5) */
typedef enum {
    GMT_TEST_MONOBIT           = 1,  /* 5.1  单比特频数检测 */
    GMT_TEST_BLOCK_FREQ        = 2,  /* 5.2  块内频数检测 (p1 = m) */
    GMT_TEST_POKER             = 3,  /* 5.3  扑克检测 (p1 = m) */
    GMT_TEST_SERIAL            = 4,  /* 5.4  重叠子序列检测 (p1 = m) -> 2 results */
    GMT_TEST_RUNS              = 5,  /* 5.5  游程总数检测 */
    GMT_TEST_RUNS_DIST         = 6,  /* 5.6  游程分布检测 */
    GMT_TEST_LONGEST_RUN       = 7,  /* 5.7  块内最大游程检测 (p1 = m, p2 = 1 for '1' / 0 for '0') */
    GMT_TEST_BINARY_DERIV      = 8,  /* 5.8  二元推导检测 (p1 = k) */
    GMT_TEST_AUTOCORRELATION   = 9,  /* 5.9  自相关检测 (p1 = d) */
    GMT_TEST_MATRIX_RANK       = 10, /* 5.10 矩阵秩检测 (M=32, Q=32) */
    GMT_TEST_CUSUM             = 11, /* 5.11 累加和检测 (p1 = 0 forward / 1 backward) */
    GMT_TEST_APPROX_ENTROPY    = 12, /* 5.12 近似熵检测 (p1 = m) */
    GMT_TEST_LINEAR_COMPLEXITY = 13, /* 5.13 线性复杂度检测 (p1 = m) */
    GMT_TEST_MAURER            = 14, /* 5.14 Maurer 通用统计检测 (p1 = L, p2 = Q) */
    GMT_TEST_DFT               = 15, /* 5.15 离散傅立叶检测 */

    /* GM/T 0005-2012 legacy variants (only the 3 tests with differing math/tables) */
    GMT_TEST_RUNS_DIST_2012    = 106, /* 4.4.7 游程分布检测（直接使用 e_i，不合并 >k 游程） */
    GMT_TEST_LONGEST_RUN_2012  = 107, /* 4.4.8 块内最大“1”游程检测（表 A.3 旧版 pi_i） */
    GMT_TEST_DFT_2012          = 115  /* 4.4.16 离散傅立叶检测（分母使用 n/4） */
} gmt_test_id_t;

typedef struct {
    int    status;
    double stat;
    double p_value;
    double q_value;
    double stat2;     /* Used by Serial (nabla^2 Psi^2) */
    double p_value2;  /* Used by Serial */
    double q_value2;  /* Used by Serial */
} gmt_result_t;

typedef struct {
    int test_id;
    int param1;
    int param2;
} gmt_task_t;

/* Special math helpers */
GMT_API double gmt_igamc(double a, double x);
GMT_API double gmt_igam(double a, double x);
GMT_API double gmt_normal_cdf(double x);

/* Bit utilities */
GMT_API void   gmt_reverse_byte_bits(uint8_t *buf, size_t n_bytes);
GMT_API int    gmt_pack_ascii(const char *src, size_t src_len,
                              uint8_t *out, size_t out_cap, uint64_t *out_bits);

/* Individual tests — data is MSB-first packed bits, length n_bits */
GMT_API gmt_result_t gmt_test_monobit(const uint8_t *data, uint64_t n_bits);
GMT_API gmt_result_t gmt_test_block_freq(const uint8_t *data, uint64_t n_bits, int m);
GMT_API gmt_result_t gmt_test_poker(const uint8_t *data, uint64_t n_bits, int m);
GMT_API gmt_result_t gmt_test_serial(const uint8_t *data, uint64_t n_bits, int m);
GMT_API gmt_result_t gmt_test_runs(const uint8_t *data, uint64_t n_bits);
GMT_API gmt_result_t gmt_test_runs_dist(const uint8_t *data, uint64_t n_bits);
GMT_API gmt_result_t gmt_test_longest_run(const uint8_t *data, uint64_t n_bits, int m, int target_bit);
GMT_API gmt_result_t gmt_test_binary_deriv(const uint8_t *data, uint64_t n_bits, int k);
GMT_API gmt_result_t gmt_test_autocorrelation(const uint8_t *data, uint64_t n_bits, int d);
GMT_API gmt_result_t gmt_test_matrix_rank(const uint8_t *data, uint64_t n_bits);
GMT_API gmt_result_t gmt_test_cusum(const uint8_t *data, uint64_t n_bits, int backward);
GMT_API gmt_result_t gmt_test_approx_entropy(const uint8_t *data, uint64_t n_bits, int m);
GMT_API gmt_result_t gmt_test_linear_complexity(const uint8_t *data, uint64_t n_bits, int m);
GMT_API gmt_result_t gmt_test_maurer(const uint8_t *data, uint64_t n_bits, int L, int Q);
GMT_API gmt_result_t gmt_test_dft(const uint8_t *data, uint64_t n_bits);

/* GM/T 0005-2012 variants */
GMT_API gmt_result_t gmt_test_runs_dist_2012(const uint8_t *data, uint64_t n_bits);
GMT_API gmt_result_t gmt_test_longest_run_2012(const uint8_t *data, uint64_t n_bits, int m, int target_bit);
GMT_API gmt_result_t gmt_test_dft_2012(const uint8_t *data, uint64_t n_bits);

/* Batch execution of multiple tasks on a single sample (thread-safe, GIL-friendly) */
GMT_API int gmt_run_tasks(const uint8_t *data, uint64_t n_bits,
                          const gmt_task_t *tasks, int n_tasks,
                          gmt_result_t *results);

/* Chapter 6.3 uniformity test on histogram bins */
GMT_API double gmt_uniformity_pt(const uint64_t *bins, int k, double *out_v);

#ifdef __cplusplus
}
#endif

#endif /* GMT0005_H */
