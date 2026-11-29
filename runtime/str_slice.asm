; ── _str_slice: copy s[start:end] into a new str ──
; rcx = &str, rdx = start, r8 = end
; returns: rax = &str { data: &u8, len: i64 }
_str_slice:
    test rdx, rdx
    jl _str_slice_fail
    cmp r8, rdx
    jl _str_slice_fail
    cmp r8, [rcx+8]
    jg _str_slice_fail

    sub r8, rdx             ; slice len = end - start
    mov rax, [rcx]          ; s.data
    add rax, rdx            ; s.data + start
    mov rcx, rax
    mov rdx, r8
    jmp _str_alloc
_str_slice_fail:
    sub rsp, 40
    mov ecx, 1
    call ExitProcess
