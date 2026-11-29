; ── _str_equal: byte-defined string equality (length + exact bytes) ──
; rcx = &a (str), rdx = &b (str)
; returns: rax = 1 if equal, 0 otherwise
_str_equal:
    cmp rcx, rdx
    je _str_equal_yes
    test rcx, rcx
    jz _str_equal_no
    test rdx, rdx
    jz _str_equal_no

    mov r8, [rcx+8]         ; a.len
    cmp r8, [rdx+8]         ; a.len == b.len?
    jne _str_equal_no
    test r8, r8
    jz _str_equal_yes

    mov r9, [rcx]           ; a.data
    mov r10, [rdx]          ; b.data
_str_equal_loop:
    mov al, [r9]
    cmp al, [r10]
    jne _str_equal_no
    inc r9
    inc r10
    dec r8
    jnz _str_equal_loop
_str_equal_yes:
    mov eax, 1
    ret
_str_equal_no:
    xor eax, eax
    ret
