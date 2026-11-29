# A 30-Minute Tour of the Yi Compiler

Yi (易) is small enough that you can read the entire native compiler — from raw ASCII source bytes to a runnable Windows PE32+ executable — in one sitting.

There is no LLVM, no C transpiler, no external assembler, no external linker, and no libc. Every stage lives in seven `.yi` files (4,800 lines) plus eleven tiny runtime assembly files (1,167 lines):

```text
examples/00_hello_world.yi (78 bytes)
   │
   ▼  src/yi.yi       (166 lines)  CLI options (--target, -o, --asm) & multi-file merge
   ▼  src/lexer.yi    (441 lines)  source text     ──▶ Token[]
   ▼  src/parser.yi   (804 lines)  Token[]         ──▶ AstProgram
   ▼  src/codegen.yi (1596 lines)  AstProgram      ──▶ OS-neutral x64 assembly (in memory)
   ▼  src/asm.yi     (1162 lines)  x64 assembly    ──▶ ExeImage (.text, .data, relocs)
   ├──▶ src/pe.yi     (478 lines)  ExeImage        ──▶ Windows PE32+ executable (5 KB)
   └──▶ src/elf.yi    (153 lines)  ExeImage        ──▶ Linux static ELF64 executable (4 KB)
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

## 7. Static Linux ELF64 Writer — `src/elf.yi` (153 lines)

Targeting Linux x86-64 without `libc` or a dynamic linker is even simpler than PE32+. `elf_build_exe(image: ExeImage)` writes a 64-byte `Elf64_Ehdr` (`ET_EXEC`, `EM_X86_64`) and two W^X `PT_LOAD` program headers (`PF_R|PF_X` for headers + `.text` at `0x400000`, `PF_R|PF_W` for `.data` at the next 4 KiB page boundary), then patches the exact same `rel32` and `abs64` relocations produced by `src/asm.yi`.

For `00_hello_world.yi`, the complete static Linux binary is **4,170 bytes (~4 KB)** — zero `libc`, zero dynamic loader, executable immediately (`_write_file` automatically applies `0755` permissions whenever a written buffer begins with `\x7fELF`).

---

## 8. Runtime Helpers — `runtime/*.asm` (11 files, 1,167 lines)

Nine portable x64 assembly routines handle strings, arrays, `itoa`, and embedded bytes (`arr_push`, `extend_u8`, `str_alloc`, `str_cat`, `str_slice`, `str_equal`, `itoa`, `embed`, `bytes`), calling into one of two OS adapters:

- `runtime/windows_os.asm` (365 lines) — `_rt_init`, `_rt_alloc` (`HeapAlloc`), `_rt_print`, `_rt_exit`, `_file_exists`, `_host_os`, `_argv_init`, `_read_file`, `_write_file` via 10 `kernel32.dll` imports.
- `runtime/linux_os.asm` (383 lines) — the exact same interface via raw Linux `syscall`s (`read`, `write`, `open`, `close`, `lseek`, 1 MiB `mmap` bump allocator, `fchmod`, `exit_group`), reading `argc`/`argv` straight from the kernel entry stack.

Both adapters are embedded into every compiled `yi` binary via `embed("../runtime/*.asm")`, so every standalone binary natively cross-compiles both targets.

---

## 9. The 1:1 Mirror & Cross-OS Fixed-Point Bootstrap

`stage0/` is a pure-Python mirror of `src/` — same stages, same assembly dialect, same PE32+ and ELF64 layouts, zero external tools:

| Stage | Bootstrap (`stage0/`, Python) | Self-hosted (`src/`, Yi) |
| --- | --- | --- |
| Driver | `stage0/yi.py` (201 lines) | `src/yi.yi` (166 lines) |
| Lexer | `stage0/lexer.py` (129 lines) | `src/lexer.yi` (441 lines) |
| Parser & AST | `stage0/parser.py` + `ast_nodes.py` (648 lines) | `src/parser.yi` (804 lines) |
| Codegen | `stage0/codegen.py` (973 lines) | `src/codegen.yi` (1,596 lines) |
| Assembler | `stage0/asm.py` (543 lines) | `src/asm.yi` (1,162 lines) |
| PE32+ Writer | `stage0/pe.py` (221 lines) | `src/pe.yi` (478 lines) |
| ELF64 Writer | `stage0/elf.py` (118 lines) | `src/elf.yi` (153 lines) |
| **Total** | **2,833 lines** | **4,800 lines** |

Running `python build.py --clean` on **either Windows or Linux** executes a three-generation native bootstrap (`seed → gen1 → gen2`, asserting `gen1 == gen2`). In CI, the Windows and Linux runners also cross-compile each other and assert:

- `yi.exe` built natively on Windows == `yi.exe` cross-compiled on Linux (byte-for-byte identical)
- `yi` built natively on Linux == `yi` cross-compiled on Windows (byte-for-byte identical)

---

## Try it yourself

```powershell
# 1. Inspect the x64 assembly generated for Hello World
.\build\yi.exe --asm hello.asm -o hello.exe examples\00_hello_world.yi

# 2. Build a 6 KB native `wc` CLI tool and run it on this tour
.\build\yi.exe -o wc.exe examples\05_wc.yi
.\wc.exe docs\tour.md

# 3. Cross-compile a 4 KB static Linux ELF64 executable from Windows
.\build\yi.exe --target linux -o hello-linux examples\00_hello_world.yi

# 4. Reproduce the clean 3-stage bootstrap fixed point from scratch
python build.py --clean
```
