; ── _argv_init: parse GetCommandLineA into argv: str[] ──
; returns: rax = pointer to { data: &&str, len: i64, cap: i64 }
; Whitespace separates args; double quotes group one argument.
_argv_init:
    push rbp
    mov rbp, rsp
    sub rsp, 64
    call GetCommandLineA
    mov [rbp-8], rax        ; cursor

    ; Allocate empty str[] header (capacity grows via _arr_push).
    mov rcx, [_heap]
    mov edx, 8
    mov r8d, 24
    call HeapAlloc
    mov [rbp-16], rax       ; header

_argv_skip_ws:
    mov r8, [rbp-8]
    mov al, [r8]
    cmp al, 0
    je _argv_done
    cmp al, 32
    je _argv_advance_ws
    cmp al, 9
    je _argv_advance_ws
    cmp al, 13
    je _argv_advance_ws
    cmp al, 10
    je _argv_advance_ws
    jmp _argv_arg_start
_argv_advance_ws:
    inc qword [rbp-8]
    jmp _argv_skip_ws
_argv_arg_start:
    mov r8, [rbp-8]
    mov al, [r8]
    xor r11, r11            ; quoted flag
    cmp al, 34
    jne _argv_start_plain
    mov r11, 1
    inc r8
    mov [rbp-8], r8
_argv_start_plain:
    mov [rbp-24], r8        ; arg start
    xor r10, r10            ; len
_argv_scan:
    mov al, [r8]
    cmp al, 0
    je _argv_emit
    test r11, r11
    jnz _argv_scan_quoted
    cmp al, 32
    je _argv_emit
    cmp al, 9
    je _argv_emit
    cmp al, 13
    je _argv_emit
    cmp al, 10
    je _argv_emit
    jmp _argv_take
_argv_scan_quoted:
    cmp al, 34
    je _argv_emit_quoted
_argv_take:
    inc r8
    inc r10
    jmp _argv_scan
_argv_emit_quoted:
    mov [rbp-8], r8
    inc qword [rbp-8]       ; skip closing quote
    jmp _argv_store
_argv_emit:
    mov [rbp-8], r8
_argv_store:
    mov rcx, [rbp-24]
    mov rdx, r10
    call _str_alloc
    mov rcx, [rbp-16]
    mov rdx, rax
    mov r8, 8
    call _arr_push
    jmp _argv_skip_ws
_argv_done:
    mov rax, [rbp-16]
    mov rsp, rbp
    pop rbp
    ret
