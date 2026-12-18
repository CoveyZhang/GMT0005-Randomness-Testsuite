/*
 * GM/T 0005-2021 Randomness Test Specification — High-Performance C11 Core
 * All 15 statistical tests + P_value & Q_value + special functions + bit utilities.
 * Thread-safe (no mutable global state).
 */
#include "gmt0005.h"

#include <math.h>
#include <stdlib.h>
#include <string.h>

#define INV_SQRT2 0.707106781186547524400844362104849039

/* Internal FFT helper defined in fft.c */
int gmt_dft_count_below(const uint8_t *data, size_t n, double threshold, uint64_t *out_n1);

/* ------------------------------------------------------------------------- */
/* Special math functions (Cephes-compatible regularized incomplete gamma)    */
/* ------------------------------------------------------------------------- */

static const double GMT_MACHEP = 1.11022302462515654042e-16;
static const double GMT_MAXLOG = 7.09782712893383996732e+02;
static const double GMT_BIG    = 4.503599627370496e+15;
static const double GMT_BIGINV = 2.22044604925031308085e-16;

static inline double clamp01(double v) {
    if (isnan(v)) return 0.0;
    if (v < 0.0) return 0.0;
    if (v > 1.0) return 1.0;
    return v;
}

GMT_API double gmt_igam(double a, double x) {
    if (x <= 0.0 || a <= 0.0) return 0.0;
    if (x > 1.0 && x > a) return 1.0 - gmt_igamc(a, x);

    double ax = a * log(x) - x - lgamma(a);
    if (ax < -GMT_MAXLOG) return 0.0;
    ax = exp(ax);

    double r = a;
    double c = 1.0;
    double ans = 1.0;
    do {
        r += 1.0;
        c *= x / r;
        ans += c;
    } while (c / ans > GMT_MACHEP);

    return clamp01(ans * ax / a);
}

GMT_API double gmt_igamc(double a, double x) {
    if (x <= 0.0 || a <= 0.0) return 1.0;
    if (x < 1.0 || x < a) return 1.0 - gmt_igam(a, x);

    double ax = a * log(x) - x - lgamma(a);
    if (ax < -GMT_MAXLOG) return 0.0;
    ax = exp(ax);

    double y = 1.0 - a;
    double z = x + y + 1.0;
    double c = 0.0;
    double pkm2 = 1.0;
    double qkm2 = x;
    double pkm1 = x + 1.0;
    double qkm1 = z * x;
    double ans = pkm1 / qkm1;
    double t;

    do {
        c += 1.0;
        y += 1.0;
        z += 2.0;
        double yc = y * c;
        double pk = pkm1 * z - pkm2 * yc;
        double qk = qkm1 * z - qkm2 * yc;
        if (qk != 0.0) {
            double r = pk / qk;
            t = fabs((ans - r) / r);
            ans = r;
        } else {
            t = 1.0;
        }
        pkm2 = pkm1;
        pkm1 = pk;
        qkm2 = qkm1;
        qkm1 = qk;
        if (fabs(pk) > GMT_BIG) {
            pkm2 *= GMT_BIGINV;
            pkm1 *= GMT_BIGINV;
            qkm2 *= GMT_BIGINV;
            qkm1 *= GMT_BIGINV;
        }
    } while (t > GMT_MACHEP);

    return clamp01(ans * ax);
}

GMT_API double gmt_normal_cdf(double x) {
    return 0.5 * erfc(-x * INV_SQRT2);
}

/* ------------------------------------------------------------------------- */
/* Bit manipulation helpers (MSB-first packed bytes)                         */
/* ------------------------------------------------------------------------- */

static inline uint8_t get_bit(const uint8_t *data, uint64_t idx) {
    return (uint8_t)((data[idx >> 3] >> (7 - (idx & 7))) & 1U);
}

static inline uint64_t load_be64(const uint8_t *p) {
    uint64_t v;
    memcpy(&v, p, sizeof(v));
#if defined(__GNUC__) || defined(__clang__)
    return __builtin_bswap64(v);
#else
    return ((uint64_t)p[0] << 56) | ((uint64_t)p[1] << 48) |
           ((uint64_t)p[2] << 40) | ((uint64_t)p[3] << 32) |
           ((uint64_t)p[4] << 24) | ((uint64_t)p[5] << 16) |
           ((uint64_t)p[6] << 8)  | ((uint64_t)p[7]);
#endif
}

static inline uint32_t load_be32(const uint8_t *p) {
    return ((uint32_t)p[0] << 24) | ((uint32_t)p[1] << 16) |
           ((uint32_t)p[2] << 8)  | ((uint32_t)p[3]);
}

static inline int popcount64(uint64_t x) {
#if defined(__GNUC__) || defined(__clang__)
    return __builtin_popcountll(x);
#else
    x = x - ((x >> 1) & 0x5555555555555555ULL);
    x = (x & 0x3333333333333333ULL) + ((x >> 2) & 0x3333333333333333ULL);
    return (int)((((x + (x >> 4)) & 0x0F0F0F0F0F0F0F0FULL) * 0x0101010101010101ULL) >> 56);
#endif
}

static inline int parity64(uint64_t x) {
#if defined(__GNUC__) || defined(__clang__)
    return __builtin_parityll(x);
#else
    return popcount64(x) & 1;
#endif
}

/* Count 1-bits in [0, n_bits) */
static uint64_t count_ones(const uint8_t *data, uint64_t n_bits) {
    uint64_t full_bytes = n_bits >> 3;
    uint64_t rem_bits   = n_bits & 7ULL;
    uint64_t ones = 0;
    uint64_t i = 0;

    for (; i + 8 <= full_bytes; i += 8) {
        uint64_t w;
        memcpy(&w, data + i, 8);
        ones += (uint64_t)popcount64(w);
    }
    for (; i < full_bytes; ++i) {
        ones += (uint64_t)__builtin_popcount((unsigned)data[i]);
    }
    if (rem_bits > 0) {
        uint8_t mask = (uint8_t)(0xFFU << (8 - rem_bits));
        ones += (uint64_t)__builtin_popcount((unsigned)(data[full_bytes] & mask));
    }
    return ones;
}

/* Read `width` bits (1..32) starting at bit offset `pos` (MSB-first) */
static inline uint32_t read_bits(const uint8_t *data, uint64_t pos, int width) {
    uint64_t byte_idx = pos >> 3;
    int bit_off = (int)(pos & 7ULL);
    int total = bit_off + width;
    uint64_t acc = data[byte_idx];
    if (total > 8)  acc = (acc << 8) | data[byte_idx + 1];
    if (total > 16) acc = (acc << 8) | data[byte_idx + 2];
    if (total > 24) acc = (acc << 8) | data[byte_idx + 3];
    if (total > 32) acc = (acc << 8) | data[byte_idx + 4];
    int n_bytes = (total + 7) >> 3;
    int shift = n_bytes * 8 - total;
    uint64_t mask = (width == 32) ? 0xFFFFFFFFULL : ((1ULL << width) - 1ULL);
    return (uint32_t)((acc >> shift) & mask);
}

static inline gmt_result_t err_result(int code) {
    gmt_result_t r;
    memset(&r, 0, sizeof(r));
    r.status = code;
    return r;
}

static inline gmt_result_t ok_result(double stat, double p, double q) {
    gmt_result_t r;
    memset(&r, 0, sizeof(r));
    r.status = GMT_OK;
    r.stat = stat;
    r.p_value = clamp01(p);
    r.q_value = clamp01(q);
    return r;
}

GMT_API void gmt_reverse_byte_bits(uint8_t *buf, size_t n_bytes) {
    if (!buf) return;
    for (size_t i = 0; i < n_bytes; ++i) {
        uint8_t b = buf[i];
        b = (uint8_t)(((b & 0xF0U) >> 4) | ((b & 0x0FU) << 4));
        b = (uint8_t)(((b & 0xCCU) >> 2) | ((b & 0x33U) << 2));
        b = (uint8_t)(((b & 0xAAU) >> 1) | ((b & 0x55U) << 1));
        buf[i] = b;
    }
}

GMT_API int gmt_pack_ascii(const char *src, size_t src_len,
                           uint8_t *out, size_t out_cap, uint64_t *out_bits) {
    if (!src || !out || !out_bits) return GMT_ERR_INVALID;
    uint64_t bits = 0;
    uint8_t cur = 0;
    int shift = 7;

    for (size_t i = 0; i < src_len; ++i) {
        char c = src[i];
        if (c == '0' || c == '1') {
            if (c == '1') cur |= (uint8_t)(1U << shift);
            shift--;
            bits++;
            if (shift < 0) {
                size_t bi = (size_t)((bits >> 3) - 1);
                if (bi >= out_cap) return GMT_ERR_NOMEM;
                out[bi] = cur;
                cur = 0;
                shift = 7;
            }
        } else if (c == ' ' || c == '\t' || c == '\r' || c == '\n') {
            continue;
        } else {
            return GMT_ERR_INVALID;
        }
    }
    if (shift != 7) {
        size_t bi = (size_t)(bits >> 3);
        if (bi >= out_cap) return GMT_ERR_NOMEM;
        out[bi] = cur;
    }
    *out_bits = bits;
    return GMT_OK;
}

/* ------------------------------------------------------------------------- */
/* 5.1 单比特频数检测 (Monobit Frequency Test)                               */
/* ------------------------------------------------------------------------- */
GMT_API gmt_result_t gmt_test_monobit(const uint8_t *data, uint64_t n_bits) {
    if (!data || n_bits == 0) return err_result(GMT_ERR_INVALID);
    uint64_t ones = count_ones(data, n_bits);
    double sn = 2.0 * (double)ones - (double)n_bits;
    double v = sn / sqrt((double)n_bits);
    double p = erfc(fabs(v) * INV_SQRT2);
    double q = 0.5 * erfc(v * INV_SQRT2);
    return ok_result(v, p, q);
}

/* ------------------------------------------------------------------------- */
/* 5.2 块内频数检测 (Block Frequency Test)                                   */
/* ------------------------------------------------------------------------- */
GMT_API gmt_result_t gmt_test_block_freq(const uint8_t *data, uint64_t n_bits, int m) {
    if (!data || m <= 0 || n_bits < (uint64_t)m) return err_result(GMT_ERR_INVALID);
    uint64_t N = n_bits / (uint64_t)m;
    double sum = 0.0;
    double inv_m = 1.0 / (double)m;

    if ((m & 7) == 0) {
        size_t mb = (size_t)(m >> 3);
        for (uint64_t i = 0; i < N; ++i) {
            uint64_t ones = count_ones(data + i * mb, (uint64_t)m);
            double pi = (double)ones * inv_m - 0.5;
            sum += pi * pi;
        }
    } else {
        uint64_t pos = 0;
        for (uint64_t i = 0; i < N; ++i) {
            uint64_t ones = 0;
            uint64_t end = pos + (uint64_t)m;
            while (pos < end && (pos & 7ULL) != 0) {
                ones += get_bit(data, pos++);
            }
            while (pos + 64 <= end) {
                uint64_t w;
                memcpy(&w, data + (pos >> 3), 8);
                ones += (uint64_t)popcount64(w);
                pos += 64;
            }
            while (pos + 8 <= end) {
                ones += (uint64_t)__builtin_popcount((unsigned)data[pos >> 3]);
                pos += 8;
            }
            while (pos < end) {
                ones += get_bit(data, pos++);
            }
            double pi = (double)ones * inv_m - 0.5;
            sum += pi * pi;
        }
    }

    double v = 4.0 * (double)m * sum;
    double p = gmt_igamc((double)N * 0.5, v * 0.5);
    return ok_result(v, p, p);
}

/* ------------------------------------------------------------------------- */
/* 5.3 扑克检测 (Poker Test)                                                 */
/* ------------------------------------------------------------------------- */
GMT_API gmt_result_t gmt_test_poker(const uint8_t *data, uint64_t n_bits, int m) {
    if (!data || m <= 0 || m > 20 || n_bits < (uint64_t)m) return err_result(GMT_ERR_INVALID);
    uint64_t N = n_bits / (uint64_t)m;
    size_t classes = (size_t)1U << m;
    uint64_t *cnt = (uint64_t *)calloc(classes, sizeof(uint64_t));
    if (!cnt) return err_result(GMT_ERR_NOMEM);

    if (m == 8) {
        for (uint64_t i = 0; i < N; ++i) cnt[data[i]]++;
    } else if (m == 4) {
        uint64_t full_bytes = N >> 1;
        for (uint64_t i = 0; i < full_bytes; ++i) {
            uint8_t b = data[i];
            cnt[b >> 4]++;
            cnt[b & 0x0FU]++;
        }
        if (N & 1ULL) {
            cnt[data[full_bytes] >> 4]++;
        }
    } else {
        for (uint64_t i = 0; i < N; ++i) {
            uint32_t pat = read_bits(data, i * (uint64_t)m, m);
            cnt[pat]++;
        }
    }

    double sum_sq = 0.0;
    for (size_t i = 0; i < classes; ++i) {
        double c = (double)cnt[i];
        sum_sq += c * c;
    }
    free(cnt);

    double v = ((double)classes / (double)N) * sum_sq - (double)N;
    double p = gmt_igamc((double)(classes - 1) * 0.5, v * 0.5);
    return ok_result(v, p, p);
}

/* Helper for cyclic overlapping m-bit pattern counts (n windows total) */
static uint64_t *count_cyclic_patterns(const uint8_t *data, uint64_t n_bits, int m) {
    size_t classes = (size_t)1U << m;
    uint64_t *cnt = (uint64_t *)calloc(classes, sizeof(uint64_t));
    if (!cnt) return NULL;

    uint32_t mask = (uint32_t)(classes - 1);
    uint32_t state = 0;
    for (int i = 0; i < m - 1; ++i) {
        state = (state << 1) | get_bit(data, (uint64_t)i);
    }

    uint64_t idx = (uint64_t)(m - 1);
    /* Align to byte boundary */
    while (idx < n_bits && (idx & 7ULL) != 0) {
        state = ((state << 1) | get_bit(data, idx++)) & mask;
        cnt[state]++;
    }
    uint64_t full_bytes = n_bits >> 3;
    for (uint64_t bi = idx >> 3; bi < full_bytes; ++bi) {
        uint8_t b = data[bi];
        state = ((state << 1) | ((b >> 7) & 1U)) & mask; cnt[state]++;
        state = ((state << 1) | ((b >> 6) & 1U)) & mask; cnt[state]++;
        state = ((state << 1) | ((b >> 5) & 1U)) & mask; cnt[state]++;
        state = ((state << 1) | ((b >> 4) & 1U)) & mask; cnt[state]++;
        state = ((state << 1) | ((b >> 3) & 1U)) & mask; cnt[state]++;
        state = ((state << 1) | ((b >> 2) & 1U)) & mask; cnt[state]++;
        state = ((state << 1) | ((b >> 1) & 1U)) & mask; cnt[state]++;
        state = ((state << 1) | ( b       & 1U)) & mask; cnt[state]++;
    }
    idx = full_bytes << 3;
    if (idx < (uint64_t)(m - 1)) idx = (uint64_t)(m - 1);
    while (idx < n_bits) {
        state = ((state << 1) | get_bit(data, idx++)) & mask;
        cnt[state]++;
    }
    /* Wrap-around m - 1 bits */
    for (int i = 0; i < m - 1; ++i) {
        state = ((state << 1) | get_bit(data, (uint64_t)i % n_bits)) & mask;
        cnt[state]++;
    }
    return cnt;
}

static double psi2_from_counts(const uint64_t *cnt, int m, uint64_t n_bits) {
    size_t classes = (size_t)1U << m;
    double sum_sq = 0.0;
    for (size_t i = 0; i < classes; ++i) {
        double c = (double)cnt[i];
        sum_sq += c * c;
    }
    return ((double)classes / (double)n_bits) * sum_sq - (double)n_bits;
}

/* ------------------------------------------------------------------------- */
/* 5.4 重叠子序列检测 (Serial Test)                                          */
/* ------------------------------------------------------------------------- */
GMT_API gmt_result_t gmt_test_serial(const uint8_t *data, uint64_t n_bits, int m) {
    if (!data || m < 1 || m > 20 || n_bits < (uint64_t)m) return err_result(GMT_ERR_INVALID);

    /* Count m-bit patterns once; derive (m-1) and (m-2) prefix counts by summing pairs! */
    uint64_t *cnt_m = count_cyclic_patterns(data, n_bits, m);
    if (!cnt_m) return err_result(GMT_ERR_NOMEM);

    double psi_m = psi2_from_counts(cnt_m, m, n_bits);
    double psi_m1 = 0.0;
    double psi_m2 = 0.0;

    if (m >= 2) {
        size_t half = (size_t)1U << (m - 1);
        for (size_t i = 0; i < half; ++i) {
            cnt_m[i] = cnt_m[2 * i] + cnt_m[2 * i + 1];
        }
        psi_m1 = psi2_from_counts(cnt_m, m - 1, n_bits);
    }
    if (m >= 3) {
        size_t quarter = (size_t)1U << (m - 2);
        for (size_t i = 0; i < quarter; ++i) {
            cnt_m[i] = cnt_m[2 * i] + cnt_m[2 * i + 1];
        }
        psi_m2 = psi2_from_counts(cnt_m, m - 2, n_bits);
    }
    free(cnt_m);

    double del1 = psi_m - psi_m1;
    double del2 = psi_m - 2.0 * psi_m1 + psi_m2;
    if (del1 < 0.0) del1 = 0.0;
    if (del2 < 0.0) del2 = 0.0;

    double p1 = gmt_igamc(ldexp(1.0, m - 2), del1 * 0.5);
    double p2 = (m >= 2) ? gmt_igamc(ldexp(1.0, m - 3), del2 * 0.5) : 1.0;

    gmt_result_t r = ok_result(del1, p1, p1);
    r.stat2 = del2;
    r.p_value2 = clamp01(p2);
    r.q_value2 = r.p_value2;
    return r;
}

/* ------------------------------------------------------------------------- */
/* 5.5 游程总数检测 (Runs Test)                                              */
/* ------------------------------------------------------------------------- */
GMT_API gmt_result_t gmt_test_runs(const uint8_t *data, uint64_t n_bits) {
    if (!data || n_bits < 2) return err_result(GMT_ERR_INVALID);

    uint64_t ones = 0;
    uint64_t transitions = 0;
    uint64_t full_words = n_bits >> 6;
    uint64_t prev_last = get_bit(data, 0);

    for (uint64_t wi = 0; wi < full_words; ++wi) {
        uint64_t w = load_be64(data + wi * 8);
        ones += (uint64_t)popcount64(w);
        /* Compare each bit i with bit i-1 (bit 63 compared against prev_last) */
        uint64_t shifted = (w >> 1) | (prev_last << 63);
        transitions += (uint64_t)popcount64(w ^ shifted);
        prev_last = w & 1ULL;
    }

    uint64_t idx = full_words << 6;
    for (; idx < n_bits; ++idx) {
        uint64_t b = get_bit(data, idx);
        ones += b;
        if (b != prev_last) transitions++;
        prev_last = b;
    }

    double n = (double)n_bits;
    double pi = (double)ones / n;
    if (pi == 0.0 || pi == 1.0) {
        return ok_result(0.0, 0.0, 0.0);
    }

    double vn = (double)transitions + 1.0;
    double denom = 2.0 * sqrt(n) * pi * (1.0 - pi);
    double v = (vn - 2.0 * n * pi * (1.0 - pi)) / denom;
    double p = erfc(fabs(v) * INV_SQRT2);
    double q = 0.5 * erfc(v * INV_SQRT2);
    return ok_result(v, p, q);
}

/* ------------------------------------------------------------------------- */
/* 5.6 游程分布检测 (Runs Distribution Test) — 2021 & 2012                   */
/* ------------------------------------------------------------------------- */
static gmt_result_t runs_dist_impl(const uint8_t *data, uint64_t n_bits, int legacy_2012) {
    if (!data || n_bits < 20) return err_result(GMT_ERR_INVALID);

    int k = 0;
    for (int i = 1; i <= 60; ++i) {
        double ei = ((double)n_bits - (double)i + 3.0) / ldexp(1.0, i + 2);
        if (ei >= 5.0) k = i;
        else break;
    }
    if (k < 2) return err_result(GMT_ERR_INVALID);

    uint64_t b[64];
    uint64_t g[64];
    memset(b, 0, sizeof(b));
    memset(g, 0, sizeof(g));

    uint8_t cur_bit = get_bit(data, 0);
    uint64_t run_len = 0;

    #define RECORD_RUN(bit_val, len_val) do { \
        if (legacy_2012) { \
            if ((len_val) <= (uint64_t)k) { \
                if (bit_val) b[(len_val)]++; else g[(len_val)]++; \
            } \
        } else { \
            int _idx = ((len_val) > (uint64_t)k) ? k : (int)(len_val); \
            if (bit_val) b[_idx]++; else g[_idx]++; \
        } \
    } while (0)

    uint64_t full_bytes = n_bits >> 3;
    for (uint64_t bi = 0; bi < full_bytes; ++bi) {
        uint8_t byte = data[bi];
        if (byte == 0x00U && cur_bit == 0) { run_len += 8; continue; }
        if (byte == 0xFFU && cur_bit == 1) { run_len += 8; continue; }
        for (int s = 7; s >= 0; --s) {
            uint8_t bit = (uint8_t)((byte >> s) & 1U);
            if (bit == cur_bit) {
                run_len++;
            } else {
                RECORD_RUN(cur_bit, run_len);
                cur_bit = bit;
                run_len = 1;
            }
        }
    }
    for (uint64_t i = full_bytes << 3; i < n_bits; ++i) {
        uint8_t bit = get_bit(data, i);
        if (bit == cur_bit) {
            run_len++;
        } else {
            RECORD_RUN(cur_bit, run_len);
            cur_bit = bit;
            run_len = 1;
        }
    }
    RECORD_RUN(cur_bit, run_len);
    #undef RECORD_RUN

    double v = 0.0;
    if (legacy_2012) {
        /* GM/T 0005-2012 Section 4.4.7: compare b_i, g_i directly against e_i */
        for (int i = 1; i <= k; ++i) {
            double ei = ((double)n_bits - (double)i + 3.0) / ldexp(1.0, i + 2);
            double db = (double)b[i] - ei;
            double dg = (double)g[i] - ei;
            v += (db * db + dg * dg) / ei;
        }
    } else {
        /* GM/T 0005-2021 Section 5.6.2: normalize by total runs T */
        uint64_t T = 0;
        for (int i = 1; i <= k; ++i) T += b[i] + g[i];
        if (T == 0) return err_result(GMT_ERR_INVALID);
        for (int i = 1; i <= k; ++i) {
            double ep = (i < k) ? ((double)T / ldexp(1.0, i + 1))
                                : ((double)T / ldexp(1.0, k));
            double db = (double)b[i] - ep;
            double dg = (double)g[i] - ep;
            v += (db * db + dg * dg) / ep;
        }
    }

    double p = gmt_igamc((double)(k - 1), v * 0.5);
    return ok_result(v, p, p);
}

GMT_API gmt_result_t gmt_test_runs_dist(const uint8_t *data, uint64_t n_bits) {
    return runs_dist_impl(data, n_bits, 0);
}

GMT_API gmt_result_t gmt_test_runs_dist_2012(const uint8_t *data, uint64_t n_bits) {
    return runs_dist_impl(data, n_bits, 1);
}

/* ------------------------------------------------------------------------- */
/* 5.7 块内最大游程检测 (Longest Run of Ones / Zeros) — 2021 & 2012          */
/* ------------------------------------------------------------------------- */
static gmt_result_t longest_run_impl(const uint8_t *data, uint64_t n_bits,
                                     int m, int target_bit, int legacy_2012) {
    if (!data || n_bits < 128) return err_result(GMT_ERR_INVALID);

    /* Auto-select m if m <= 0 per Table B.1 */
    if (m <= 0) {
        if (n_bits >= 750000ULL) m = 10000;
        else if (n_bits >= 6272ULL) m = 128;
        else m = 8;
    }

    static const double pi8[4] = {0.2148, 0.3672, 0.2305, 0.1875};
    static const double pi128_2021[6] = {0.1174, 0.2430, 0.2494, 0.1752, 0.1027, 0.1124};
    static const double pi128_2012[6] = {0.1174, 0.2430, 0.2493, 0.1752, 0.1027, 0.1124};
    static const double pi10000_2021[7] = {
        0.086632, 0.208201, 0.248419, 0.193913, 0.121458, 0.068011, 0.073366
    };
    static const double pi10000_2012[7] = {
        0.0882, 0.2092, 0.2483, 0.1933, 0.1208, 0.0675, 0.0727
    };

    int K, min_v;
    const double *pi;
    if (m == 8) {
        K = 3; min_v = 1; pi = pi8;
    } else if (m == 128) {
        K = 5; min_v = 4; pi = legacy_2012 ? pi128_2012 : pi128_2021;
    } else if (m == 10000) {
        K = 6; min_v = 10; pi = legacy_2012 ? pi10000_2012 : pi10000_2021;
    } else {
        return err_result(GMT_ERR_INVALID);
    }

    uint64_t N = n_bits / (uint64_t)m;
    if (N == 0) return err_result(GMT_ERR_INVALID);

    uint64_t nu[8] = {0};
    uint8_t invert = target_bit ? 0x00U : 0xFFU;
    size_t mb = (size_t)(m >> 3); /* 8, 128, 10000 are all multiples of 8 */

    for (uint64_t blk = 0; blk < N; ++blk) {
        const uint8_t *bp = data + blk * mb;
        int cur = 0;
        int best = 0;
        for (size_t i = 0; i < mb; ++i) {
            uint8_t byte = (uint8_t)(bp[i] ^ invert);
            if (byte == 0xFFU) {
                cur += 8;
                if (cur > best) best = cur;
            } else if (byte == 0x00U) {
                cur = 0;
            } else {
                for (int s = 7; s >= 0; --s) {
                    if ((byte >> s) & 1U) {
                        cur++;
                        if (cur > best) best = cur;
                    } else {
                        cur = 0;
                    }
                }
            }
        }
        int bin = best - min_v;
        if (bin < 0) bin = 0;
        if (bin > K) bin = K;
        nu[bin]++;
    }

    double v = 0.0;
    for (int i = 0; i <= K; ++i) {
        double expected = (double)N * pi[i];
        double diff = (double)nu[i] - expected;
        v += (diff * diff) / expected;
    }

    double p = gmt_igamc((double)K * 0.5, v * 0.5);
    return ok_result(v, p, p);
}

GMT_API gmt_result_t gmt_test_longest_run(const uint8_t *data, uint64_t n_bits,
                                          int m, int target_bit) {
    return longest_run_impl(data, n_bits, m, target_bit, 0);
}

GMT_API gmt_result_t gmt_test_longest_run_2012(const uint8_t *data, uint64_t n_bits,
                                               int m, int target_bit) {
    return longest_run_impl(data, n_bits, m, target_bit, 1);
}

/* ------------------------------------------------------------------------- */
/* 5.8 二元推导检测 (Binary Derivative Test)                                 */
/* ------------------------------------------------------------------------- */
GMT_API gmt_result_t gmt_test_binary_deriv(const uint8_t *data, uint64_t n_bits, int k) {
    if (!data || k < 1 || (uint64_t)k >= n_bits) return err_result(GMT_ERR_INVALID);

    uint64_t n_words = (n_bits + 63ULL) >> 6;
    uint64_t *words = (uint64_t *)calloc((size_t)n_words, sizeof(uint64_t));
    if (!words) return err_result(GMT_ERR_NOMEM);

    uint64_t full_bytes = n_bits >> 3;
    uint64_t wi = 0;
    for (; (wi + 1) * 8 <= full_bytes; ++wi) {
        words[wi] = load_be64(data + wi * 8);
    }
    uint64_t tail_byte = wi * 8;
    if (tail_byte < ((n_bits + 7ULL) >> 3)) {
        uint8_t tmp[8] = {0};
        size_t rem_bytes = (size_t)(((n_bits + 7ULL) >> 3) - tail_byte);
        memcpy(tmp, data + tail_byte, rem_bytes);
        words[wi] = load_be64(tmp);
    }

    /* (1 + D)^k mod 2 = prod_{bit b of k is 1} (1 + D^{2^b}) */
    uint64_t cur_len = n_bits;
    for (int bit = 0; (1 << bit) <= k; ++bit) {
        if ((k & (1 << bit)) == 0) continue;
        uint64_t shift = (uint64_t)1ULL << bit;
        uint64_t new_len = cur_len - shift;
        uint64_t new_words = (new_len + 63ULL) >> 6;
        uint64_t ws = shift >> 6;
        int bs = (int)(shift & 63ULL);

        if (bs == 0) {
            for (uint64_t i = 0; i < new_words; ++i) {
                words[i] ^= words[i + ws];
            }
        } else {
            for (uint64_t i = 0; i < new_words; ++i) {
                uint64_t hi = words[i + ws] << bs;
                uint64_t lo = (i + ws + 1 < n_words) ? (words[i + ws + 1] >> (64 - bs)) : 0ULL;
                words[i] ^= (hi | lo);
            }
        }
        cur_len = new_len;
        n_words = new_words;
    }

    uint64_t ones = 0;
    uint64_t full_w = cur_len >> 6;
    for (uint64_t i = 0; i < full_w; ++i) {
        ones += (uint64_t)popcount64(words[i]);
    }
    int rem = (int)(cur_len & 63ULL);
    if (rem > 0) {
        uint64_t mask = ~0ULL << (64 - rem);
        ones += (uint64_t)popcount64(words[full_w] & mask);
    }
    free(words);

    double sn = 2.0 * (double)ones - (double)cur_len;
    double v = sn / sqrt((double)cur_len);
    double p = erfc(fabs(v) * INV_SQRT2);
    double q = 0.5 * erfc(v * INV_SQRT2);
    return ok_result(v, p, q);
}

/* ------------------------------------------------------------------------- */
/* 5.9 自相关检测 (Autocorrelation Test)                                     */
/* ------------------------------------------------------------------------- */
GMT_API gmt_result_t gmt_test_autocorrelation(const uint8_t *data, uint64_t n_bits, int d) {
    if (!data || d < 1 || (uint64_t)d >= n_bits) return err_result(GMT_ERR_INVALID);

    uint64_t len = n_bits - (uint64_t)d;
    uint64_t diff = 0;
    uint64_t byte_shift = (uint64_t)d >> 3;
    int bit_shift = d & 7;

    if (bit_shift == 0) {
        uint64_t full_bytes = len >> 3;
        uint64_t i = 0;
        for (; i + 8 <= full_bytes; i += 8) {
            uint64_t a, b;
            memcpy(&a, data + i, 8);
            memcpy(&b, data + i + byte_shift, 8);
            diff += (uint64_t)popcount64(a ^ b);
        }
        for (; i < full_bytes; ++i) {
            diff += (uint64_t)__builtin_popcount((unsigned)(data[i] ^ data[i + byte_shift]));
        }
        for (uint64_t p = full_bytes << 3; p < len; ++p) {
            diff += (uint64_t)(get_bit(data, p) ^ get_bit(data, p + (uint64_t)d));
        }
    } else {
        uint64_t total_bytes = (n_bits + 7ULL) >> 3;
        uint64_t i = 0;
        for (; i + 8 + byte_shift < total_bytes && (i + 8) * 8 <= len; i += 8) {
            uint64_t a = load_be64(data + i);
            uint64_t b0 = load_be64(data + i + byte_shift);
            uint8_t next_b = data[i + byte_shift + 8];
            uint64_t b = (b0 << bit_shift) | ((uint64_t)next_b >> (8 - bit_shift));
            diff += (uint64_t)popcount64(a ^ b);
        }
        for (uint64_t p = i << 3; p < len; ++p) {
            diff += (uint64_t)(get_bit(data, p) ^ get_bit(data, p + (uint64_t)d));
        }
    }

    double v = 2.0 * ((double)diff - (double)len * 0.5) / sqrt((double)len);
    double p = erfc(fabs(v) * INV_SQRT2);
    double q = 0.5 * erfc(v * INV_SQRT2);
    return ok_result(v, p, q);
}

/* ------------------------------------------------------------------------- */
/* 5.10 矩阵秩检测 (Binary Matrix Rank Test, 32x32)                          */
/* ------------------------------------------------------------------------- */
static int rank_gf2_32(uint32_t rows[32]) {
    int r = 0;
    for (int col = 31; col >= 0 && r < 32; --col) {
        uint32_t mask = 1U << col;
        int pivot = -1;
        for (int i = r; i < 32; ++i) {
            if (rows[i] & mask) { pivot = i; break; }
        }
        if (pivot < 0) continue;
        if (pivot != r) {
            uint32_t tmp = rows[r]; rows[r] = rows[pivot]; rows[pivot] = tmp;
        }
        uint32_t prow = rows[r];
        for (int i = r + 1; i < 32; ++i) {
            if (rows[i] & mask) rows[i] ^= prow;
        }
        r++;
    }
    return r;
}

GMT_API gmt_result_t gmt_test_matrix_rank(const uint8_t *data, uint64_t n_bits) {
    if (!data || n_bits < 1024ULL) return err_result(GMT_ERR_INVALID);
    uint64_t N = n_bits >> 10; /* n_bits / 1024 */
    uint64_t f32 = 0, f31 = 0;

    for (uint64_t i = 0; i < N; ++i) {
        const uint8_t *bp = data + i * 128;
        uint32_t rows[32];
        for (int r = 0; r < 32; ++r) {
            rows[r] = load_be32(bp + r * 4);
        }
        int rk = rank_gf2_32(rows);
        if (rk == 32) f32++;
        else if (rk == 31) f31++;
    }

    uint64_t f_other = N - f32 - f31;
    double dn = (double)N;
    double d1 = (double)f32 - 0.2888 * dn;
    double d2 = (double)f31 - 0.5776 * dn;
    double d3 = (double)f_other - 0.1336 * dn;
    double v = (d1 * d1) / (0.2888 * dn) +
               (d2 * d2) / (0.5776 * dn) +
               (d3 * d3) / (0.1336 * dn);

    double p = gmt_igamc(1.0, v * 0.5);
    return ok_result(v, p, p);
}

/* ------------------------------------------------------------------------- */
/* 5.11 累加和检测 (Cumulative Sums Test)                                    */
/* ------------------------------------------------------------------------- */
GMT_API gmt_result_t gmt_test_cusum(const uint8_t *data, uint64_t n_bits, int backward) {
    if (!data || n_bits == 0) return err_result(GMT_ERR_INVALID);

    int64_t s = 0;
    int64_t max_z = 0;

    if (!backward) {
        uint64_t full_bytes = n_bits >> 3;
        for (uint64_t bi = 0; bi < full_bytes; ++bi) {
            uint8_t byte = data[bi];
            for (int sh = 7; sh >= 0; --sh) {
                s += ((byte >> sh) & 1U) ? 1 : -1;
                int64_t a = s < 0 ? -s : s;
                if (a > max_z) max_z = a;
            }
        }
        for (uint64_t i = full_bytes << 3; i < n_bits; ++i) {
            s += get_bit(data, i) ? 1 : -1;
            int64_t a = s < 0 ? -s : s;
            if (a > max_z) max_z = a;
        }
    } else {
        uint64_t i = n_bits;
        while (i > 0 && (i & 7ULL) != 0) {
            i--;
            s += get_bit(data, i) ? 1 : -1;
            int64_t a = s < 0 ? -s : s;
            if (a > max_z) max_z = a;
        }
        uint64_t full_bytes = i >> 3;
        for (uint64_t bi = full_bytes; bi > 0; --bi) {
            uint8_t byte = data[bi - 1];
            for (int sh = 0; sh < 8; ++sh) {
                s += ((byte >> sh) & 1U) ? 1 : -1;
                int64_t a = s < 0 ? -s : s;
                if (a > max_z) max_z = a;
            }
        }
    }

    if (max_z == 0) return ok_result(0.0, 1.0, 1.0);

    double dn = (double)n_bits;
    double dz = (double)max_z;
    double sqn = sqrt(dn);

    int64_t k_start1 = (int64_t)ceil((-dn / dz + 1.0) / 4.0);
    int64_t k_end    = (int64_t)floor((dn / dz - 1.0) / 4.0);
    int64_t k_start2 = (int64_t)ceil((-dn / dz - 3.0) / 4.0);

    double sum1 = 0.0;
    for (int64_t k = k_start1; k <= k_end; ++k) {
        double a = (double)(4 * k + 1) * dz / sqn;
        double b = (double)(4 * k - 1) * dz / sqn;
        sum1 += gmt_normal_cdf(a) - gmt_normal_cdf(b);
    }

    double sum2 = 0.0;
    for (int64_t k = k_start2; k <= k_end; ++k) {
        double a = (double)(4 * k + 3) * dz / sqn;
        double b = (double)(4 * k + 1) * dz / sqn;
        sum2 += gmt_normal_cdf(a) - gmt_normal_cdf(b);
    }

    double p = 1.0 - sum1 + sum2;
    return ok_result(dz, p, p);
}

/* ------------------------------------------------------------------------- */
/* 5.12 近似熵检测 (Approximate Entropy Test)                                */
/* ------------------------------------------------------------------------- */
GMT_API gmt_result_t gmt_test_approx_entropy(const uint8_t *data, uint64_t n_bits, int m) {
    if (!data || m < 1 || m > 20 || n_bits < (uint64_t)(m + 1)) return err_result(GMT_ERR_INVALID);

    /* Count (m+1)-bit patterns once; derive m-bit counts by merging pairs! */
    uint64_t *cnt = count_cyclic_patterns(data, n_bits, m + 1);
    if (!cnt) return err_result(GMT_ERR_NOMEM);

    double inv_n = 1.0 / (double)n_bits;
    size_t size_m1 = (size_t)1U << (m + 1);
    double phi_m1 = 0.0;
    for (size_t i = 0; i < size_m1; ++i) {
        if (cnt[i] > 0) {
            double c = (double)cnt[i] * inv_n;
            phi_m1 += c * log(c);
        }
    }

    size_t size_m = (size_t)1U << m;
    double phi_m = 0.0;
    for (size_t i = 0; i < size_m; ++i) {
        uint64_t cm = cnt[2 * i] + cnt[2 * i + 1];
        if (cm > 0) {
            double c = (double)cm * inv_n;
            phi_m += c * log(c);
        }
    }
    free(cnt);

    double apen = phi_m - phi_m1;
    double v = 2.0 * (double)n_bits * (log(2.0) - apen);
    if (v < 0.0) v = 0.0;
    double p = gmt_igamc(ldexp(1.0, m - 1), v * 0.5);
    return ok_result(v, p, p);
}

/* ------------------------------------------------------------------------- */
/* 5.13 线性复杂度检测 (Linear Complexity Test — Bit-packed Berlekamp-Massey)*/
/* ------------------------------------------------------------------------- */
static inline void shl1_words(uint64_t *w, int n_words) {
    uint64_t carry = 0;
    for (int i = 0; i < n_words; ++i) {
        uint64_t next_carry = w[i] >> 63;
        w[i] = (w[i] << 1) | carry;
        carry = next_carry;
    }
}

static int berlekamp_massey_gf2(const uint8_t *data, uint64_t start_bit, int m,
                                uint64_t *C, uint64_t *B_sh, uint64_t *S_rev, uint64_t *T,
                                int n_words) {
    memset(C, 0, (size_t)n_words * sizeof(uint64_t));
    memset(B_sh, 0, (size_t)n_words * sizeof(uint64_t));
    memset(S_rev, 0, (size_t)n_words * sizeof(uint64_t));

    C[0] = 1ULL;
    B_sh[0] = 2ULL; /* B = 1, shifted left by 1 */
    int L = 0;

    for (int N = 0; N < m; ++N) {
        uint64_t bit = get_bit(data, start_bit + (uint64_t)N);
        int active_w = (N >> 6) + 1;
        if (active_w > n_words) active_w = n_words;

        shl1_words(S_rev, active_w);
        S_rev[0] |= bit;

        int cw = (L >> 6) + 1;
        if (cw > active_w) cw = active_w;
        uint64_t acc = 0;
        for (int i = 0; i < cw; ++i) {
            acc ^= (C[i] & S_rev[i]);
        }

        if (parity64(acc)) {
            int upd_w = ((N + 1) >> 6) + 1;
            if (upd_w > n_words) upd_w = n_words;
            if (2 * L <= N) {
                memcpy(T, C, (size_t)upd_w * sizeof(uint64_t));
                for (int i = 0; i < upd_w; ++i) C[i] ^= B_sh[i];
                L = N + 1 - L;
                memcpy(B_sh, T, (size_t)upd_w * sizeof(uint64_t));
            } else {
                for (int i = 0; i < upd_w; ++i) C[i] ^= B_sh[i];
            }
        }
        int bw = ((N + 2) >> 6) + 1;
        if (bw > n_words) bw = n_words;
        shl1_words(B_sh, bw);
    }
    return L;
}

GMT_API gmt_result_t gmt_test_linear_complexity(const uint8_t *data, uint64_t n_bits, int m) {
    if (!data || m <= 0 || n_bits < (uint64_t)m) return err_result(GMT_ERR_INVALID);
    uint64_t N = n_bits / (uint64_t)m;
    int n_words = (m >> 6) + 1;

    uint64_t *buf = (uint64_t *)malloc((size_t)(4 * n_words) * sizeof(uint64_t));
    if (!buf) return err_result(GMT_ERR_NOMEM);
    uint64_t *C     = buf;
    uint64_t *B_sh  = buf + n_words;
    uint64_t *S_rev = buf + 2 * n_words;
    uint64_t *T     = buf + 3 * n_words;

    double sign_m1 = (m & 1) ? 1.0 : -1.0; /* (-1)^{m+1} */
    double sign_m  = (m & 1) ? -1.0 : 1.0; /* (-1)^m */
    double corr = (m < 1075) ? ldexp((double)m / 3.0 + 2.0 / 9.0, -m) : 0.0;
    double mu = (double)m * 0.5 + (9.0 + sign_m1) / 36.0 - corr;

    uint64_t nu[7] = {0};
    for (uint64_t i = 0; i < N; ++i) {
        int Li = berlekamp_massey_gf2(data, i * (uint64_t)m, m, C, B_sh, S_rev, T, n_words);
        double Ti = sign_m * ((double)Li - mu) + 2.0 / 9.0;
        if (Ti <= -2.5) nu[0]++;
        else if (Ti <= -1.5) nu[1]++;
        else if (Ti <= -0.5) nu[2]++;
        else if (Ti <=  0.5) nu[3]++;
        else if (Ti <=  1.5) nu[4]++;
        else if (Ti <=  2.5) nu[5]++;
        else nu[6]++;
    }
    free(buf);

    static const double pi[7] = {
        0.010417, 0.031250, 0.125, 0.500, 0.250, 0.062500, 0.020833
    };
    double v = 0.0;
    for (int i = 0; i < 7; ++i) {
        double expected = (double)N * pi[i];
        double diff = (double)nu[i] - expected;
        v += (diff * diff) / expected;
    }

    double p = gmt_igamc(3.0, v * 0.5);
    return ok_result(v, p, p);
}

/* ------------------------------------------------------------------------- */
/* 5.14 Maurer 通用统计检测 (Maurer's Universal Statistical Test)            */
/* ------------------------------------------------------------------------- */
static void maurer_moments(int L, double *out_mean, double *out_var) {
    /*
     * For L = 6..16: NIST SP 800-22 / Maurer (1992) standard reference values,
     * which match GM/T 0005-2021 Appendix C.14 to all 6 decimal digits.
     * For L = 1..5: exact geometric series values per Appendix B.14.
     */
    static const double mean_tbl[17] = {
        0.0,
        0.7326495,  /* L=1 */
        1.5374383,  /* L=2 */
        2.4016068,  /* L=3 */
        3.3112247,  /* L=4 */
        4.2534266,  /* L=5 */
        5.2177052,  /* L=6 */
        6.1962507,  /* L=7 */
        7.1836656,  /* L=8 */
        8.1764248,  /* L=9 */
        9.1723243,  /* L=10 */
        10.170032,  /* L=11 */
        11.168765,  /* L=12 */
        12.168070,  /* L=13 */
        13.167693,  /* L=14 */
        14.167488,  /* L=15 */
        15.167379   /* L=16 */
    };
    static const double var_tbl[17] = {
        0.0,
        0.690,  /* L=1 */
        1.338,  /* L=2 */
        1.901,  /* L=3 */
        2.358,  /* L=4 */
        2.705,  /* L=5 */
        2.954,  /* L=6 */
        3.125,  /* L=7 */
        3.238,  /* L=8 */
        3.311,  /* L=9 */
        3.356,  /* L=10 */
        3.384,  /* L=11 */
        3.401,  /* L=12 */
        3.410,  /* L=13 */
        3.416,  /* L=14 */
        3.419,  /* L=15 */
        3.421   /* L=16 */
    };
    *out_mean = mean_tbl[L];
    *out_var  = var_tbl[L];
}

GMT_API gmt_result_t gmt_test_maurer(const uint8_t *data, uint64_t n_bits, int L, int Q) {
    if (!data) return err_result(GMT_ERR_INVALID);

    /* Auto-select L if L <= 0 */
    if (L <= 0) {
        if (n_bits >= 904960ULL) L = 7;
        else if (n_bits >= 387840ULL) L = 6;
        else return err_result(GMT_ERR_INVALID);
    }
    if (L < 1 || L > 16) return err_result(GMT_ERR_INVALID);
    if (Q <= 0) Q = 10 * (1 << L);

    uint64_t total_blocks = n_bits / (uint64_t)L;
    if (total_blocks <= (uint64_t)Q) return err_result(GMT_ERR_INVALID);
    uint64_t K = total_blocks - (uint64_t)Q;

    size_t tbl_size = (size_t)1U << L;
    uint64_t *T = (uint64_t *)calloc(tbl_size, sizeof(uint64_t));
    if (!T) return err_result(GMT_ERR_NOMEM);

    uint64_t pos = 0;
    for (uint64_t i = 1; i <= (uint64_t)Q; ++i) {
        uint32_t j = read_bits(data, pos, L);
        pos += (uint64_t)L;
        T[j] = i;
    }

    double sum = 0.0;
    for (uint64_t i = (uint64_t)Q + 1; i <= total_blocks; ++i) {
        uint32_t j = read_bits(data, pos, L);
        pos += (uint64_t)L;
        sum += log2((double)(i - T[j]));
        T[j] = i;
    }
    free(T);

    double expected, variance;
    maurer_moments(L, &expected, &variance);
    double c = 0.7 - 0.8 / (double)L + (4.0 + 32.0 / (double)L) * pow((double)K, -3.0 / (double)L) / 15.0;
    double sigma = c * sqrt(variance / (double)K);
    double fn = sum / (double)K;
    double v = (fn - expected) / sigma;
    double p = erfc(fabs(v) * INV_SQRT2);
    double q = 0.5 * erfc(v * INV_SQRT2);
    return ok_result(v, p, q);
}

/* ------------------------------------------------------------------------- */
/* 5.15 离散傅立叶检测 (DFT / Spectral Test) — 2021 & 2012                   */
/* ------------------------------------------------------------------------- */
static gmt_result_t dft_impl(const uint8_t *data, uint64_t n_bits, int legacy_2012) {
    if (!data || n_bits < 2) return err_result(GMT_ERR_INVALID);

    double dn = (double)n_bits;
    double threshold = sqrt(2.995732274 * dn);
    uint64_t n1 = 0;
    if (gmt_dft_count_below(data, (size_t)n_bits, threshold, &n1) != 0) {
        return err_result(GMT_ERR_NOMEM);
    }

    double n0 = 0.95 * dn * 0.5;
    /* 2012 Section 4.4.16 uses n/4; 2021 Section 5.15.2 uses n/3.8 */
    double denom_div = legacy_2012 ? 4.0 : 3.8;
    double v = ((double)n1 - n0) / sqrt(0.95 * 0.05 * dn / denom_div);
    double p = erfc(fabs(v) * INV_SQRT2);
    double q = 0.5 * erfc(v * INV_SQRT2);
    return ok_result(v, p, q);
}

GMT_API gmt_result_t gmt_test_dft(const uint8_t *data, uint64_t n_bits) {
    return dft_impl(data, n_bits, 0);
}

GMT_API gmt_result_t gmt_test_dft_2012(const uint8_t *data, uint64_t n_bits) {
    return dft_impl(data, n_bits, 1);
}

/* ------------------------------------------------------------------------- */
/* Batch dispatcher                                                          */
/* ------------------------------------------------------------------------- */
GMT_API int gmt_run_tasks(const uint8_t *data, uint64_t n_bits,
                          const gmt_task_t *tasks, int n_tasks,
                          gmt_result_t *results) {
    if (!data || !tasks || !results || n_tasks <= 0) return GMT_ERR_INVALID;
    for (int i = 0; i < n_tasks; ++i) {
        int id = tasks[i].test_id;
        int p1 = tasks[i].param1;
        int p2 = tasks[i].param2;
        switch (id) {
            case GMT_TEST_MONOBIT:           results[i] = gmt_test_monobit(data, n_bits); break;
            case GMT_TEST_BLOCK_FREQ:        results[i] = gmt_test_block_freq(data, n_bits, p1); break;
            case GMT_TEST_POKER:             results[i] = gmt_test_poker(data, n_bits, p1); break;
            case GMT_TEST_SERIAL:            results[i] = gmt_test_serial(data, n_bits, p1); break;
            case GMT_TEST_RUNS:              results[i] = gmt_test_runs(data, n_bits); break;
            case GMT_TEST_RUNS_DIST:         results[i] = gmt_test_runs_dist(data, n_bits); break;
            case GMT_TEST_LONGEST_RUN:       results[i] = gmt_test_longest_run(data, n_bits, p1, p2); break;
            case GMT_TEST_BINARY_DERIV:      results[i] = gmt_test_binary_deriv(data, n_bits, p1); break;
            case GMT_TEST_AUTOCORRELATION:   results[i] = gmt_test_autocorrelation(data, n_bits, p1); break;
            case GMT_TEST_MATRIX_RANK:       results[i] = gmt_test_matrix_rank(data, n_bits); break;
            case GMT_TEST_CUSUM:             results[i] = gmt_test_cusum(data, n_bits, p1); break;
            case GMT_TEST_APPROX_ENTROPY:    results[i] = gmt_test_approx_entropy(data, n_bits, p1); break;
            case GMT_TEST_LINEAR_COMPLEXITY: results[i] = gmt_test_linear_complexity(data, n_bits, p1); break;
            case GMT_TEST_MAURER:            results[i] = gmt_test_maurer(data, n_bits, p1, p2); break;
            case GMT_TEST_DFT:               results[i] = gmt_test_dft(data, n_bits); break;
            case GMT_TEST_RUNS_DIST_2012:    results[i] = gmt_test_runs_dist_2012(data, n_bits); break;
            case GMT_TEST_LONGEST_RUN_2012:  results[i] = gmt_test_longest_run_2012(data, n_bits, p1, p2); break;
            case GMT_TEST_DFT_2012:          results[i] = gmt_test_dft_2012(data, n_bits); break;
            default:                         results[i] = err_result(GMT_ERR_INVALID); break;
        }
    }
    return GMT_OK;
}

/* ------------------------------------------------------------------------- */
/* Chapter 6.3 uniformity test                                               */
/* ------------------------------------------------------------------------- */
GMT_API double gmt_uniformity_pt(const uint64_t *bins, int k, double *out_v) {
    if (!bins || k < 2) return 0.0;
    uint64_t total = 0;
    for (int i = 0; i < k; ++i) total += bins[i];
    if (total == 0) return 0.0;
    double expected = (double)total / (double)k;
    double v = 0.0;
    for (int i = 0; i < k; ++i) {
        double d = (double)bins[i] - expected;
        v += (d * d) / expected;
    }
    if (out_v) *out_v = v;
    return gmt_igamc((double)(k - 1) * 0.5, v * 0.5);
}
