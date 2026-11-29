; ── _bytes: copy str bytes into a new mutable u8[] ──
; rcx = &str
; returns: rax = &_arr_u8 { data: &u8, len: i64, cap: i64 }
_bytes:
    mov rdx, [rcx+8]        ; len
    mov rcx, [rcx]          ; data
    jmp _embed_bytes
