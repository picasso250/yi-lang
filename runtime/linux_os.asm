; ── Linux x86-64 static syscall OS runtime (zero libc) ──

section .data
_heap_cur:
    dq 0
_heap_end:
    dq 0
_host_os_bytes:
    db 108, 105, 110, 117, 120, 0
_host_os_obj:
    dq _host_os_bytes
    dq 5

section .text

; ── _rt_init: initialize argv from Linux kernel entry stack pointer ──
; rcx = initial rsp at _start ([rcx] = argc, [rcx+8] = argv[0], ...)
_rt_init:
    push rbp
    mov rbp, rsp
    sub rsp, 32
    call _argv_init
    mov [_argv], rax
    mov rsp, rbp
    pop rbp
    ret

; ── _rt_alloc: bump-allocate rcx zero-initialized bytes backed by mmap ──
; rcx = byte count
; returns: rax = 8-byte-aligned pointer to zeroed memory
_rt_alloc:
    cmp rcx, 0
    jg _rt_alloc_align
    mov rcx, 8
_rt_alloc_align:
    add rcx, 7
    and rcx, -8
    mov rax, [_heap_cur]
    mov rdx, rax
    add rdx, rcx
    cmp rdx, [_heap_end]
    jg _rt_alloc_mmap
    mov [_heap_cur], rdx
    ret
_rt_alloc_mmap:
    push rbp
    mov rbp, rsp
    sub rsp, 32
    mov [rbp-8], rcx        ; requested aligned size
    mov rax, 1048576        ; 1 MiB default arena chunk
    cmp rcx, rax
    jle _rt_alloc_chunk_ready
    mov rax, rcx
    add rax, 4095
    and rax, -4096
_rt_alloc_chunk_ready:
    mov [rbp-16], rax       ; mmap length
    ; sys_mmap(NULL, length, PROT_READ|PROT_WRITE=3, MAP_PRIVATE|MAP_ANON=34, -1, 0)
    mov eax, 9
    xor edi, edi
    mov rsi, [rbp-16]
    mov edx, 3
    mov r10d, 34
    mov r8, -1
    xor r9d, r9d
    syscall
    test rax, rax
    jl _rt_alloc_oom
    mov rcx, [rbp-8]
    cmp rcx, 1048576
    jg _rt_alloc_done
    mov rdx, rax
    add rdx, rcx
    mov [_heap_cur], rdx
    mov rdx, rax
    add rdx, [rbp-16]
    mov [_heap_end], rdx
_rt_alloc_done:
    mov rsp, rbp
    pop rbp
    ret
_rt_alloc_oom:
    mov ecx, 1
    call _rt_exit

; ── _rt_exit: terminate process with exit code in rcx ──
_rt_exit:
    mov rdi, rcx
    mov eax, 231            ; sys_exit_group
    syscall

; ── _rt_print: write str bytes to stdout (fd 1) ──
; rcx = &str { data, len }
_rt_print:
    push rbp
    mov rbp, rsp
    sub rsp, 32
    mov rax, [rcx]
    mov [rbp-8], rax        ; buf
    mov rax, [rcx+8]
    mov [rbp-16], rax       ; len
    mov qword [rbp-24], 0   ; written
_rt_print_loop:
    mov rax, [rbp-24]
    cmp rax, [rbp-16]
    jge _rt_print_done
    mov edi, 1              ; stdout
    mov rsi, [rbp-8]
    add rsi, rax
    mov rdx, [rbp-16]
    sub rdx, rax
    mov eax, 1              ; sys_write
    syscall
    test rax, rax
    jle _rt_print_done
    add [rbp-24], rax
    jmp _rt_print_loop
_rt_print_done:
    mov rsp, rbp
    pop rbp
    ret

; ── _host_os: return static str "linux" ──
_host_os:
    lea rax, [_host_os_obj]
    ret

; ── _file_exists: return 1 if path can be opened for reading, 0 otherwise ──
; rcx = &path str
_file_exists:
    push rbp
    mov rbp, rsp
    sub rsp, 16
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
    mov rdi, [rcx]
    xor esi, esi            ; O_RDONLY
    xor edx, edx
    mov eax, 2              ; sys_open
    syscall
    test rax, rax
    jl _file_exists_no
    mov rdi, rax
    mov eax, 3              ; sys_close
    syscall
    mov rax, 1
    jmp _file_exists_done
_file_exists_no:
    xor eax, eax
_file_exists_done:
    mov rsp, rbp
    pop rbp
    ret

; ── _argv_init: convert Linux kernel stack (argc, argv[]) into str[] ──
; rcx = initial rsp at _start
; returns: rax = pointer to { data: &&str, len: i64, cap: i64 }
_argv_init:
    push rbp
    mov rbp, rsp
    sub rsp, 48
    mov rax, [rcx]
    mov [rbp-8], rax        ; argc
    lea rax, [rcx+8]
    mov [rbp-16], rax       ; &argv[0]
    mov qword [rbp-24], 0   ; index

    mov rcx, 24
    call _rt_alloc
    mov [rbp-32], rax       ; str[] header

_argv_loop:
    mov rax, [rbp-24]
    cmp rax, [rbp-8]
    jge _argv_done
    mov rdx, [rbp-16]
    mov r8, [rdx+rax*8]     ; cstr = argv[i]
    xor r9, r9              ; len = 0
_argv_strlen:
    cmp byte [r8+r9], 0
    je _argv_push_one
    inc r9
    jmp _argv_strlen
_argv_push_one:
    mov rcx, r8
    mov rdx, r9
    call _str_alloc
    mov rcx, [rbp-32]
    mov rdx, rax
    mov r8, 8
    call _arr_push
    inc qword [rbp-24]
    jmp _argv_loop
_argv_done:
    mov rax, [rbp-32]
    mov rsp, rbp
    pop rbp
    ret

; ── _read_file: read a whole file into a fresh mutable u8[] ──
; rcx = &path str
; returns: rax = &u8[] { data, len, cap }; empty on failure
_read_file:
    push rbp
    mov rbp, rsp
    sub rsp, 64
    mov [rbp-8], rcx        ; &path
    mov rdx, [rcx]
    mov r8, [rcx+8]
    xor r9, r9
_read_file_path_scan:
    cmp r9, r8
    jge _read_file_path_ok
    cmp byte [rdx+r9], 0
    je _read_file_empty
    inc r9
    jmp _read_file_path_scan
_read_file_path_ok:
    mov rcx, [rbp-8]
    mov rdi, [rcx]
    xor esi, esi            ; O_RDONLY
    xor edx, edx
    mov eax, 2              ; sys_open
    syscall
    test rax, rax
    jl _read_file_empty
    mov [rbp-16], rax       ; fd
    ; size = lseek(fd, 0, SEEK_END=2)
    mov rdi, rax
    xor esi, esi
    mov edx, 2
    mov eax, 8              ; sys_lseek
    syscall
    test rax, rax
    jl _read_file_close_empty
    mov [rbp-24], rax       ; size
    ; rewind: lseek(fd, 0, SEEK_SET=0)
    mov rdi, [rbp-16]
    xor esi, esi
    xor edx, edx
    mov eax, 8              ; sys_lseek
    syscall
    ; buf = _rt_alloc(size + 1)
    mov rcx, [rbp-24]
    inc rcx
    call _rt_alloc
    mov [rbp-32], rax       ; buf
    mov qword [rbp-40], 0   ; total read
_read_file_loop:
    mov rax, [rbp-40]
    cmp rax, [rbp-24]
    jge _read_file_finish
    mov rdi, [rbp-16]
    mov rsi, [rbp-32]
    add rsi, rax
    mov rdx, [rbp-24]
    sub rdx, rax
    xor eax, eax            ; sys_read
    syscall
    test rax, rax
    jle _read_file_finish
    add [rbp-40], rax
    jmp _read_file_loop
_read_file_finish:
    mov rdi, [rbp-16]
    mov eax, 3              ; sys_close
    syscall
    mov rcx, 24
    call _rt_alloc
    mov rcx, rax
    mov rdx, [rbp-32]
    mov [rcx], rdx
    mov rdx, [rbp-40]
    mov [rcx+8], rdx
    mov [rcx+16], rdx
    mov rax, rcx
    jmp _read_file_done
_read_file_close_empty:
    mov rdi, [rbp-16]
    mov eax, 3              ; sys_close
    syscall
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
; Automatically sets mode 0755 when writing an ELF binary (\x7fELF).
; returns: rax = len on success, or -1 on failure
_write_file:
    push rbp
    mov rbp, rsp
    sub rsp, 64
    mov [rbp-8], rcx        ; &path
    mov [rbp-16], rdx       ; data
    mov [rbp-24], r8        ; len
    mov rdx, [rcx]
    mov r8, [rcx+8]
    xor r9, r9
_write_file_path_scan:
    cmp r9, r8
    jge _write_file_path_ok
    cmp byte [rdx+r9], 0
    je _write_file_fail
    inc r9
    jmp _write_file_path_scan
_write_file_path_ok:
    mov qword [rbp-48], 420 ; 0644 default mode
    cmp qword [rbp-24], 4
    jl _write_file_open
    mov r8, [rbp-16]
    mov eax, [r8]
    cmp eax, 0x464c457f     ; "\x7fELF"
    jne _write_file_open
    mov qword [rbp-48], 493 ; 0755 executable mode
_write_file_open:
    mov rcx, [rbp-8]
    mov rdi, [rcx]
    mov esi, 577            ; O_WRONLY | O_CREAT | O_TRUNC
    mov rdx, [rbp-48]
    mov eax, 2              ; sys_open
    syscall
    test rax, rax
    jl _write_file_fail
    mov [rbp-32], rax       ; fd
    cmp qword [rbp-48], 493
    jne _write_file_start_loop
    ; Ensure executable permission even when overwriting an existing file.
    mov rdi, rax
    mov esi, 493
    mov eax, 91             ; sys_fchmod
    syscall
_write_file_start_loop:
    mov qword [rbp-40], 0   ; total written
_write_file_loop:
    mov rax, [rbp-40]
    cmp rax, [rbp-24]
    jge _write_file_close_success
    mov rdi, [rbp-32]
    mov rsi, [rbp-16]
    add rsi, rax
    mov rdx, [rbp-24]
    sub rdx, rax
    mov eax, 1              ; sys_write
    syscall
    test rax, rax
    jle _write_file_close_fail
    add [rbp-40], rax
    jmp _write_file_loop
_write_file_close_success:
    mov rdi, [rbp-32]
    mov eax, 3              ; sys_close
    syscall
    mov rax, [rbp-24]
    jmp _write_file_done
_write_file_close_fail:
    mov rdi, [rbp-32]
    mov eax, 3              ; sys_close
    syscall
_write_file_fail:
    mov rax, -1
_write_file_done:
    mov rsp, rbp
    pop rbp
    ret
