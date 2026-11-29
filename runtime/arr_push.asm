; ── _arr_reserve: ensure dynamic array { data, len, cap } has cap >= needed ──
; rcx = &arr, rdx = needed, r8 = elem_size (1 or 8)
_arr_reserve:
    cmp [rcx+16], rdx
    jge _arr_reserve_ret
    push rbp
    mov rbp, rsp
    sub rsp, 64
    mov [rbp-8], rcx        ; arr header
    mov [rbp-16], rdx       ; needed
    mov [rbp-24], r8        ; elem_size

    mov rax, [rcx+16]       ; cap
    test rax, rax
    jnz _arr_reserve_grow
    mov rax, 2
_arr_reserve_grow:
    cmp rax, [rbp-16]
    jge _arr_reserve_alloc
    add rax, rax
    jmp _arr_reserve_grow
_arr_reserve_alloc:
    mov [rbp-32], rax       ; new cap
    mov r8, rax
    imul r8, [rbp-24]       ; new_cap * elem_size
    mov rcx, [_heap]
    mov edx, 8              ; HEAP_ZERO_MEMORY
    call HeapAlloc

    mov rcx, [rbp-8]
    mov r8, [rcx]           ; old data
    mov r9, rax             ; new data
    mov r10, [rcx+8]        ; old len
    imul r10, [rbp-24]      ; byte count = old_len * elem_size
    test r10, r10
    jz _arr_reserve_swap
_arr_reserve_copy:
    mov dl, [r8]
    mov [r9], dl
    inc r8
    inc r9
    dec r10
    jnz _arr_reserve_copy
_arr_reserve_swap:
    mov [rcx], rax          ; arr.data = new data
    mov rdx, [rbp-32]
    mov [rcx+16], rdx       ; arr.cap = new cap
    mov rsp, rbp
    pop rbp
_arr_reserve_ret:
    ret

; ── _arr_push: append one element to dynamic array { data, len, cap } ──
; rcx = &arr, rdx = value, r8 = elem_size (1 or 8)
; returns: rax = 0
_arr_push:
    push rbp
    mov rbp, rsp
    sub rsp, 64
    mov [rbp-8], rcx        ; arr header
    mov [rbp-16], rdx       ; value
    mov [rbp-24], r8        ; elem_size

    mov rdx, [rcx+8]        ; len
    inc rdx                 ; needed = len + 1
    cmp [rcx+16], rdx
    jge _arr_push_store
    call _arr_reserve

_arr_push_store:
    mov rcx, [rbp-8]
    mov r8, [rcx]           ; data
    mov r9, [rcx+8]         ; len
    mov rdx, [rbp-16]       ; value
    mov r10, [rbp-24]       ; elem_size
    cmp r10, 1
    je _arr_push_u8
    mov [r8+r9*8], rdx
    jmp _arr_push_done
_arr_push_u8:
    mov [r8+r9], dl
_arr_push_done:
    inc qword [rcx+8]
    xor eax, eax
    mov rsp, rbp
    pop rbp
    ret
