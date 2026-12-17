"""Exercise the optional KVM ordered Voodoo2 aperture on x86-64 Linux.

Run with the emulator path as the sole argument. Uses /dev/kvm, GNU
binutils and the synthetic PC firmware in check_x86_fifo.py.
"""

import argparse
import subprocess
import tempfile
from pathlib import Path

import check_x86_fifo as fixture

SETUP = r"""
    movl $0x00010001,0x1e0(%ebx)
    movl $0x1000,0x1e8(%ebx)
    movl $0x300,0x24c(%ebx)
"""

ORDERED = r"""
    /* A read of the consumer pointer does not finish a partial packet. */
    movl $0x43,(%edi)
    movl $0x7f91fdbf,4(%edi)
    cmpl $0x1000,0x1e8(%ebx)
    jne fail
    /* A status read publishes a complete packet, even if both payload
       dwords equal the reserved header marker. */
    movl $0x7f91fdbf,8(%edi)
    movl (%ebx),%eax
    cmpl $0x100c,0x1e8(%ebx)
    jne fail
    /* A subsequent header also resolves an identical last word. */
    movl $0x00010289,12(%edi)
    movl $0x7f91fdbf,16(%edi)
    movl $0,20(%edi)
    cmpl $0x1018,0x1e8(%ebx)
    jne fail
    cmpl $0x7f91fdbf,0x144(%ebx)
    jne fail
    /* Jump to the beginning. Reuse the same addresses and values. */
    movl $0x10018,24(%edi)
    cmpl $0x1000,0x1e8(%ebx)
    jne fail
    movl $0x43,(%edi)
    movl $0x7f91fdbf,4(%edi)
    movl $0x7f91fdbf,8(%edi)
    movl $0,12(%edi)
    cmpl $0x1010,0x1e8(%ebx)
    jne fail
    /* Glide temporarily clears the offscreen bit for direct LFB access.
       Repeat at a nonzero read pointer. The gap before the second NOP
       distinguishes ordered RAM from a return to ordinary MMIO. */
    movl $0x100,0x24c(%ebx)
    movl (%ebx),%eax
    movl 0x400000(%ebx),%eax
    movl $0x300,0x24c(%ebx)
    movl $0,20(%edi)
    cmpl $0x1010,0x1e8(%ebx)
    jne fail
    movl $0,16(%edi)
    cmpl $0x1018,0x1e8(%ebx)
    jne fail
    movl $0x100,0x24c(%ebx)
    movl (%ebx),%eax
    movl $0x300,0x24c(%ebx)
    movl $0,28(%edi)
    cmpl $0x1018,0x1e8(%ebx)
    jne fail
    movl $0,24(%edi)
    cmpl $0x1020,0x1e8(%ebx)
    jne fail
    /* An unexpected command during direct mode disarms the RAM window.
       It must be processed as MMIO even at the next expected address. */
    movl $0x100,0x24c(%ebx)
    movl $0,32(%edi)
    movl $0x300,0x24c(%ebx)
    movl $0,44(%edi)
    cmpl $0x1030,0x1e8(%ebx)
    jne fail
    movl $0,0x24c(%ebx)
    movl $0x1000,0x1e8(%ebx)
    movl $0x300,0x24c(%ebx)
    /* A direct write outside the configured 4 KiB RAM window returns
       the entire aperture to MMIO before subsequent accesses. */
    movl $0,4096(%edi)
    movl $0,64(%edi)
    cmpl $0x1044,0x1e8(%ebx)
    jne fail
    /* Enabling again without resetting the read pointer stays in MMIO. */
    movl $0,0x24c(%ebx)
    movl $0x300,0x24c(%ebx)
    movl $0,72(%edi)
    cmpl $0x104c,0x1e8(%ebx)
    jne fail
    movl $0,0x24c(%ebx)
    movl $0x1000,0x1e8(%ebx)
    movl $0x300,0x24c(%ebx)
    /* Reserved packet 6 stops the transport. */
    movl $6,(%edi)
    movl (%ebx),%eax

    /* Abandon a partial MMIO packet 1, disable and reset the FIFO.
       Its register write must not consume the first new command. */
    movl $0x00010289,(%edi)
    movl $0,0x24c(%ebx)
    movl $0x1000,0x1e8(%ebx)
    movl $0x300,0x24c(%ebx)
    movl $0,(%edi)
    cmpl $0x1004,0x1e8(%ebx)
    jne fail
    cmpl $0x7f91fdbf,0x144(%ebx)
    jne fail
    /* A texture upload that extends beyond the ring must disarm it. */
    movl $0xc03ffffd,4(%edi)
    movl (%ebx),%eax
    movl $0xc000000d,(%edi)
    movl $0,4(%edi)
    cmpl $0x1008,0x1e8(%ebx)
    jne fail
    /* Likewise abandon a partial MMIO packet 5 and start a new stream. */
    movl $0,0x24c(%ebx)
    movl $0x1000,0x1e8(%ebx)
    movl $0x300,0x24c(%ebx)
    movl $0x00010289,(%edi)
    movl $0x12345678,4(%edi)
    cmpl $0x12345678,0x144(%ebx)
    jne fail
    /* Fill the remaining ring exactly, with a JMP in its last slot. */
    pushl %edi
    addl $8,%edi
    movl $1021,%ecx
    xorl %eax,%eax
    cld
    rep stosl
    movl $0x10018,(%edi)
    popl %edi
    cmpl $0x1000,0x1e8(%ebx)
    jne fail
    /* A packet reaching the end without space for a JMP disarms. */
    movl $0x03ff0289,(%edi)
    movl (%ebx),%eax
    cmpl $0x12345678,0x144(%ebx)
    jne fail
"""

MMIO = r"""
    /* A noncontiguous NOP only advances immediately on ordinary MMIO. */
    movl $0,96(%edi)
    cmpl $0x1064,0x1e8(%ebx)
    jne fail
    /* Manual depth mode must also keep ordinary MMIO. */
    movl $0,0x24c(%ebx)
    movl $0x700,0x24c(%ebx)
    movl $0,112(%edi)
    cmpl $0x1074,0x1e8(%ebx)
    jne fail
    movl $0,0x24c(%ebx)
    movl $0x1234,0x1e8(%edi)
    cmpl $0x1234,0x1e8(%ebx)
    jne fail
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("emulator", type=Path)
    emulator = parser.parse_args().emulator.resolve(strict=True)
    before = fixture.ROM.split("    movl $0x100,0x24c")[0]
    after = "    movl $0x73, %eax" + fixture.ROM.split("    movl $0x73, %eax")[1]
    for accel, cpus, option, active in [
        ("tcg", 1, True, False),
        ("kvm", 1, False, False),
        ("kvm", 2, True, False),
        ("kvm", 1, True, True),
        ("kvm:tcg", 1, True, True),
        ("missing:tcg", 1, True, False),
    ]:
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp).resolve()
            fixture.ROM = before + SETUP + (ORDERED if active else "") + MMIO + after
            fixture.assemble(work)
            dev = "voodoo2,addr=0x3,gl=off" + (",x-ordered-fifo=on" if option else "")
            opts = [
                emulator, "-nodefaults", "-machine", "pc", "-cpu", "pentium2,-apic",
                "-m", "16", "-display", "none", "-nic", "none", "-device", dev,
                "-device", "isa-debug-exit,iobase=0xf4,iosize=4", "-no-reboot",
                "-bios", str(work / "test.bin"), "-smp", str(cpus),
            ]
            for backend in accel.split(":"):
                if backend == "missing":
                    backend = f"kvm,device={work / 'no-kvm'}"
                opts += ["-accel", backend]
            run = subprocess.run(opts, timeout=8, text=True, capture_output=True)
            if accel == "missing:tcg" and "falling back to tcg" not in run.stderr:
                raise SystemExit(f"Expected TCG fallback\n{run.stderr}")
            enabled = "ordered FIFO enabled" in run.stderr
            if run.returncode != (0x73 << 1 | 1) or enabled != active:
                raise SystemExit(f"FIFO failure {opts} exit={run.returncode}\n{run.stderr}")
            if active and run.stderr.count("ordered FIFO enabled") != 5:
                raise SystemExit(f"Expected five complete FIFO initializations\n{run.stderr}")
            print(f"Passed {accel} vCPUs={cpus} requested={option} enabled={active}")


if __name__ == "__main__":
    main()
