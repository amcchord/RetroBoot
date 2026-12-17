"""Exercise the locked G5 patches with synthetic dirty pages and a virtual clock."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


def patched(name):
    """Keep added lines and unchanged context, excluding the old side of each hunk."""
    p = Path(__file__).resolve().parents[1] / 'g5' / f'retroboot-g5-{name}.patch'
    return '\n'.join(line[1:] for line in p.read_text().splitlines()
                     if line.startswith((' ', '+')) and not line.startswith('+++'))


def section(source, start, end):
    first = source.index(start)
    return source[first:source.index(end, first)]


class G5Timing(unittest.TestCase):
    def run_c(self, body):
        cc = shutil.which(os.environ.get('CC', 'cc'))
        if not cc:
            self.skipTest('no C compiler')
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / 'test'
            subprocess.run([cc, '-std=c11', '-Wall', '-Werror', '-O2', '-x', 'c',
                            '-', '-o', exe], check=True, text=True, input='''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
''' + body)
            subprocess.run([exe], check=True, timeout=10)

    def test_secondary_timebase(self):
        p = patched('timebase')
        release = section(p, 'if (i > 0)', 'CPU(cpus[i])->halted')
        self.assertIn('PPC_INPUT(&cpus[i]->env) == PPC_FLAGS_INPUT_970', release)
        self.assertIn('cpus[i]->env.tb_env->flags |= PPC_TIMER_TB_FOLLOWER', release)
        # Both halves must leave the release offset alone, even during the
        # transient zero-low part of the guest's TBL/TBU/TBL sequence.
        self.assertEqual(p.count('if (tb_env->flags & PPC_TIMER_TB_FOLLOWER) {\n'
                                 '        return;\n    }\n    tb = cpu_ppc_get_tb'), 2)

    def test_dirty_rows(self):
        p = patched('r350-scanout')
        self.assertEqual(p.count('y = j->first_row; y < j->end_row; y++'), 4)
        self.assertEqual(p.count('j->first_row * mode->pitch'), 4)
        self.run_c('''
#define ATI_R350_VRAM_SIZE (256u << 20)
typedef struct { uint32_t fb_offset, pitch, height; } Mode;
typedef struct { uint32_t first_row, end_row; } Job;
static bool memory_region_snapshot_get_dirty(int *vram, uint64_t snap,
                                             uint64_t addr, uint64_t size)
{
    return (addr >> 12) <= snap && snap <= ((addr + size - 1) >> 12);
}
static bool prepare(Mode mode, Job *job, uint64_t snap, bool redraw)
{
    struct { int vram; } device, *s = &device;
    uint64_t fb_len;
''' + section(p, 'job->first_row = 0;', 'g_free(snap);') + '''
    return redraw;
}
int main(void)
{
    Job job;
    for (unsigned bpp = 1; bpp <= 4; bpp++) {
        Mode m = { 4032, 640 * bpp + 64, 483 };
        assert(!prepare(m, &job, UINT64_MAX, false));
        assert(prepare(m, &job, UINT64_MAX, true));
        assert(job.first_row == 0 && job.end_row == m.height);
        for (unsigned row = 0; row < m.height; row++) {
            for (unsigned edge = 0; edge <= 1; edge++) {
                uint64_t addr = m.fb_offset + row * m.pitch + edge * (m.pitch - 1);
                assert(prepare(m, &job, addr >> 12, false));
                assert(job.first_row <= row && row < job.end_row);
                assert(job.end_row <= m.height);
                assert(job.end_row - job.first_row <= 48);
            }
        }
    }
}
''')

    def test_dma_catchup(self):
        p = patched('k2-playback')
        constants = section(p, '#define K2_I2S_PREBUF_NS', 'static uint32_t')
        # Substitute the timer and leave out data transfer and trace hooks.
        self.run_c(constants + '''
#define NANOSECONDS_PER_SECOND 1000000000LL
#define SCALE_US 1000
#define MAX(a, b) ((a) > (b) ? (a) : (b))
#define MS 1000000LL
typedef struct { bool is_dma_out; } IO;
typedef struct { int64_t deadline_ns, timer; IO *pending; } Dir;
#define timer_mod(timer, when) ((timer) = (when))
static void schedule(Dir *d, IO *io, int64_t now, int frames)
{
    int rate = 44100;
''' + section(p, 'int64_t debt =', 'trace_k2_i2s_dma') +
                   section(p, 'if (io->is_dma_out)', 's->walk_frames') + '''
    }
''' + section(p, 'd->deadline_ns = MAX', '/* The outstanding command') + '''
int main(void)
{
    Dir d = {0};
    IO out = {true}, in = {false};
    const int64_t now = 1000 * MS;
    schedule(&d, &out, now, 441);
    assert(d.deadline_ns == now && d.pending == &out && d.timer > now);
    d.deadline_ns = now - 40 * MS;
    for (int i = 1; i <= 5; ++i) {
        schedule(&d, &out, now, 441);
        assert(d.deadline_ns == now + (i * 10 - 40) * MS);
        assert(d.timer > now);
    }
    assert(d.timer == now + 10 * MS);
    d.deadline_ns = now - 90 * MS;
    schedule(&d, &out, now, 441);
    assert(d.deadline_ns == now - 50 * MS);
    d.deadline_ns = now - 100 * MS;
    schedule(&d, &out, now, 441);
    assert(d.deadline_ns == now);
    d.deadline_ns = now - 40 * MS;
    schedule(&d, &in, now, 441);
    assert(d.deadline_ns == now && d.pending == &in);
    schedule(&d, &out, now, 0);
    assert(d.timer > now);
}
''')
