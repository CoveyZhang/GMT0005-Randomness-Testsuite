/*
 * Thread-safe, zero-dependency, arbitrary-length FFT for GM/T 0005-2021 DFT test.
 * Uses Stockham auto-sort mixed-radix (radices 5, 4, 3, 2) with Bluestein fallback
 * for any remaining prime factors, plus a half-length real-to-complex wrapper when n is even.
 */
#include <math.h>
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#ifndef M_PI
#define M_PI 3.14159265358979323846264338327950288
#endif

typedef struct {
    double re;
    double im;
} cpx_t;

static inline cpx_t cpx_add(cpx_t a, cpx_t b) { return (cpx_t){a.re + b.re, a.im + b.im}; }
static inline cpx_t cpx_sub(cpx_t a, cpx_t b) { return (cpx_t){a.re - b.re, a.im - b.im}; }
static inline cpx_t cpx_mul(cpx_t a, cpx_t b) {
    return (cpx_t){a.re * b.re - a.im * b.im, a.re * b.im + a.im * b.re};
}

/* Forward-only (sign = -1) or inverse-unscaled (sign = +1) radix-2 Cooley-Tukey for power of 2 */
static void fft_radix2_inplace(cpx_t *a, size_t n, int sign) {
    for (size_t i = 1, j = 0; i < n; ++i) {
        size_t bit = n >> 1;
        for (; j & bit; bit >>= 1) j ^= bit;
        j ^= bit;
        if (i < j) {
            cpx_t t = a[i]; a[i] = a[j]; a[j] = t;
        }
    }
    for (size_t len = 2; len <= n; len <<= 1) {
        double ang = (double)sign * 2.0 * M_PI / (double)len;
        size_t half = len >> 1;
        for (size_t i = 0; i < n; i += len) {
            for (size_t j = 0; j < half; ++j) {
                double th = ang * (double)j;
                cpx_t w = {cos(th), sin(th)};
                cpx_t u = a[i + j];
                cpx_t v = cpx_mul(a[i + j + half], w);
                a[i + j]        = cpx_add(u, v);
                a[i + j + half] = cpx_sub(u, v);
            }
        }
    }
}

/* Bluestein's algorithm for arbitrary n >= 2, sign = -1 forward, +1 inverse (unscaled) */
static int fft_bluestein_vec(cpx_t *a, size_t n, int sign) {
    size_t m = 1;
    while (m < 2 * n - 1) m <<= 1;

    cpx_t *chirp = (cpx_t *)malloc(n * sizeof(cpx_t));
    cpx_t *fa    = (cpx_t *)calloc(m, sizeof(cpx_t));
    cpx_t *fb    = (cpx_t *)calloc(m, sizeof(cpx_t));
    if (!chirp || !fa || !fb) {
        free(chirp); free(fa); free(fb);
        return -1;
    }

    uint64_t mod2n = 2ULL * (uint64_t)n;
    for (size_t k = 0; k < n; ++k) {
        uint64_t k2 = ((uint64_t)k * (uint64_t)k) % mod2n;
        double ang = (double)sign * M_PI * (double)k2 / (double)n;
        chirp[k].re = cos(ang);
        chirp[k].im = sin(ang);
    }

    for (size_t k = 0; k < n; ++k) {
        fa[k] = cpx_mul(a[k], chirp[k]);
    }
    fb[0] = (cpx_t){chirp[0].re, -chirp[0].im};
    for (size_t k = 1; k < n; ++k) {
        cpx_t cconj = {chirp[k].re, -chirp[k].im};
        fb[k] = cconj;
        fb[m - k] = cconj;
    }

    fft_radix2_inplace(fa, m, -1);
    fft_radix2_inplace(fb, m, -1);
    for (size_t k = 0; k < m; ++k) {
        fa[k] = cpx_mul(fa[k], fb[k]);
    }
    fft_radix2_inplace(fa, m, +1);

    double inv_m = 1.0 / (double)m;
    for (size_t k = 0; k < n; ++k) {
        cpx_t v = {fa[k].re * inv_m, fa[k].im * inv_m};
        a[k] = cpx_mul(v, chirp[k]);
    }

    free(chirp); free(fa); free(fb);
    return 0;
}

/*
 * Stockham auto-sort complex forward DFT (sign = -1):
 *   out[k] = sum_{j=0}^{n-1} in[j] * exp(-2*pi*i*j*k/n)
 * `a` contains input on entry; after return, the result is in `a` or `b` (returns pointer).
 * Returns NULL on OOM.
 */
static cpx_t *fft_complex_forward(cpx_t *a, cpx_t *b, size_t n) {
    if (n <= 1) return a;

    size_t s = 1;
    size_t m = n;
    cpx_t *src = a;
    cpx_t *dst = b;

    const double c5_1 =  0.30901699437494742410; /* cos(2*pi/5) */
    const double s5_1 =  0.95105651629515357212; /* sin(2*pi/5) */
    const double c5_2 = -0.80901699437494742410; /* cos(4*pi/5) */
    const double s5_2 =  0.58778525229247312917; /* sin(4*pi/5) */
    const double c3   = -0.5;
    const double s3   =  0.86602540378443864676; /* sin(2*pi/3) */

    cpx_t *tw = (cpx_t *)malloc((n / 2 + 1) * sizeof(cpx_t));
    if (!tw) return NULL;

    while (m > 1) {
        if ((m & 3) == 0) {
            size_t m1 = m >> 2;
            size_t s4 = s << 2;
            double base_ang = -2.0 * M_PI / (double)s4;
            if (s > 1) {
                for (size_t k = 0; k < s; ++k) {
                    double th = base_ang * (double)k;
                    tw[k] = (cpx_t){cos(th), sin(th)};
                }
            }
            for (size_t p = 0; p < m1; ++p) {
                const cpx_t *in0 = src + (p + 0 * m1) * s;
                const cpx_t *in1 = src + (p + 1 * m1) * s;
                const cpx_t *in2 = src + (p + 2 * m1) * s;
                const cpx_t *in3 = src + (p + 3 * m1) * s;
                cpx_t *out = dst + p * s4;
                for (size_t k = 0; k < s; ++k) {
                    cpx_t x0 = in0[k];
                    cpx_t x1 = in1[k];
                    cpx_t x2 = in2[k];
                    cpx_t x3 = in3[k];
                    if (k > 0) {
                        cpx_t w1 = tw[k];
                        cpx_t w2 = {w1.re * w1.re - w1.im * w1.im, 2.0 * w1.re * w1.im};
                        cpx_t w3 = cpx_mul(w2, w1);
                        x1 = cpx_mul(x1, w1);
                        x2 = cpx_mul(x2, w2);
                        x3 = cpx_mul(x3, w3);
                    }
                    cpx_t t0 = cpx_add(x0, x2);
                    cpx_t t1 = cpx_sub(x0, x2);
                    cpx_t t2 = cpx_add(x1, x3);
                    cpx_t t3 = cpx_sub(x1, x3);
                    /* -i * t3 = (t3.im, -t3.re) */
                    out[k + 0 * s] = cpx_add(t0, t2);
                    out[k + 1 * s] = (cpx_t){t1.re + t3.im, t1.im - t3.re};
                    out[k + 2 * s] = cpx_sub(t0, t2);
                    out[k + 3 * s] = (cpx_t){t1.re - t3.im, t1.im + t3.re};
                }
            }
            m = m1; s = s4;
            cpx_t *tmp = src; src = dst; dst = tmp;
        } else if ((m & 1) == 0) {
            size_t m1 = m >> 1;
            size_t s2 = s << 1;
            double base_ang = -2.0 * M_PI / (double)s2;
            if (s > 1) {
                for (size_t k = 0; k < s; ++k) {
                    double th = base_ang * (double)k;
                    tw[k] = (cpx_t){cos(th), sin(th)};
                }
            }
            for (size_t p = 0; p < m1; ++p) {
                const cpx_t *in0 = src + p * s;
                const cpx_t *in1 = src + (p + m1) * s;
                cpx_t *out = dst + p * s2;
                for (size_t k = 0; k < s; ++k) {
                    cpx_t x0 = in0[k];
                    cpx_t x1 = in1[k];
                    if (k > 0) {
                        x1 = cpx_mul(x1, tw[k]);
                    }
                    out[k]     = cpx_add(x0, x1);
                    out[k + s] = cpx_sub(x0, x1);
                }
            }
            m = m1; s = s2;
            cpx_t *tmp = src; src = dst; dst = tmp;
        } else if (m % 5 == 0) {
            size_t m1 = m / 5;
            size_t s5 = s * 5;
            double base_ang = -2.0 * M_PI / (double)s5;
            if (s > 1) {
                for (size_t k = 0; k < s; ++k) {
                    double th = base_ang * (double)k;
                    tw[k] = (cpx_t){cos(th), sin(th)};
                }
            }
            for (size_t p = 0; p < m1; ++p) {
                const cpx_t *in0 = src + (p + 0 * m1) * s;
                const cpx_t *in1 = src + (p + 1 * m1) * s;
                const cpx_t *in2 = src + (p + 2 * m1) * s;
                const cpx_t *in3 = src + (p + 3 * m1) * s;
                const cpx_t *in4 = src + (p + 4 * m1) * s;
                cpx_t *out = dst + p * s5;
                for (size_t k = 0; k < s; ++k) {
                    cpx_t x0 = in0[k];
                    cpx_t x1 = in1[k];
                    cpx_t x2 = in2[k];
                    cpx_t x3 = in3[k];
                    cpx_t x4 = in4[k];
                    if (k > 0) {
                        cpx_t w1 = tw[k];
                        cpx_t w2 = cpx_mul(w1, w1);
                        cpx_t w3 = cpx_mul(w2, w1);
                        cpx_t w4 = cpx_mul(w2, w2);
                        x1 = cpx_mul(x1, w1);
                        x2 = cpx_mul(x2, w2);
                        x3 = cpx_mul(x3, w3);
                        x4 = cpx_mul(x4, w4);
                    }
                    cpx_t t1 = cpx_add(x1, x4);
                    cpx_t t2 = cpx_add(x2, x3);
                    cpx_t t3 = cpx_sub(x1, x4);
                    cpx_t t4 = cpx_sub(x2, x3);

                    out[k + 0 * s] = cpx_add(x0, cpx_add(t1, t2));

                    double r1 = x0.re + c5_1 * t1.re + c5_2 * t2.re;
                    double i1 = x0.im + c5_1 * t1.im + c5_2 * t2.im;
                    double r2 = x0.re + c5_2 * t1.re + c5_1 * t2.re;
                    double i2 = x0.im + c5_2 * t1.im + c5_1 * t2.im;

                    double u1 = s5_1 * t3.re + s5_2 * t4.re;
                    double v1 = s5_1 * t3.im + s5_2 * t4.im;
                    double u2 = s5_2 * t3.re - s5_1 * t4.re;
                    double v2 = s5_2 * t3.im - s5_1 * t4.im;

                    /* -i * (u + i*v) = (v, -u) */
                    out[k + 1 * s] = (cpx_t){r1 + v1, i1 - u1};
                    out[k + 4 * s] = (cpx_t){r1 - v1, i1 + u1};
                    out[k + 2 * s] = (cpx_t){r2 + v2, i2 - u2};
                    out[k + 3 * s] = (cpx_t){r2 - v2, i2 + u2};
                }
            }
            m = m1; s = s5;
            cpx_t *tmp = src; src = dst; dst = tmp;
        } else if (m % 3 == 0) {
            size_t m1 = m / 3;
            size_t s3_stride = s * 3;
            double base_ang = -2.0 * M_PI / (double)s3_stride;
            if (s > 1) {
                for (size_t k = 0; k < s; ++k) {
                    double th = base_ang * (double)k;
                    tw[k] = (cpx_t){cos(th), sin(th)};
                }
            }
            for (size_t p = 0; p < m1; ++p) {
                const cpx_t *in0 = src + (p + 0 * m1) * s;
                const cpx_t *in1 = src + (p + 1 * m1) * s;
                const cpx_t *in2 = src + (p + 2 * m1) * s;
                cpx_t *out = dst + p * s3_stride;
                for (size_t k = 0; k < s; ++k) {
                    cpx_t x0 = in0[k];
                    cpx_t x1 = in1[k];
                    cpx_t x2 = in2[k];
                    if (k > 0) {
                        cpx_t w1 = tw[k];
                        cpx_t w2 = cpx_mul(w1, w1);
                        x1 = cpx_mul(x1, w1);
                        x2 = cpx_mul(x2, w2);
                    }
                    cpx_t t1 = cpx_add(x1, x2);
                    cpx_t t2 = cpx_sub(x1, x2);
                    out[k + 0 * s] = cpx_add(x0, t1);
                    double mr = x0.re + c3 * t1.re;
                    double mi = x0.im + c3 * t1.im;
                    double ur = s3 * t2.re;
                    double ui = s3 * t2.im;
                    out[k + 1 * s] = (cpx_t){mr + ui, mi - ur};
                    out[k + 2 * s] = (cpx_t){mr - ui, mi + ur};
                }
            }
            m = m1; s = s3_stride;
            cpx_t *tmp = src; src = dst; dst = tmp;
        } else {
            /* Remaining factor m has no factors in {2,3,5}: apply Bluestein of length m */
            size_t r = m;
            size_t sr = s * r;
            cpx_t *vec = (cpx_t *)malloc(r * sizeof(cpx_t));
            if (!vec) { free(tw); return NULL; }
            double base_ang = -2.0 * M_PI / (double)sr;
            for (size_t k = 0; k < s; ++k) {
                for (size_t j = 0; j < r; ++j) {
                    cpx_t x = src[j * s + k];
                    if (k > 0 && j > 0) {
                        double th = base_ang * (double)(j * k);
                        cpx_t w = {cos(th), sin(th)};
                        x = cpx_mul(x, w);
                    }
                    vec[j] = x;
                }
                if (fft_bluestein_vec(vec, r, -1) != 0) {
                    free(vec); free(tw);
                    return NULL;
                }
                for (size_t j = 0; j < r; ++j) {
                    dst[j * s + k] = vec[j];
                }
            }
            free(vec);
            m = 1; s = sr;
            cpx_t *tmp = src; src = dst; dst = tmp;
        }
    }
    free(tw);
    return src;
}

/*
 * Computes the count N1 of DFT coefficients j in [0, n/2 - 1] with |f_j| < threshold,
 * for binary sequence packed MSB-first into `data` (mapped 0 -> -1, 1 -> +1).
 * Returns 0 on success, -1 on allocation failure.
 */
int gmt_dft_count_below(const uint8_t *data, size_t n, double threshold, uint64_t *out_n1) {
    size_t half = n / 2;
    double thresh2 = threshold * threshold;
    uint64_t count = 0;

    if ((n & 1) == 0 && n >= 2) {
        size_t M = half;
        cpx_t *a = (cpx_t *)malloc(M * sizeof(cpx_t));
        cpx_t *b = (cpx_t *)malloc(M * sizeof(cpx_t));
        if (!a || !b) { free(a); free(b); return -1; }

        for (size_t k = 0; k < M; ++k) {
            size_t i0 = 2 * k;
            size_t i1 = i0 + 1;
            int b0 = (data[i0 >> 3] >> (7 - (i0 & 7))) & 1;
            int b1 = (data[i1 >> 3] >> (7 - (i1 & 7))) & 1;
            a[k].re = b0 ? 1.0 : -1.0;
            a[k].im = b1 ? 1.0 : -1.0;
        }

        cpx_t *Z = fft_complex_forward(a, b, M);
        if (!Z) { free(a); free(b); return -1; }

        /* k = 0 */
        double x0 = Z[0].re + Z[0].im;
        if (x0 * x0 < thresh2) count++;

        double base_ang = -2.0 * M_PI / (double)n;
        for (size_t k = 1; k < M; ++k) {
            cpx_t zk = Z[k];
            cpx_t zm = {Z[M - k].re, -Z[M - k].im};
            cpx_t E  = {0.5 * (zk.re + zm.re), 0.5 * (zk.im + zm.im)};
            cpx_t O  = {0.5 * (zk.im - zm.im), -0.5 * (zk.re - zm.re)};
            double th = base_ang * (double)k;
            cpx_t w  = {cos(th), sin(th)};
            cpx_t wo = cpx_mul(w, O);
            double xr = E.re + wo.re;
            double xi = E.im + wo.im;
            if (xr * xr + xi * xi < thresh2) count++;
        }

        free(a); free(b);
    } else {
        cpx_t *a = (cpx_t *)malloc(n * sizeof(cpx_t));
        cpx_t *b = (cpx_t *)malloc(n * sizeof(cpx_t));
        if (!a || !b) { free(a); free(b); return -1; }

        for (size_t i = 0; i < n; ++i) {
            int bit = (data[i >> 3] >> (7 - (i & 7))) & 1;
            a[i].re = bit ? 1.0 : -1.0;
            a[i].im = 0.0;
        }

        cpx_t *X = fft_complex_forward(a, b, n);
        if (!X) { free(a); free(b); return -1; }

        for (size_t k = 0; k < half; ++k) {
            double xr = X[k].re;
            double xi = X[k].im;
            if (xr * xr + xi * xi < thresh2) count++;
        }

        free(a); free(b);
    }

    *out_n1 = count;
    return 0;
}
