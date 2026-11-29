; ── _extend_u8: append bytes from a read-only byte span { data, len } into dst u8[] ──
; rcx = &dst (u8[] { data, len, cap }), rdx = &src (u8[] or str { data, len })
; Preserves self-extension (dst == src) by snapshotting src.data and src.len before reserving.
; returns: rax = 0
_extend_u8:
    push rbp
    mov rbp, rsp
    sub rsp, 80
    mov [rbp-8], rcx        ; dst header
    mov rax, [rdx]          ; snapshot src.data (safe for self-extension)
    mov [rbp-16], rax
    mov rax, [rdx+8]        ; snapshot src.len
    mov [rbp-24], rax
    mov rax, [rcx+8]        ; old dst.len
    mov [rbp-32], rax
    add rax, [rbp-24]       ; needed len
    mov [rbp-40], rax

    mov rdx, rax
    mov r8, 1
    call _arr_reserve

    mov rcx, [rbp-8]
    mov r8, [rcx]
    add r8, [rbp-32]        ; dst write cursor
    mov r9, [rbp-16]        ; src data snapshot
    mov r10, [rbp-24]       ; src len snapshot
    test r10, r10
    jz _extend_u8_finish
_extend_u8_copy:
    mov al, [r9]
    mov [r8], al
    inc r8
    inc r9
    dec r10
    jnz _extend_u8_copy
_extend_u8_finish:
    mov rcx, [rbp-8]
    mov rax, [rbp-40]
    mov [rcx+8], rax
    xor eax, eax
    mov rsp, rbp
    pop rbp
    ret
