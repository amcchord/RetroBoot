/* SPDX-License-Identifier: LGPL-2.1-or-later */
/*
 * Differential test for x87 helper results, status, and stack updates.
 * The reference uses the QEMU build's own unmodified SoftFloat object.
 */
#include "qemu/osdep.h"

#if !defined(__x86_64__) || !defined(__SIZEOF_INT128__)
#error "Run the x87 shortcut comparison on x86-64 with 128-bit integers"
#endif

#include "cpu.h"
#include "exec/helper-proto.h"
#include "fpu/softfloat.h"

static uint64_t seed = UINT64_C(0x58087deacab005e);

static uint64_t sample(void)
{
    seed ^= seed << 13;
    seed ^= seed >> 7;
    seed ^= seed << 17;
    return seed;
}

static bool same(floatx80 a, floatx80 b)
{
    return a.high == b.high && a.low == b.low;
}

static void check(CPUX86State *cpu, floatx80 a, floatx80 b, uint32_t single)
{
    /* Cycle the stack and use different, sometimes unmasked sticky flags. */
    unsigned int rnd = sample();
    unsigned int old_st = rnd & 7;
    unsigned int index = (rnd >> 3) & 7;
    unsigned int source = (old_st + index) & 7;
    unsigned int old_flags = (rnd >> 6) & 0x7fff;
    unsigned int status = sample() & 0x7f7f;
    unsigned int word = sample() & 0xffff;
    unsigned int op;

    cpu->fpuc = word;
    for (op = 0; op < 14; op++) {
        unsigned int expected_st = old_st;
        unsigned int dest = (op < 4) ? old_st : source;
        unsigned int expected_status = status;
        unsigned int flags;
        floatx80 expected, got;
        float_status ref;
        bool ok = true;

        cpu->fpstt = old_st;
        memset(cpu->fptags, 1, sizeof(cpu->fptags));
        cpu->fpus = status;
        cpu->ft0 = b;
        cpu->fpregs[source].d = b;
        cpu->fpregs[old_st].d = a;
        set_float_exception_flags(old_flags, &cpu->fp_status);
        ref = cpu->fp_status;
        set_float_exception_flags(0, &ref);

        switch (op) {
        case 0:
            expected = floatx80_add(a, b, &ref);
            helper_fadd_ST0_FT0(cpu);
            break;
        case 1:
            expected = floatx80_sub(a, b, &ref);
            helper_fsub_ST0_FT0(cpu);
            break;
        case 2:
            expected = floatx80_sub(b, a, &ref);
            helper_fsubr_ST0_FT0(cpu);
            break;
        case 3:
            expected = floatx80_mul(a, b, &ref);
            helper_fmul_ST0_FT0(cpu);
            break;
        case 4:
            expected = floatx80_add(index ? b : a, a, &ref);
            helper_fadd_STN_ST0(cpu, index);
            break;
        case 5:
            expected = floatx80_sub(index ? b : a, a, &ref);
            helper_fsub_STN_ST0(cpu, index);
            break;
        case 6:
            expected = floatx80_sub(a, index ? b : a, &ref);
            helper_fsubr_STN_ST0(cpu, index);
            break;
        case 7:
            expected = floatx80_mul(index ? b : a, a, &ref);
            helper_fmul_STN_ST0(cpu, index);
            break;
        case 8:
            expected = float32_to_floatx80(single, &ref);
            helper_flds_FT0(cpu, single);
            break;
        case 9:
            expected_st = dest = (old_st - 1) & 7;
            expected = float32_to_floatx80(single, &ref);
            helper_flds_ST0(cpu, single);
            ok = cpu->fptags[dest] == 0;
            break;
        case 10:
            expected = a;
            dest = old_st;
            ok = helper_fsts_ST0(cpu) == floatx80_to_float32(a, &ref);
            break;
        case 11:
        case 12: {
            floatx80 rhs = float32_to_floatx80(single, &ref);
            dest = old_st;
            if (op == 11) {
                expected = floatx80_add(a, rhs, &ref);
                helper_rb_fadds(cpu, single);
            } else {
                expected = floatx80_mul(a, rhs, &ref);
                helper_rb_fmuls(cpu, single);
            }
            ok = same(cpu->ft0, rhs);
            break;
        }
        default:
            cpu->fptags[old_st] = 0;
            expected = floatx80_add(index ? b : a, a, &ref);
            expected_st = (old_st + 1) & 7;
            helper_rb_faddp(cpu, index);
            ok = cpu->fptags[old_st] == 1;
            break;
        }
        got = op == 8 ? cpu->ft0 : cpu->fpregs[dest].d;
        flags = get_float_exception_flags(&ref);
        expected_status |= ((flags & float_flag_invalid) ? 1 : 0) |
                           ((flags & float_flag_input_denormal_used) ? 2 : 0) |
                           ((flags & float_flag_divbyzero) ? 4 : 0) |
                           ((flags & float_flag_overflow) ? 8 : 0) |
                           ((flags & float_flag_underflow) ? 16 : 0) |
                           ((flags & float_flag_inexact) ? 32 : 0);
        if (expected_status & ~word & 63) {
            expected_status |= 0x8080;
        }
        if (!ok || !same(got, expected) || cpu->fpstt != expected_st ||
            cpu->fpus != expected_status ||
            get_float_exception_flags(&cpu->fp_status) != (old_flags | flags)) {
            fprintf(stderr,
                    "op %d pc %d rc %d, %04x:%016" PRIx64
                    " %04x:%016" PRIx64 " %08x\n"
                    "expected %04x:%016" PRIx64 " status %x flags %x st %d\n"
                    "received %04x:%016" PRIx64 " status %x flags %x st %d\n",
                    op, ref.floatx80_rounding_precision,
                    ref.float_rounding_mode,
                    a.high, a.low, b.high, b.low, single,
                    expected.high, expected.low, expected_status,
                    old_flags | flags, expected_st, got.high, got.low,
                    cpu->fpus, get_float_exception_flags(&cpu->fp_status),
                    cpu->fpstt);
            abort();
        }
    }
}

int main(void)
{
    static CPUX86State cpu;
    static const uint16_t exps[] = {
        0, 1, 0x1fff, 0x2000, 0x3f81, 0x3fc0, 0x3ffe, 0x3fff, 0x4000,
        0x403e, 0x403f, 0x407d, 0x407e, 0x5ffd, 0x5ffe, 0x7ffe, 0x7fff
    };
    static const uint64_t mantissas[] = {
        0, 1, INT64_MAX, UINT64_C(1) << 63, (UINT64_C(1) << 63) + 1,
        UINT64_C(0x8000000000000400), UINT64_C(0x8000000000000c00),
        UINT64_C(0x8000008000000000), UINT64_C(0x8000018000000000),
        UINT64_C(0xc000000000000000), UINT64_C(0xfffffffffffffc00),
        UINT64_C(0xffffff8000000000), UINT64_MAX
    };
    static const uint32_t singles[] = {
        0, 1, 0x007fffff, 0x00800000, 0x3f800000, 0x7f7fffff,
        0x7f800000, 0x7f800001, 0x7fc00000, 0x7fffffff
    };
    unsigned int pc, rc, i, j, count = 0;
    unsigned int n = ARRAY_SIZE(mantissas);
    unsigned int size = n * ARRAY_SIZE(exps);

    cpu_init_fp_statuses(&cpu);
    for (pc = 0; pc < 3; pc++) {
        set_floatx80_rounding_precision(pc, &cpu.fp_status);
        for (rc = 0; rc < 4; rc++) {
            set_float_rounding_mode(rc, &cpu.fp_status);
            for (i = 0; i < size; i++) {
                for (j = 0; j < size; j++) {
                    unsigned int hi = i / n;
                    unsigned int hj = j / n;
                    floatx80 a = make_floatx80(exps[hi] | (sample() & 0x8000),
                                                mantissas[i % n]);
                    floatx80 b = make_floatx80(exps[hj] | (sample() & 0x8000),
                                                mantissas[j % n]);
                    check(&cpu, a, b, singles[i % ARRAY_SIZE(singles)] |
                          (sample() & 0x80000000));
                    count++;
                }
            }
            for (i = 0; i < 150000; i++) {
                unsigned int ea = 0x3fff - 64 + (sample() & 127);
                unsigned int eb = ea - 68 + sample() % 137;
                uint64_t top = UINT64_C(1) << 63;
                uint64_t ma = sample() | top;
                uint64_t mb = sample() | top;
                floatx80 a = make_floatx80(ea | (sample() & 0x8000), ma);
                floatx80 b = make_floatx80(eb | (sample() & 0x8000), mb);
                if ((i & 3) == 0) {
                    a.low &= UINT64_MAX << 40;
                    b.low &= UINT64_MAX << 40;
                } else if ((i & 3) == 1) {
                    a.low &= UINT64_MAX << 11;
                    b.low &= UINT64_MAX << 11;
                }
                check(&cpu, a, b, sample());
                count++;
            }
        }
    }
    printf("Matched %u x87 helper results, stack indices and flags\n",
           count * 14);
    return 0;
}
