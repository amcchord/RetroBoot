; Diskless regression probe. Boot with the PC BIOS and a single TCG vCPU.
; IRQ0 must keep counting while polling. IRQ1 switches to useful work.
org 0x7c00
bits 16
    cli
    xor ax, ax
    mov ds, ax
    lgdt [gdtr]
    mov eax, cr0
    or al, 1
    mov cr0, eax
    jmp 8:start

bits 32
start:
    mov ax, 16
    mov ds, ax
    mov ss, ax
    mov esp, 0x7000
    lidt [idtr]
    mov al, 0xff
    out 0xa1, al
    mov al, 0xfc                 ; BIOS primary PIC, IRQ0 and IRQ1 only
    out 0x21, al
    xor edi, edi
    xor ebx, ebx
    mov al, 'I'
    out 0xe9, al
poll:
    sti
    nop
    nop
    cli
    test edi, edi
    jz poll
    mov al, 'W'
    out 0xe9, al
work:
    sti
    inc ebx                     ; productive loop with an interrupt window
    cli
    jmp work

timer:
    mov al, 'T'
    out 0xe9, al
    jmp eoi
key:
    in al, 0x60
    cmp al, 0x1e                ; A pressed
    jne eoi
    inc edi
eoi:
    mov al, 0x20
    out 0x20, al
    iretd

align 8
gdt:
    dq 0, 0x00cf9a000000ffff, 0x00cf92000000ffff
gdtr:
    dw $-gdt-1
    dd gdt
idt:
    times 8 dq 0
    dw timer, 8, 0x8e00, 0
    dw key, 8, 0x8e00, 0
idtr:
    dw $-idt-1
    dd idt
times 510-($-$$) db 0
dw 0xaa55
