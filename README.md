# Yi (易)

[![CI](https://github.com/picasso250/yi-lang/actions/workflows/ci.yml/badge.svg)](https://github.com/picasso250/yi-lang/actions/workflows/ci.yml)

> **Simple, Transforming, Unchanging.**  
> 简易（极简实现）· 变易（原生自举）· 不易（字节级不动点）

**A minimal, self-hosting native x86-64 compiler for Windows (PE32+) and Linux (static ELF64, zero libc) — zero external tools (no GCC, no LLVM, no NASM, no MSVC, no ld, no pip packages). Only Python 3 to hatch the initial seed.**

```text
Python stage-0 (stdlib only)  ──▶  yi-seed     (~0.4 s)
yi-seed                       ──▶  gen1/yi     (180 KB, standalone dual-target)
gen1/yi                       ──▶  gen2/yi     (byte-identical SHA-256)
Windows yi.exe ◄──────────── cross-OS fixed point ────────────▶ Linux yi
```

Once bootstrapped, a single **~180 KB** standalone `yi.exe` (Windows) or `yi` (Linux) compiles `.yi` source directly into deterministic native executables (Hello World is **5 KB** PE32+ on Windows / **4 KB** static ELF64 on Linux), natively cross-compiles between both OSes via `--target windows|linux`, and recompiles itself in **~0.15 seconds** to a cross-OS byte-identical fixed point.

## What Yi looks like

```yi
type Item {
    label: str
    value: i64
}

fun main(): void {
    let items = new Item[]
    let i = 1
    for i <= 3 {
        let item = new Item
        item.label = "step " + itoa(i)
        item.value = i * 10
        push(items, item)
        i = i + 1
    }
    i = 0
    for i < items.len {
        print(items.data[i].label + " = " + itoa(items.data[i].value) + "\n")
        i = i + 1
    }
}
```

## Why this exists

Most minimal self-hosting compilers either transpile to C (relying on GCC/Clang) or shell out to an external assembler and linker. **Yi** keeps the entire native toolchain small enough to read in an afternoon:

| Component | Files | Lines | Role |
| --- | --- | ---: | --- |
| [`stage0/`](stage0/) | 8 `.py` | ~2,833 | Pure-Python bootstrap compiler, x64 assembler (`asm.py`), PE32+ (`pe.py`) & ELF64 (`elf.py`) writers |
| [`src/`](src/) | 7 `.yi` | ~4,800 | Self-hosted mirror: lexer, parser, x64 codegen, x64 assembler, PE32+ & ELF64 writers |
| [`runtime/`](runtime/) | 11 `.asm` | ~1,167 | 9 portable x64 helpers + `windows_os.asm` (`kernel32.dll`) & `linux_os.asm` (raw `syscall`, zero libc) |

## Quick start (Windows x64 & Linux x64)

Prerequisites for initial bootstrap only:
- **Python 3.10+** (standard library only)

No NASM, no MSVC, no MinGW/GCC, no `ld`, no `libc`, no Windows SDK, and no `pip` packages are needed.

```powershell
# Windows x64
python build.py                                           # stage0 -> seed -> gen1 == gen2
python test.py                                            # run all tests
.\build\yi.exe -o hello.exe examples\00_hello_world.yi    # 5 KB native PE32+
.\build\yi.exe -o wc.exe examples\05_wc.yi                # 6 KB native `wc` CLI
.\build\yi.exe -o msgbox.exe examples\06_win32_msgbox.yi  # 5 KB native Win32 GUI popup
.\build\yi.exe --target linux -o hello-linux examples\00_hello_world.yi  # cross-compile 4 KB ELF64
```

```bash
# Linux x64 (zero GCC, zero libc)
python3 build.py                                          # stage0 -> seed -> gen1 == gen2
python3 test.py                                           # run all tests
./build/yi -o hello examples/00_hello_world.yi && ./hello # 4 KB static ELF64
./build/yi -o wc examples/05_wc.yi && ./wc README.md      # native `wc` CLI
./build/yi --target windows -o hello.exe examples/00_hello_world.yi      # cross-compile 5 KB PE32+
```

You can copy `build/yi.exe` (or `build/yi` on Linux) to any empty folder and compile for **either** Windows or Linux with **no Python and no runtime directory** — both OS runtimes are embedded inside the compiler executable via `embed()`.

### Compiler CLI

```powershell
yi [--target windows|linux] [-o output] [--asm output.asm] <main.yi> [extra.yi ...]
```

- Default `--target` is the host OS (`windows` → default output `a.exe`; `linux` → default output `a.out`).
- Generated x64 assembly is handed to the built-in assembler in memory; pass `--asm path.asm` if you want to inspect it on disk.
- Multiple input files are merged into one compilation unit (first file provides `main`).

## Reading guide (7 files, top to bottom)

Start with [`src/`](src/) to see the complete self-hosted pipeline:

1. [`src/yi.yi`](src/yi.yi) (~166 lines) — CLI driver (`--target`, `-o`, `--asm`) and multi-file AST merge
2. [`src/lexer.yi`](src/lexer.yi) (~441 lines) — hand-written ASCII lexer
3. [`src/parser.yi`](src/parser.yi) (~804 lines) — recursive-descent parser and AST records
4. [`src/codegen.yi`](src/codegen.yi) (~1,596 lines) — AST to private x64 assembly text + `embed()` runtime
5. [`src/asm.yi`](src/asm.yi) (~1,162 lines) — x86-64 instruction encoder with hash-interned symbols
6. [`src/pe.yi`](src/pe.yi) (~478 lines) — deterministic Windows PE32+ executable & import-table writer
7. [`src/elf.yi`](src/elf.yi) (~153 lines) — deterministic static Linux x86-64 ELF64 writer

## Intentional scope & non-goals

To keep the full native self-hosting chain easy to read and verify, the language is deliberately minimal:

- **x86-64 only (Windows PE32+ & Linux static ELF64)**: Windows supports direct arbitrary DLL `extern` imports; Linux emits zero-libc static `syscall` executables.
- **Minimal type system**: `i64`, `u8`, `str`, heap product types (`type Name { ... }`), dynamic arrays (`T[]`), and `void`.
- **Simple calling & memory model**: up to 4 parameters for Yi functions (arbitrary argument count for `extern` Win32 calls), heap allocation reclaimed at process exit (no GC or `free`).
- **Whole-program compilation**: no module/import system, no generics, no error recovery.

## Documentation

- [30-minute compiler tour](docs/tour.md) — trace `00_hello_world.yi` through all 6 self-hosted files, the 1:1 `stage0/` mirror, and the fixed-point proof
- [Language reference](docs/language.md) — syntax, types, builtins, `extern` Win32 FFI, and `embed()`
- [Implementation notes](docs/implementation.md) — pipeline, ABI, memory layout, and bootstrap contract

## License

[MIT](LICENSE)
