/* SPDX-License-Identifier: LGPL-2.1-or-later */
/*
 * Tiny real-mode BIOS. Execute the same instructions with each x87
 * precision and rounding mode. The debug port exports the raw results.
 */
.code16
.text
.global _start
_start:
    cli
    cld
    xor %ax,%ax
    mov %ax,%ds
    mov %ax,%es
    mov %ax,%ss
    mov $0x7c00,%sp
    mov $modes,%bp

next_mode:
    mov $inputs,%si
    mov $((end_inputs-inputs)/20),%cx
next_vector:
    fninit
    fldcw %cs:(%bp)
    mov $0x7cab7321,%ebx
    cmp $0x7cab7321,%ebx

    /* Compute a*b + c*d + e. Keep one value on the stack for FXCH. */
    fld1
    flds %cs:0(%si)
    fmuls %cs:4(%si)
    flds %cs:8(%si)
    fmuls %cs:12(%si)
    faddp %st,%st(1)
    fadds %cs:16(%si)
    fxch %st(1)
    fxch %st(1)
    fsts 0x402
    fstpt 0x406
    fstps 0x410
    fnstsw 0x400
    fnstcw 0x414

    /* Exercise register operands and compare integer state as well. */
    fnclex
    flds %cs:0(%si)
    flds %cs:4(%si)
    fmul %st(1),%st
    fadd %st(1),%st
    fsubs %cs:8(%si)
    fsubrs %cs:12(%si)
    fsubp %st,%st(1)
    fstps 0x41c
    fnstsw 0x420
    mov %ebx,0x416
    pushf
    popw 0x41a

    push %si
    push %cx
    mov $0x400,%si
    mov $34,%cx
    mov $0xe9,%dx
    rep outsb
    pop %cx
    pop %si
    add $20,%si
    dec %cx
    jnz next_vector
    add $2,%bp
    cmp $end_modes,%bp
    jb next_mode
    mov $0x10,%al
    out %al,$0xf4
    hlt

modes:
    .word 0x003f,0x023f,0x033f,0x043f,0x063f,0x073f
    .word 0x083f,0x0a3f,0x0b3f,0x0c3f,0x0e3f,0x0f3f
end_modes:
inputs:
    .incbin "inputs.bin"
end_inputs:

.org 0xfff0
    ljmp $0xf000,$_start
.org 0x10000
