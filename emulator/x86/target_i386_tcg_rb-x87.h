/* SPDX-License-Identifier: LGPL-2.1-or-later */
/*
 * Short paths for ordinary x87 operands. Keep an exact integer significand
 * until the guest precision and direction are applied. No host FP state.
 * On false the caller must use SoftFloat, with its inputs and flags intact.
 */
#ifndef I386_TCG_RB_X87_H
#define I386_TCG_RB_X87_H

#if defined(__x86_64__) && defined(__SIZEOF_INT128__)

static inline bool rb_flds(CPUX86State *env, floatx80 *dst, uint32_t val)
{
    unsigned exp = (val >> 23) & 255;
    unsigned sign = (val >> 16) & 0x8000;

    if (likely(exp - 1 < 254)) {
        uint64_t mant = (val & 0x7fffff) | 0x800000;
        *dst = make_floatx80(sign | (exp + EXPBIAS - 127), mant << 40);
    } else if ((val << 1) == 0) {
        *dst = make_floatx80(sign, 0);
    } else {
        return false;
    }
    fpu_set_exception(env, 0);
    return true;
}

/*
 * The leading bit of sig is at bit 127. Discard 0, 11 or 40 bits of
 * the upper word for 64-, 53- or 24-bit results. The tail needs only
 * the round bit and whether any less significant bit is set.
 */
static inline bool rb_round(CPUX86State *env, floatx80 *dst, unsigned sign,
                            unsigned exp, __uint128_t sig, unsigned drop)
{
    uint64_t hi = sig >> 64;
    uint64_t lo = sig;
    uint64_t ulp = UINT64_C(1) << drop;
    uint64_t tail = drop ? (hi << (64 - drop)) | (lo != 0) : lo;
    uint64_t mant = hi & -ulp;

    if (tail) {
        bool up;

        switch (env->fp_status.float_rounding_mode) {
        case float_round_nearest_even:
            up = tail > (UINT64_C(1) << 63) ||
                 (tail == (UINT64_C(1) << 63) && (hi & ulp));
            break;
        case float_round_down:
            up = sign != 0;
            break;
        case float_round_up:
            up = sign == 0;
            break;
        case float_round_to_zero:
            up = false;
            break;
        default:
            return false;
        }
        if (up && !(mant += ulp)) {
            mant = UINT64_C(1) << 63;
            exp++;
        }
        float_raise(float_flag_inexact, &env->fp_status);
    }
    fpu_set_exception(env, tail ? FPUS_PE : 0);
    *dst = make_floatx80(sign | exp, mant);
    return true;
}

static inline bool rb_fsts(CPUX86State *env, floatx80 a, uint32_t *val)
{
    unsigned exp = (a.high & 0x7fff) - EXPBIAS + 127;
    floatx80 r;

    /* Leave room for a rounding carry, and exclude unsupported encodings. */
    if (unlikely(exp - 1 >= 253 || !(a.low >> 63))) {
        return false;
    }
    if (!rb_round(env, &r, a.high & 0x8000, exp, (__uint128_t)a.low << 64, 40)) {
        return false;
    }
    *val = ((uint32_t)(r.high & 0x8000) << 16) |
           ((r.high & 255) << 23) | ((r.low >> 40) & 0x7fffff);
    return true;
}

typedef enum {
    RB_FADD, RB_FSUB, RB_FMUL
} RBFpOp;

static inline bool rb_binary(CPUX86State *env, floatx80 *dst, floatx80 a,
                             floatx80 b, RBFpOp op)
{
    unsigned ea = a.high & 0x7fff;
    unsigned eb = b.high & 0x7fff;
    unsigned sa = a.high & 0x8000;
    unsigned sb = (b.high & 0x8000) ^ (op == RB_FSUB ? 0x8000 : 0);
    unsigned exp, sign, drop;
    __uint128_t sig;

    /*
     * Normal inputs with biased exponents in [0x2000,0x5ffd]. Even
     * a product with normalization and a rounding carry stays normal.
     * Cancellation in the add path below consumes at most 64 bits.
     */
    if (unlikely(ea - 0x2000 >= 0x3ffe || eb - 0x2000 >= 0x3ffe ||
                 !((a.low & b.low) >> 63))) {
        return false;
    }
    if (op == RB_FMUL) {
        sig = (__uint128_t)a.low * b.low;
        sign = sa ^ sb;
        exp = ea + eb - EXPBIAS;
        if (sig >> 127) {
            exp++;
        } else {
            sig <<= 1;
        }
    } else {
        __uint128_t x, y;
        unsigned shift;

        exp = MAX(ea, eb);
        if (unlikely(exp - MIN(ea, eb) > 63)) {
            return false;
        }
        /* One spare high bit for a carry. No low bits are discarded. */
        x = (__uint128_t)a.low << (63 - (exp - ea));
        y = (__uint128_t)b.low << (63 - (exp - eb));
        sign = sa;
        if (sa == sb) {
            sig = x + y;
        } else if (x > y) {
            sig = x - y;
        } else if (x < y) {
            sig = y - x;
            sign = sb;
        } else {
            return false; /* exact cancellation, including signed zero */
        }
        shift = sig >> 64 ? __builtin_clzll(sig >> 64) :
                            64 + __builtin_clzll((uint64_t)sig);
        sig <<= shift;
        exp = exp + 1 - shift;
    }
    /*
     * Common 53-bit nearest-even case. Bias by half an ulp minus one
     * unless there is a sticky bit or the retained low bit is odd.
     */
    if (env->fp_status.floatx80_rounding_precision == floatx80_precision_d &&
        env->fp_status.float_rounding_mode == float_round_nearest_even) {
        uint64_t hi = sig >> 64;
        uint64_t lo = sig;
        bool inexact = ((hi & 2047) | lo) != 0;
        uint64_t bias = 1023 + (((hi >> 11) & 1) | (lo != 0));
        uint64_t mant = (hi + bias) & ~UINT64_C(2047);

        if (unlikely(!mant)) {
            mant = UINT64_C(1) << 63;
            exp++;
        }
        float_raise(inexact ? float_flag_inexact : 0, &env->fp_status);
        fpu_set_exception(env, inexact ? FPUS_PE : 0);
        *dst = make_floatx80(sign | exp, mant);
        return true;
    }
    switch (env->fp_status.floatx80_rounding_precision) {
    case floatx80_precision_x:
        drop = 0;
        break;
    case floatx80_precision_d:
        drop = 11;
        break;
    case floatx80_precision_s:
        drop = 40;
        break;
    default:
        return false;
    }
    return rb_round(env, dst, sign, exp, sig, drop);
}

#else

#define rb_flds(env, dst, val) false
#define rb_fsts(env, a, val) false
#define rb_binary(env, dst, a, b, op) false

#endif
#endif
