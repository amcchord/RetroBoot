; Static Windows for Workgroups 3.11 enhanced-mode VxD, NASM OMF.
; One preloaded object. Both addresses below need LE loader fixups.
bits 32
segment _LTEXT public use32 class=LCODE

Init_Complete   equ 2
Call_When_Idle  equ 0x0001003a       ; VMM service 003Ah

global RBIDLE_DDB
RBIDLE_DDB:                          ; device descriptor, export ordinal 1
    dd 0                             ; next
    dw 0x030a, 0                     ; Windows 3.1 DDK, no service ID
    db 1, 0                          ; version
    dw 0                             ; flags
    db 'RBIDLE  '
    dd 0x80000000                    ; undefined initialization order
    dd control
    times 7 dd 0                     ; no client APIs or services

control:
    cmp eax, Init_Complete
    jne .ok
    push esi
    mov esi, idle
    int 0x20
    dd Call_When_Idle
    pop esi
.ok:
    clc                              ; registration failure leaves normal polling
    ret

; VMM calls us when Windows and the other VMs have given up their slices.
; Never enable interrupts for a caller running with IF clear. With IF set,
; CLI then STI puts HLT in the interrupt shadow even for an already pending
; IRQ. Wait once, then let the rest of the idle chain run (carry set).
idle:
    pushfd
    pop eax
    test eax, 0x200
    jz .pass
    cli
    sti
    hlt
.pass:
    stc
    ret
