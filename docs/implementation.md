# Implementation Notes

## Bootstrap chain

```text
stage0 (Python + NASM) ──▶ build/seed/yi-seed.exe
yi-seed.exe            ──▶ build/gen1/yi.exe
gen1/yi.exe            ──▶ build/gen2/yi.exe
assert bytes(gen1) == bytes(gen2)
```

- **Stage-0 (`stage0/`)** is a ~2,494-line Python compiler that parses `.yi` files, emits NASM x64 assembly, runs NASM to produce a COFF `.obj`, and links it into a Windows PE32+ executable using its own pure-Python linker (`stage0/link.py`, handling both `REL32` and `ADDR64` relocations). It exists solely to produce the initial `yi-seed.exe`.
- **Self-hosted compiler (`src/`)** is a ~4,631-line Yi program compiled from 6 files (`yi.yi`, `lexer.yi`, `parser.yi`, `codegen.yi`, `asm.yi`, `pe.yi`). After `yi-seed.exe` exists, NASM and Python are no longer involved in compilation.

## Self-hosted pipeline

```text
.yi source ─▶ lexer.yi ─▶ parser.yi ─▶ codegen.yi ─▶ asm.yi ─▶ pe.yi ─▶ .exe
```

1. **Lexer (`src/lexer.yi`)** — scans ASCII source into a flat `Token[]`, preserving newlines as statement terminators and rejecting semicolons and non-ASCII literals.
2. **Parser (`src/parser.yi`)** — recursive-descent parser returning typed records for top-level structure (`AstProgram`, `AstFuncDef`, `AstStructDef`, `AstExternDef`) and tagged records for expressions (`AstExpr`) and statements (`AstStmt`). Resolves `embed("...")` files at parse time.
3. **Code generator (`src/codegen.yi`)** — lowers the AST into private x64 assembly text in memory (`e.out_buf`), zero-initializes non-parameter local slots once at function entry, emits static `{ data, len }` string literal descriptors in `.data`, lowers string equality to `_str_equal` and `push()` to `_arr_push`, and appends the 12 runtime helpers embedded at bootstrap time via `embed("../runtime/*.asm")`.
4. **Assembler (`src/asm.yi`)** — encodes the compiler's x64 assembly subset into `.text` and `.data` byte buffers. Symbol names are interned once into a fixed 16,384-bucket hash table so forward references and relocations carry stable symbol indices without repeated linear scans.
5. **PE32+ writer (`src/pe.yi`)** — builds a deterministic 3-section Windows PE32+ executable (`.text`, `.rdata` with IAT/ILT import descriptors, `.data`), patches RIP-relative thunks/relocations and `.data` `ADDR64` relocations against fixed `ImageBase = 0x140000000` (`NX_COMPAT`, no ASLR / `.reloc` / `.pdata`), and writes the final `.exe` with zero timestamp for reproducible builds.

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

Twelve small Win64-ABI-clean x64 assembly routines (~717 lines total) implement byte-defined string equality (`_str_equal`), shared array capacity growth (`_arr_reserve`, `_arr_push`, `_extend_u8` accepting any read-only `{ data, len }` byte span), heap strings (`_str_alloc`, `_str_cat`, `_str_slice`, `_itoa`), byte buffers (`_embed_bytes`, `_bytes`), Windows command-line parsing (`_argv_init`), and `CreateFileA`/`ReadFile`/`WriteFile` I/O. Both `stage0` and `src/` share the exact same `runtime/` files; `src/codegen.yi` embeds them into the compiled `yi.exe` binary so the compiler is completely self-contained.

## Determinism contract

- `.gitattributes` enforces LF line endings for `*.yi` and `*.asm` so embedded runtime bytes and compiler sources are invariant across Git `core.autocrlf` configurations on Windows.
- `pe.yi` writes deterministic headers (zero timestamp) and preserves relocation order.
- `python build.py` fails unless `gen1/yi.exe` and `gen2/yi.exe` are byte-for-byte identical.
