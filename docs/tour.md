# A 30-Minute Tour of the Yi Compiler

Yi (易) is small enough that you can read the entire native compiler — from raw ASCII source bytes to a runnable Windows PE32+ executable — in one sitting.

There is no LLVM, no C transpiler, no external assembler, and no external linker. Every stage lives in six `.yi` files (4,631 lines) plus twelve tiny runtime assembly helpers (717 lines):

```text
examples/00_hello_world.yi (78 bytes)
   │
   ▼  src/yi.yi       (144 lines)  CLI options & multi-file merge
   ▼  src/lexer.yi    (441 lines)  source text     ──▶ Token[]
   ▼  src/parser.yi   (809 lines)  Token[]         ──▶ AstProgram
   ▼  src/codegen.yi (1600 lines)  AstProgram      ──▶ x64 assembly (in memory)
   ▼  src/asm.yi     (1159 lines)  x64 assembly    ──▶ ExeImage (.text, .data, relocs)
   ▼  src/pe.yi       (478 lines)  ExeImage        ──▶ PE32+ executable (5,120 bytes)
```

This tour traces `examples/00_hello_world.yi` through each stage:

```yi
fun main(): void {
    print("Hello, Yi!\n")
}
```

---

## 1. Driver — `src/yi.yi` (144 lines)

`src/yi.yi` is the entire entry point (`main` is 10 lines):

1. `parse_driver_options()` reads `-o <exe>`, optional `--asm <path>`, and one or more `.yi` input paths from the built-in `argv: str[]`.
2. `merge_inputs()` lexes and parses every input file into an `AstProgram` and merges their `extern`, `type`, and `fun` lists into one flat namespace. Only the first file contributes `main` (which is how the compiler links its own 6 source files together without a module system).
3. `emit_program()` lowers the AST into an in-memory byte buffer (`e.out_buf`), optionally dumping it if `--asm` was passed.
4. `assemble_text()` encodes the assembly directly from memory into an `ExeImage`.
5. `pe_write_exe()` writes the final `.exe` to disk.

---

## 2. Lexer — `src/lexer.yi` (441 lines)

`lex(src: str)` makes a single linear scan over the ASCII source bytes and returns a flat `Token[]` where each `Token` is `{ kind: str, text: str, line: i64 }`.

Design choices that keep the lexer and parser simple:

- **Newlines are tokens (`NL`)**: statements end at newlines instead of semicolons; `;` is rejected outright.
- **ASCII-only literals**: string and char literals decode `\n`, `\r`, `\t`, `\\`, `\"`, `\'`, `\0` and reject non-ASCII bytes.
- **Range-checked integers**: both decimal and `0x...` hex literals are checked lexicographically against `9223372036854775807` (`i64` max) at lex time (`decimal_literal_fits_i64` / `hex_literal_fits_i64`).

For `00_hello_world.yi`, `lex()` emits:

```text
KW("fun"), IDENT("main"), LPAREN, RPAREN, COLON, IDENT("void"), LBRACE, NL,
IDENT("print"), LPAREN, STR("Hello, Yi!\n"), RPAREN, NL,
RBRACE, NL, EOF
```

---

## 3. Parser — `src/parser.yi` (809 lines)

`parse_program(p: Parser)` is a classic hand-written recursive-descent parser with an explicit precedence ladder (`||` → `&&` → equality → comparisons → bitwise `|`/`&` → shifts `<<`/`>>` → `+`/`-` → `*`/`/`/`%` → unary `-`/`!`).

Because Yi has no sum types or inheritance, the AST uses two compact tagged records plus typed top-level containers:

- Top-level: `AstProgram` holds `AstFunDef[]`, `AstStructDef[]`, and `AstExternDef[]`.
- Statements & expressions: `AstStmt` and `AstExpr` carry a `kind: str` tag (`"let"`, `"if"`, `"for"`, `"call"`, `"bin"`, `"field"`, `"index"`, …) with fixed fields.
- **Compile-time `embed("path")`**: resolved during parsing relative to `p.source_path` using direct `CreateFileA` / `CloseHandle` existence checks (`extern "kernel32.dll"`). This is how `src/codegen.yi` embeds all 12 `runtime/*.asm` files right into `yi.exe`.

For `00_hello_world.yi`, the AST is a single `AstFunDef("main", "void", [], [AstStmt("expr", AstExpr("call", "print", [AstExpr("str", "Hello, Yi!\n")]))])`.

---

## 4. Code Generator — `src/codegen.yi` (1,600 lines)

`emit_program(e: EmitterState, ast: AstProgram)` writes private x86-64 assembly text into `e.out_buf` (using bulk `extend(e.out_buf, s)` so string concatenation never allocates temporary `u8[]` buffers).

Running `.\build\yi.exe --asm hello.asm examples\00_hello_world.yi` shows the exact assembly emitted for `00_hello_world.yi` (before the runtime helpers):

```asm
section .data
_written:
    dd 0
_heap:
    dq 0
_argv:
    dq 0
_str_1:
    db 72, 101, 108, 108, 111, 44, 32, 89, 105, 33, 10, 0
_str_obj_1:
    dq _str_1
    dq 11

section .text

_start:
    push rbp
    mov rbp, rsp
    sub rsp, 0x00000030
    call GetProcessHeap
    mov [_heap], rax
    call _argv_init
    mov [_argv], rax
    lea rax, [_str_obj_1]
    mov [rbp-8], rax
    mov ecx, -11
    call GetStdHandle
    mov rcx, rax
    mov rax, [rbp-8]
    mov rdx, [rax]
    mov r8, [rax+8]
    lea r9, [_written]
    sub rsp, 16
    mov qword [rsp+32], 0
    call WriteFile
    add rsp, 16
    mov ecx, 0
    call ExitProcess
```

Five small design tricks make codegen short and predictable:

1. **Everything evaluates into `rax`**, and nested sub-expressions spill to reusable stack temp slots (`[rbp-N]`). At each statement boundary `temp_count` resets to `0`, while `temp_peak` tracks the function's high-water mark.
2. **Back-patched stack frames**: function prologues emit a fixed-width placeholder `sub rsp, 0x00000000`, remember its byte offset `alloc_size_patch` inside `e.out_buf`, and overwrite the 8 hex digits in place once the function body finishes — guaranteeing 16-byte stack alignment + 32-byte Win64 shadow space without a separate pre-pass.
3. **Zero-initialized locals**: every non-parameter local slot is cleared once at function entry (`mov qword [rbp-slot], 0`), preventing uninitialized garbage pointers even when a `let` lives inside a branch or loop.
4. **Static string descriptors**: string literals emit both their NUL-terminated bytes (`_str_1`) and their 16-byte `{ data, len }` header (`_str_obj_1`) directly in `.data`. Loading a string literal is a single `lea rax, [_str_obj_1]` — zero heap allocations.
5. **Embedded runtime**: after all user functions, `emit_program` appends the 12 `runtime/*.asm` files via `embed("../runtime/*.asm")`, making the compiled `yi.exe` completely self-contained.

---

## 5. Assembler — `src/asm.yi` (1,159 lines)

`assemble_text(text: str)` encodes the exact x86-64 subset emitted by `codegen.yi` and `runtime/*.asm` in a single pass into an `ExeImage`:

```yi
type ExeImage {
    text: u8[]              # machine code bytes (.text)
    data: u8[]              # static bytes & descriptors (.data)
    symbols: AsmSymbol[]    # labels + extern declarations
    symbol_buckets: i64[]   # 16,384-bucket open-chained hash table
    relocs: AsmReloc[]      # unresolved fixups for pe.yi
    entry_offset: i64       # offset of _start in .text
    section: i64            # 1 = .text, 2 = .data
    scope: str              # current global label (for .local labels)
}
```

Why it stays under 1,200 lines:

- **Fixed register table**: encodes `rax..r11` (64/32/8-bit), REX prefixes, ModR/M + SIB addressing (`[base + index*scale + disp]`), and RIP-relative symbol operands (`[rel sym]` / `[sym]`).
- **Hash-interned symbols**: every symbol name is interned once into `symbol_buckets` (16,384 buckets), so `AsmReloc` stores an integer `symbol_index` rather than re-scanning strings.
- **Only three relocation kinds**:
  - `kind == 1` — 32-bit PC-relative branch/call (`call`, `jmp`, `jcc`)
  - `kind == 2` — 32-bit RIP-relative memory operand (`lea rax, [_str_obj_1]`, `mov [_heap], rax`)
  - `kind == 3` — 64-bit absolute address in `.data` (`dq _str_1` inside `_str_obj_1`)

When `asm.yi` finishes `00_hello_world.yi`, `.text` contains machine code for `_start` plus the runtime helpers, `.data` contains `_written`, `_heap`, `_argv`, `_str_1`, and `_str_obj_1`, and every cross-symbol reference sits in `image.relocs` waiting for final section RVAs.

---

## 6. PE32+ Writer — `src/pe.yi` (478 lines)

`pe_build_exe(image: ExeImage, externs: AstExternDef[])` turns `ExeImage` into a runnable Windows x64 executable in seven steps:

1. **Collect imports (`pe_collect_imports` / `pe_make_dlls`)**: matches referenced external symbols against the 11 built-in `kernel32.dll` imports plus any user `extern "some.dll" fun ...` declarations (e.g. `user32.dll!MessageBoxA` in `examples/06_win32_msgbox.yi`), grouped by DLL.
2. **Append import thunks (`pe_add_thunks`)**: appends one 6-byte stub per imported function to the end of `.text`:
   ```text
   FF 25 <disp32>    ; jmp qword ptr [rip + disp32]  (targets IAT slot in .rdata)
   ```
3. **Lay out 3 sections** (4 KiB virtual alignment, 512 B file alignment):
   - `0x0000` (file `0x000..0x400`): DOS stub + PE signature + COFF header (`Machine = 0x8664`, `TimeDateStamp = 0`) + PE32+ Optional Header (`Magic = 0x020B`, fixed `ImageBase = 0x140000000`, `Subsystem = WINDOWS_CUI`, `DllCharacteristics = 0x0100` `NX_COMPAT`) + 3 section headers.
   - `.text` (`RVA = 0x1000`): machine code + import thunks, padded to 512 B with `0xCC` (`int3`).
   - `.rdata` (`RVA = align4k(0x1000 + text.len)`): Import Directory Table, Import Lookup Tables (ILT), Import Address Tables (IAT), Hint/Name entries, and DLL name strings.
   - `.data` (`RVA = align4k(rdata_rva + rdata.len)`): mutable globals + static string bytes and descriptors.
4. **Patch thunks & relocations (`pe_patch_thunks`, `pe_patch_relocs`)**:
   - Each thunk's `disp32` is patched to `iat_rva - (thunk_rva + 6)`.
   - `kind 1` & `kind 2` patch `target_rva + addend - (source_rva + offset + 4)`.
   - `kind 3` patches `0x140000000 + target_rva + addend` (no `.reloc` section is needed because ASLR is disabled).

For `00_hello_world.yi`, the complete binary on disk is:

| Region | File offset | RVA | Virtual size | File size |
| --- | --- | --- | ---: | ---: |
| Headers (DOS + PE32+ + 3 section headers) | `0x0000` | `0x0000` | 1,024 B | 1,024 B |
| `.text` (`_start` + runtime + 11 thunks) | `0x0400` | `0x1000` | 2,592 B | 3,072 B |
| `.rdata` (`kernel32.dll` import directory + IAT/ILT) | `0x1000` | `0x2000` | 373 B | 512 B |
| `.data` (`_written`, `_heap`, `_argv`, `_str_1`, `_str_obj_1`) | `0x1200` | `0x3000` | 48 B | 512 B |
| **Total** | | | | **5,120 B (5 KB)** |

---

## 7. Runtime Helpers — `runtime/*.asm` (12 files, 717 lines)

Every compiled Yi program links in the same twelve Win64-ABI-clean assembly routines (no non-volatile registers clobbered, only 11 implicit `kernel32.dll` imports):

| File | Lines | Responsibility |
| --- | ---: | --- |
| `runtime/argv.asm` | 88 | Parse `GetCommandLineA()` into global `argv: str[]` (quote-aware, unbounded count) |
| `runtime/arr_push.asm` | 87 | `_arr_reserve` (geometric growth) + `_arr_push` for 1-byte (`u8[]`) and 8-byte arrays |
| `runtime/extend_u8.asm` | 44 | Bulk byte-span append for `extend(dst: u8[], src: u8[] \| str)` |
| `runtime/str_alloc.asm` | 50 | Allocate 16-byte `str` header + NUL-terminated copy on Windows process heap |
| `runtime/str_cat.asm` | 65 | String concatenation (`+`) |
| `runtime/str_slice.asm` | 21 | Half-open `str_slice(s, start, end)` (tail-calls `_str_alloc`) |
| `runtime/str_equal.asm` | 33 | Exact length + byte-by-byte string comparison (leaf function, embedded-NUL safe) |
| `runtime/itoa.asm` | 91 | Signed 64-bit integer to `str` |
| `runtime/embed.asm` | 52 | Copy embedded static bytes into a fresh mutable `u8[]` |
| `runtime/bytes.asm` | 7 | `bytes(s)` — tail-calls `_embed_bytes` |
| `runtime/read_file.asm` | 97 | `CreateFileA` + `GetFileSize` + `ReadFile` into `u8[]` |
| `runtime/write_file.asm` | 82 | `CreateFileA` + `WriteFile` loop |

---

## 8. The 1:1 Mirror & Fixed-Point Bootstrap

`stage0/` is a pure-Python mirror of `src/` — same stages, same assembly dialect, same PE32+ layout, zero external tools:

| Stage | Bootstrap (`stage0/`, Python) | Self-hosted (`src/`, Yi) |
| --- | --- | --- |
| Driver | `stage0/yi.py` (186 lines) | `src/yi.yi` (144 lines) |
| Lexer | `stage0/lexer.py` (129 lines) | `src/lexer.yi` (441 lines) |
| Parser & AST | `stage0/parser.py` + `ast_nodes.py` (648 lines) | `src/parser.yi` (809 lines) |
| Codegen | `stage0/codegen.py` (994 lines) | `src/codegen.yi` (1,600 lines) |
| Assembler | `stage0/asm.py` (540 lines) | `src/asm.yi` (1,159 lines) |
| PE32+ Writer | `stage0/pe.py` (221 lines) | `src/pe.yi` (478 lines) |
| **Total** | **2,718 lines** | **4,631 lines** |

Running `python build.py --clean` executes a three-generation bootstrap:

1. **Seed (`build/seed/yi-seed.exe`)**: Python `stage0/yi.py` compiles `src/*.yi` in ~0.4 s.
2. **Gen 1 (`build/gen1/yi.exe`)**: `yi-seed.exe` compiles `src/*.yi` into a 174,592-byte standalone executable (~0.10 s).
3. **Gen 2 (`build/gen2/yi.exe`)**: `gen1/yi.exe` compiles `src/*.yi` again (~0.10 s).
4. **Fixed-point check**: `sha256(gen1/yi.exe) == sha256(gen2/yi.exe)` must match bit-for-bit (`d59be9ffd996b9d9b4222393435d91ebd9c30d5fc6d3ce18b2f5ee8c192d698a`). Notably, replacing the earlier NASM-based stage-0 with pure-Python `asm.py`/`pe.py` converged to the **exact same SHA-256** — two independent seed toolchains reaching the identical self-hosted binary.

---

## Try it yourself

```powershell
# 1. Inspect the x64 assembly generated for Hello World
.\build\yi.exe --asm hello.asm -o hello.exe examples\00_hello_world.yi

# 2. Build a 6 KB native `wc` CLI tool and run it on this tour
.\build\yi.exe -o wc.exe examples\05_wc.yi
.\wc.exe docs\tour.md

# 3. Build a 5 KB native Win32 GUI popup (direct user32.dll import)
.\build\yi.exe -o msgbox.exe examples\06_win32_msgbox.yi
.\msgbox.exe

# 4. Reproduce the clean 3-stage bootstrap fixed point from scratch
python build.py --clean
```
