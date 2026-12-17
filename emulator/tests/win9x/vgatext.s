# Standalone real-mode .COM test. Assemble with GNU as and link at 0x100.
# Leave a marker on debugcon at each keyboard wait and immediately before exit.
.code16
.intel_syntax noprefix
.global _start
_start:
    mov ax, 0x13
    int 0x10
    mov ax, 0xa000
    mov es, ax
    cld
    xor di, di
    mov bl, 1
band:
    # Each color occupies 12.5 rows. Alternate boundaries split a scanline.
    mov al, bl
    mov cx, 4000
    rep stosb
    inc bl
    cmp bl, 17
    jne band

    mov al, 'G'
    out 0xe9, al
    xor ax, ax
    int 0x16

    mov ax, 3
    int 0x10
    mov dx, offset prompt
    mov ah, 9
    int 0x21
    mov al, 'T'
    out 0xe9, al
    xor ax, ax
    int 0x16

    mov al, 'E'
    out 0xe9, al
    mov ax, 0x4c00
    int 0x21

prompt:
    .ascii "Mode 03 restored. Press a key to exit.$"
