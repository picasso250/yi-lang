# Yi (易)

[![CI](https://github.com/picasso250/yi-lang/actions/workflows/ci.yml/badge.svg)](https://github.com/picasso250/yi-lang/actions/workflows/ci.yml)

> **Simple, Transforming, Unchanging.**  
> 简易（极简实现）· 变易（原生自举）· 不易（字节级不动点）

**A minimal, self-hosting native x86-64 compiler for Windows — zero external tools (no GCC, no LLVM, no NASM, no MSVC, no pip packages). Only Python 3 to hatch the initial seed.**

```text
Python stage-0 (stdlib only)  ──▶  yi-seed.exe  (~0.5 s)
yi-seed.exe                   ──▶  gen1/yi.exe  (170 KB, standalone)
gen1/yi.exe                   ──▶  gen2/yi.exe  (byte-identical SHA-256)
```

Once bootstrapped, a single **170 KB** standalone `yi.exe` compiles `.yi` source directly into deterministic Windows PE32+ executables (a Hello World `.exe` is **5 KB**) and recompiles itself in **~0.10 seconds** to a byte-identical fixed point.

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
| [`stage0/`](stage0/) | 7 `.py` | ~2,718 | Pure-Python bootstrap compiler, x64 assembler (`asm.py`) & PE32+ writer (`pe.py`) |
| [`src/`](src/) | 6 `.yi` | ~4,631 | Self-hosted mirror: lexer, parser, x64 codegen, x64 assembler, PE32+ writer |
| [`runtime/`](runtime/) | 12 `.asm` | ~717 | Tiny Windows x64 helpers (strings, arrays, file I/O, argv), embedded into `yi.exe` |

## Quick start (Windows x64)

Prerequisites for initial bootstrap only:
- **Python 3.10+** (standard library only)

No NASM, no MSVC, no MinGW/GCC, no Windows SDK, and no `pip` packages are needed.

```powershell
# 1. Bootstrap stage0 -> seed -> gen1 == gen2 (fixed-point check)
python build.py

# 2. Run all tests (stage0 surface + stage0 e2e + fixed point + self-hosted suites)
python test.py

# 3. Compile and run examples using the standalone self-hosted compiler
.\build\yi.exe -o hello.exe examples\00_hello_world.yi
.\hello.exe

.\build\yi.exe -o wc.exe examples\05_wc.yi           # 6 KB native `wc` CLI
.\wc.exe README.md

.\build\yi.exe -o msgbox.exe examples\06_win32_msgbox.yi  # 5 KB native Win32 GUI popup
.\msgbox.exe
```

You can copy `build\yi.exe` to any empty folder on Windows x64 and compile programs with **no Python and no runtime directory** — the runtime assembly is embedded inside the compiler executable via `embed()`.

### Compiler CLI

```powershell
yi.exe [-o output.exe] [--asm output.asm] <main.yi> [extra.yi ...]
```

- Default output executable is `a.exe`.
- Generated x64 assembly is handed to the built-in assembler in memory; pass `--asm path.asm` if you want to inspect it on disk.
- Multiple input files are merged into one compilation unit (first file provides `main`).

## Reading guide (6 files, top to bottom)

Start with [`src/`](src/) to see the complete self-hosted pipeline:

1. [`src/yi.yi`](src/yi.yi) (~144 lines) — CLI driver and multi-file AST merge
2. [`src/lexer.yi`](src/lexer.yi) (~441 lines) — hand-written ASCII lexer
3. [`src/parser.yi`](src/parser.yi) (~809 lines) — recursive-descent parser and AST records
4. [`src/codegen.yi`](src/codegen.yi) (~1,600 lines) — AST to private x64 assembly text + `embed()` runtime
5. [`src/asm.yi`](src/asm.yi) (~1,159 lines) — x86-64 instruction encoder with hash-interned symbols
6. [`src/pe.yi`](src/pe.yi) (~478 lines) — deterministic PE32+ executable & import-table writer

## Intentional scope & non-goals

To keep the full native self-hosting chain easy to read and verify, the language is deliberately minimal:

- **Windows x86-64 only** (direct `kernel32.dll` / arbitrary DLL `extern` imports, PE32+ output).
- **Minimal type system**: `i64`, `u8`, `str`, heap product types (`type Name { ... }`), dynamic arrays (`T[]`), and `void`.
- **Simple calling & memory model**: up to 4 parameters for Yi functions (arbitrary argument count for `extern` Win32 calls), heap allocation reclaimed at process exit (no GC or `free`).
- **Whole-program compilation**: no module/import system, no generics, no error recovery.

## Documentation

- [30-minute compiler tour](docs/tour.md) — trace `00_hello_world.yi` through all 6 self-hosted files, the 1:1 `stage0/` mirror, and the fixed-point proof
- [Language reference](docs/language.md) — syntax, types, builtins, `extern` Win32 FFI, and `embed()`
- [Implementation notes](docs/implementation.md) — pipeline, ABI, memory layout, and bootstrap contract

## License

[MIT](LICENSE)
