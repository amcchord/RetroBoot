"""Exercise 3dfx packet ordering and TCG replay in the built PC emulator.

Run on Linux with GNU binutils. No guest disk, media or host GPU required.

    python3 emulator/tests/check_x86_fifo.py path/to/qemu-system-i386

Pass --baseline on the previous build or an unaccelerated host. A custom
test ROM polls the FIFO read pointer and exits through isa-debug-exit.
"""

import argparse
import re
import subprocess
import tempfile
from pathlib import Path


ROM = r"""/* Tiny packet test. Assemble for i386, link as a 64K PC BIOS at 0xf0000. */
.code16
.section .text
.global _start
_start:
    cli
    mov $0xf000,%ax
    mov %ax,%ds
    lgdt (gdt_ptr-_start)
    mov %cr0,%eax
    or $1,%eax
    mov %eax,%cr0
    ljmpl $8,$main
.align 8
gdt:
    .quad 0,0x00cf9b000000ffff,0x00cf93000000ffff
gdt_ptr:
    .word 23
    .long gdt
.code32
main:
    mov $16,%eax
    mov %eax,%ds
    mov %eax,%es
    mov %eax,%ss
    mov $0x9000,%esp
    mov $0xcf8,%dx
    mov $0x80001810,%eax
    outl %eax,%dx
    mov $0xcfc,%dx
    mov $0xe0000000,%ebx
    mov %ebx,%eax
    outl %eax,%dx
    mov $0xcf8,%dx
    mov $0x80001804,%eax
    outl %eax,%dx
    mov $0xcfc,%dx
    mov $2,%eax
    outw %ax,%dx
    lea 0x200000(%ebx),%edi
    movl $0x100,0x24c(%ebx)
    cmpl $0x100,0x24c(%ebx)
    jne fail
    movl $0x1000,0x1e8(%ebx)
    fninit
    fld1
stage_0:
    movl $0x43,(%edi)             /* packet 3, one vertex */
stage_1:
    fsts 4(%edi)
    cmpl $0x1000,0x1e8(%ebx)     /* incomplete until second coordinate */
    jne fail
    fstps 8(%edi)
    cmpl $0x100c,0x1e8(%ebx)
    jne fail
stage_2:
    movl $0x40000003,12(%edi)     /* no vertices, two pad words */
    xorl %eax,%eax
stage_3:
    movl %eax,16(%edi)
    cmpl $0x100c,0x1e8(%ebx)
    jne fail
    movl %eax,20(%edi)
    cmpl $0x1018,0x1e8(%ebx)
    jne fail
    movl $0x00010001,24(%edi)     /* packet 1, one register */
    movl $3,28(%edi)
    cmpl $0x1020,0x1e8(%ebx)
    jne fail
    movl $0xc000000d,32(%edi)     /* packet 5, one texture word */
    movl $0,36(%edi)
    movl $0x43,40(%edi)
    cmpl $0x102c,0x1e8(%ebx)
    jne fail
    movl $0,44(%edi)              /* packet 0 */
    cmpl $0x1030,0x1e8(%ebx)
    jne fail
    /* QEMU stores EDI first in PUSHA. It is a packet header with seven
       pad words. Replaying a partial instruction would duplicate data. */
    lea 80(%edi),%esp
    mov $0xe0000003,%edi
    pushal
    mov $0x9000,%esp
    lea 0x200000(%ebx),%edi
    cmpl $0x1050,0x1e8(%ebx)
    jne fail
    /* Invalid split accesses never append a word. */
    movl $0x43,81(%edi)
    movl $0x43,4094(%edi)
    movl $0,80(%edi)
    cmpl $0x1054,0x1e8(%ebx)
    jne fail
    /* With the FIFO off, its aperture aliases direct registers. */
    movl $0,0x24c(%ebx)
    movl $0x43,0x1e8(%edi)
    cmpl $0x43,0x1e8(%ebx)
    jne fail
    movl $0x73, %eax
    jmp quit
fail:
    movl $0x11,%eax
quit:
    outl %eax,$0xf4
    hlt
.org 65520
.code16
    ljmp $0xf000,$0
.org 65536
"""


def assemble(work):
    subprocess.run(["as", "--32", "-o", "test.o"],
                   input=ROM, text=True, check=True, cwd=work)
    subprocess.run(["ld", "-m", "elf_i386", "-Ttext", "0xf0000", "-o",
                    "test.elf", "test.o"], check=True, cwd=work)
    subprocess.run(["objcopy", "-O", "binary", "test.elf", "test.bin"],
                   check=True, cwd=work)
    labels = subprocess.check_output(["nm", "-n", "test.elf"], text=True, cwd=work)
    return [int(line.split()[0], 16) for line in labels.splitlines()
            if " stage_" in line]


def rewinds(work, emulator, options):
    command = [
        emulator, "-no-user-config", "-nodefaults", "-machine", "pc",
        "-cpu", "pentium2,-apic", "-m", "16", "-display", "none", "-nic", "none",
        "-device", "voodoo2,addr=0x3,gl=off", "-no-reboot",
        "-device", "isa-debug-exit,iobase=0xf4,iosize=4",
        "-bios", str(work / "test.bin"), "-d", "exec", "-D", "trace",
        *options,
    ]
    run = subprocess.run(command, timeout=5, cwd=work)
    if run.returncode != (0x73 << 1 | 1):
        raise SystemExit(f"FIFO read pointer check failed or emulator exited ({run.returncode})")
    trace = (work / "trace").read_text()
    return [int(pc, 16) for pc in re.findall(r"cpu_io_recompile: .*? to ([0-9a-f]+)", trace)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("emulator", type=Path)
    parser.add_argument("--baseline", action="store_true")
    args = parser.parse_args()
    emulator = args.emulator.resolve(strict=True)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        stages = assemble(work)
        reference = rewinds(work, emulator, ["-accel", "tcg,thread=single", "-icount", "shift=0"])
        actual = rewinds(work, emulator, ["-accel", "tcg"])
        # The ROM contains 31 replayable MMIO instructions, including
        # four staging writes. All reads and command completions must
        # retain the same boundaries in both modes.
        if len(reference) != 31:
            raise SystemExit(f"Expected 31 icount rewinds, observed {len(reference)}")
        if len(stages) != 4 or [pc for pc in reference if pc in stages] != stages:
            raise SystemExit("Expected all four staging writes to rewind in icount mode")
        expected = reference if args.baseline else [pc for pc in reference if pc not in stages]
        if actual != expected:
            raise SystemExit(f"Unexpected TCG replay sequence {actual}, expected {expected}")
        print(f"FIFO passed, {len(reference)} icount and {len(actual)} realtime rewinds")


if __name__ == "__main__":
    main()
