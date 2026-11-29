; ── Windows x86-64 OS runtime (kernel32.dll) ──
extern ExitProcess
extern GetStdHandle
extern WriteFile
extern CreateFileA
extern ReadFile
extern CloseHandle
extern GetFileSize
extern GetCommandLineA
extern HeapAlloc
extern GetProcessHeap

section .data
_written:
    dd 0
_heap:
    dq 0
_host_os_bytes:
    db 119, 105, 110, 100, 111, 119, 115, 0
_host_os_obj:
    dq _host_os_bytes
    dq 7

section .text

; ── _rt_init: initialize Windows process heap and argv ──
_rt_init:
    push rbp
    mov rbp, rsp
    sub rsp, 32
    call GetProcessHeap
    mov [_heap], rax
    call _argv_init
    mov [_argv], rax
    mov rsp, rbp
    pop rbp
    ret

; ── _rt_alloc: allocate rcx zero-initialized bytes from process heap ──
; rcx = byte count
; returns: rax = pointer
_rt_alloc:
    push rbp
    mov rbp, rsp
    sub rsp, 32
    mov r8, rcx
    mov rcx, [_heap]
    mov edx, 8              ; HEAP_ZERO_MEMORY
    call HeapAlloc
    mov rsp, rbp
    pop rbp
    ret

; ── _rt_exit: terminate process with exit code in rcx ──
_rt_exit:
    and rsp, -16
    sub rsp, 32
    call ExitProcess

; ── _rt_print: write str bytes to stdout ──
; rcx = &str { data, len }
_rt_print:
    push rbp
    mov rbp, rsp
    sub rsp, 64
    mov [rbp-8], rcx
    mov ecx, -11            ; STD_OUTPUT_HANDLE
    call GetStdHandle
    mov rcx, rax
    mov rax, [rbp-8]
    mov rdx, [rax]
    mov r8, [rax+8]
    lea r9, [_written]
    mov qword [rsp+32], 0
    call WriteFile
    mov rsp, rbp
    pop rbp
    ret

; ── _host_os: return static str "windows" ──
_host_os:
    lea rax, [_host_os_obj]
    ret

; ── _file_exists: return 1 if path can be opened for reading, 0 otherwise ──
; rcx = &path str
_file_exists:
    push rbp
    mov rbp, rsp
    sub rsp, 64
    mov [rbp-8], rcx
    mov rdx, [rcx]
    mov r8, [rcx+8]
    xor r9, r9
_file_exists_scan:
    cmp r9, r8
    jge _file_exists_open
    cmp byte [rdx+r9], 0
    je _file_exists_no
    inc r9
    jmp _file_exists_scan
_file_exists_open:
    mov rcx, [rbp-8]
    mov rcx, [rcx]
    mov edx, 0x80000000
    mov r8d, 1
    xor r9d, r9d
    mov dword [rsp+32], 3
    mov dword [rsp+40], 0x80
    mov qword [rsp+48], 0
    call CreateFileA
    cmp rax, -1
    je _file_exists_no
    mov rcx, rax
    call CloseHandle
    mov rax, 1
    jmp _file_exists_done
_file_exists_no:
    xor eax, eax
_file_exists_done:
    mov rsp, rbp
    pop rbp
    ret

; ── _argv_init: parse GetCommandLineA into argv: str[] ──
; returns: rax = pointer to { data: &&str, len: i64, cap: i64 }
; Whitespace separates args; double quotes group one argument.
_argv_init:
    push rbp
    mov rbp, rsp
    sub rsp, 64
    call GetCommandLineA
    mov [rbp-8], rax        ; cursor

    mov rcx, 24
    call _rt_alloc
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

; ── _read_file: read a whole file into a fresh mutable u8[] ──
; rcx = &path str
; returns: rax = &u8[] { data, len, cap }; empty on failure
_read_file:
    push rbp
    mov rbp, rsp
    sub rsp, 128
    mov [rbp-8], rcx       ; &path
    ; Reject interior NUL bytes before crossing the C-string boundary.
    mov rdx, [rcx]         ; path.data
    mov r8, [rcx+8]        ; path.len
    xor r9, r9
_read_file_path_scan:
    cmp r9, r8
    jge _read_file_path_ok
    cmp byte [rdx+r9], 0
    je _read_file_empty
    inc r9
    jmp _read_file_path_scan
_read_file_path_ok:
    ; CreateFileA(path, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL)
    mov rcx, [rbp-8]
    mov rcx, [rcx]
    mov edx, 0x80000000
    mov r8d, 1
    xor r9d, r9d
    mov dword [rsp+32], 3
    mov dword [rsp+40], 0x80
    mov qword [rsp+48], 0
    call CreateFileA
    cmp rax, -1
    je _read_file_empty
    mov [rbp-16], rax      ; handle
    ; size = GetFileSize(handle, NULL)
    mov rcx, rax
    xor edx, edx
    call GetFileSize
    mov [rbp-24], rax      ; size
    ; buf = _rt_alloc(size + 1)
    mov rcx, rax
    inc rcx
    call _rt_alloc
    mov [rbp-32], rax      ; buf
    ; ReadFile(handle, buf, size, &read, NULL)
    mov rcx, [rbp-16]
    mov rdx, [rbp-32]
    mov r8, [rbp-24]
    lea r9, [rbp-40]
    mov qword [rsp+32], 0
    call ReadFile
    mov [rbp-48], rax      ; ReadFile result
    ; CloseHandle(handle)
    mov rcx, [rbp-16]
    call CloseHandle
    xor edx, edx
    cmp qword [rbp-48], 0
    je _read_file_build_array
    mov edx, [rbp-40]
_read_file_build_array:
    mov [rbp-56], rdx      ; logical length; zero after a failed read
    mov rcx, 24
    call _rt_alloc
    mov rcx, rax
    mov rdx, [rbp-32]
    mov [rcx], rdx
    mov rdx, [rbp-56]
    mov [rcx+8], rdx
    mov [rcx+16], rdx
    mov rax, rcx
    jmp _read_file_done
_read_file_empty:
    lea rcx, [_read_file_empty_data]
    xor edx, edx
    call _embed_bytes
_read_file_done:
    mov rsp, rbp
    pop rbp
    ret
_read_file_empty_data:
    db 0

; ── _write_file: write a whole u8[] payload to a file ──
; rcx = &path str, rdx = data pointer, r8 = len
; returns: rax = len on success, or -1 on failure
_write_file:
    push rbp
    mov rbp, rsp
    sub rsp, 112
    mov [rbp-8], rcx       ; &path
    mov [rbp-16], rdx      ; data
    mov [rbp-24], r8       ; len
    ; Reject interior NUL bytes before crossing the C-string boundary.
    mov rdx, [rcx]         ; path.data
    mov r8, [rcx+8]        ; path.len
    xor r9, r9
_write_file_path_scan:
    cmp r9, r8
    jge _write_file_path_ok
    cmp byte [rdx+r9], 0
    je _write_file_fail
    inc r9
    jmp _write_file_path_scan
_write_file_path_ok:
    ; CreateFileA(path, GENERIC_WRITE, 0, NULL, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL)
    mov rcx, [rbp-8]
    mov rcx, [rcx]
    mov edx, 0x40000000
    xor r8d, r8d
    xor r9d, r9d
    mov dword [rsp+32], 2
    mov dword [rsp+40], 0x80
    mov qword [rsp+48], 0
    call CreateFileA
    cmp rax, -1
    je _write_file_fail
    mov [rbp-32], rax      ; handle
    mov qword [rbp-48], 0  ; total written
_write_file_loop:
    mov rax, [rbp-48]
    cmp rax, [rbp-24]
    jge _write_file_close_success
    ; WriteFile(handle, data + total, min(remaining, 0x7fffffff), &written, NULL)
    mov rcx, [rbp-32]
    mov rdx, [rbp-16]
    add rdx, rax
    mov r8, [rbp-24]
    sub r8, rax
    cmp r8, 0x7fffffff
    jle _write_file_chunk_ready
    mov r8d, 0x7fffffff
_write_file_chunk_ready:
    lea r9, [rbp-40]
    mov qword [rsp+32], 0
    call WriteFile
    test eax, eax
    jz _write_file_close_fail
    mov eax, [rbp-40]
    test eax, eax
    jz _write_file_close_fail
    add [rbp-48], rax
    jmp _write_file_loop
_write_file_close_success:
    mov rcx, [rbp-32]
    call CloseHandle
    mov rax, [rbp-24]
    jmp _write_file_done
_write_file_close_fail:
    mov rcx, [rbp-32]
    call CloseHandle
_write_file_fail:
    mov rax, -1
_write_file_done:
    mov rsp, rbp
    pop rbp
    ret
