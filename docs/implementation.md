# Implementation Notes

## Bootstrap chain

```text
stage0 (pure Python)   ──▶ build/seed/yi-seed.exe
yi-seed.exe            ──▶ build/gen1/yi.exe
gen1/yi.exe            ──▶ build/gen2/yi.exe
assert bytes(gen1) == bytes(gen2)
```

- **Stage-0 (`stage0/`)** is a ~2,833-line pure-Python compiler (standard library only, zero external tools) that mirrors the self-hosted pipeline 1-to-1: `lexer.py`, `parser.py`, `codegen.py`, `asm.py` (x86-64 encoder), `pe.py` (Windows PE32+ writer), and `elf.py` (Linux static ELF64 writer). It exists solely to produce the initial `yi-seed`.
- **Self-hosted compiler (`src/`)** is a ~4,800-line portable Yi program compiled from 7 files (`yi.yi`, `lexer.yi`, `parser.yi`, `codegen.yi`, `asm.yi`, `pe.yi`, `elf.yi`) with zero OS-specific `extern` calls. Every built compiler embeds both OS runtimes and natively cross-compiles both `--target windows` and `--target linux`.

## Self-hosted pipeline

```text
.yi source ─▶ lexer.yi ─▶ parser.yi ─▶ codegen.yi ─▶ asm.yi ─┬─▶ pe.yi  ─▶ Windows PE32+ (.exe)
                                                              └─▶ elf.yi ─▶ Linux ELF64 (static)
```

1. **Lexer (`src/lexer.yi`)** — scans ASCII source into a flat `Token[]`, preserving newlines as statement terminators and rejecting semicolons and non-ASCII literals.
2. **Parser (`src/parser.yi`)** — recursive-descent parser returning typed records for top-level structure (`AstProgram`, `AstFunDef`, `AstStructDef`, `AstExternDef`) and tagged records for expressions (`AstExpr`) and statements (`AstStmt`). Resolves `embed("...")` files at parse time via portable `file_exists()`.
3. **Code generator (`src/codegen.yi`)** — lowers the AST into private OS-independent x64 assembly text in memory (`e.out_buf`), targeting the minimal OS runtime boundary (`_rt_init`, `_rt_alloc`, `_rt_print`, `_rt_exit`, `_file_exists`, `_host_os`, `_read_file`, `_write_file`), and appends the 9 portable helpers plus either `windows_os.asm` or `linux_os.asm` embedded via `embed("../runtime/*.asm")`.
4. **Assembler (`src/asm.yi`)** — encodes the compiler's x64 assembly subset (including `syscall`) into `.text` and `.data` byte buffers. Symbol names are interned once into a fixed 16,384-bucket hash table so forward references and relocations carry stable symbol indices without repeated linear scans.
5. **PE32+ writer (`src/pe.yi`)** — builds a deterministic 3-section Windows PE32+ executable (`.text`, `.rdata` with IAT/ILT import descriptors, `.data`) at fixed `ImageBase = 0x140000000` (`NX_COMPAT`, zero timestamp).
6. **ELF64 writer (`src/elf.yi`)** — builds a deterministic static Linux x86-64 ELF64 executable (`ET_EXEC`, `EM_X86_64`, base `0x400000`, two W^X `PT_LOAD` segments: RX headers + `.text`, RW `.data`) with zero libc and zero dynamic linker.

## Runtime layouts

- **String (`str`, 16 bytes)**: `{ data: &u8, len: i64 }` with a trailing NUL byte in the buffer. String literals point directly to prebuilt descriptors in `.data` (zero heap allocations); `str_new`, `str_cat`, `str_slice`, and `itoa` allocate on the Windows process heap.
- **Dynamic array (`T[]`, 24 bytes)**: `{ data: &T, len: i64, cap: i64 }`. `u8[]` stores 1-byte elements; all other arrays store 8-byte elements (integers or object references).
- **Product types**: every field occupies a fixed 8-byte slot (`offset = index * 8`, `size = field_count * 8`). `u8` fields read/write the low byte of their slot.

## Calling convention & stack frames

- Entry point symbol is `_start` (initializes the process heap handle and `argv`, then jumps into `main`).
- Calls follow the Windows x64 ABI (`rcx`, `rdx`, `r8`, `r9`, 32-byte shadow space, 16-byte stack alignment).
- Yi functions accept up to 4 register arguments; `extern` Win32 calls spill arguments 5+ onto the stack.
- Expression intermediates use stack temporary slots reset at each statement boundary; a back-patched stack subtraction sets the exact frame size after code generation for each function.

## Runtime helpers (`runtime/*.asm`)

Eleven small x64 assembly files (~1,167 lines total) split cleanly into **9 portable helpers** (`arr_push`, `extend_u8`, `str_alloc`, `str_cat`, `str_slice`, `str_equal`, `itoa`, `embed`, `bytes`) and **2 OS adapters**:

- `runtime/windows_os.asm` — implements `_rt_init`, `_rt_alloc` (`HeapAlloc`), `_rt_print`, `_rt_exit`, `_file_exists`, `_host_os`, `_argv_init`, `_read_file`, and `_write_file` on top of 10 `kernel32.dll` APIs.
- `runtime/linux_os.asm` — implements the exact same interface via raw Linux x86-64 `syscall`s (`read`, `write`, `open`, `close`, `lseek`, `mmap` 1 MiB bump arena, `fchmod` auto-`0755` for `\x7fELF` outputs, `exit_group`) with zero libc.

Both `stage0/` and `src/` share the exact same `runtime/` files; `src/codegen.yi` embeds all 11 files into the compiled compiler binary so every `yi.exe` / `yi` can natively cross-compile either target without external files.

## Determinism contract

- `.gitattributes` enforces LF line endings for `*.yi` and `*.asm` so embedded runtime bytes and compiler sources are invariant across Git `core.autocrlf` configurations on Windows.
- `pe.yi` writes deterministic headers (zero timestamp) and preserves relocation order.
- `python build.py` fails unless `gen1/yi.exe` and `gen2/yi.exe` are byte-for-byte identical.
