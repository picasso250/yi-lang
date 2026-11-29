# Yi Language Reference

Yi (易) is a small C-like systems language designed to be just expressive enough to host a complete native Windows x64 compiler (lexer, parser, codegen, assembler, and PE writer) while remaining easy to read and bootstrap.

## Core conventions

- Source files use the `.yi` extension.
- Blocks use `{}` and statements terminate at newlines (no semicolons).
- `if` and `for` conditions do not require parentheses.
- `let` infers its type from its initializer (`let x = expr`) or defaults to `i64` (`let x`).
- All non-parameter local variables are zero-initialized once at function entry (`0` for `i64`/`u8`, null reference for `str`/product/`T[]`). Explicit `let x = expr` initializers run at their source position; loops do not implicitly re-zero locals.
- Function parameters, return types, and product fields use explicit types.
- Yi functions take at most 4 parameters; `extern` Win32 functions support arbitrary argument counts.
- Memory is allocated from the Windows process heap and reclaimed at process exit.

## Program model & multi-file compilation

A program is a flat collection of top-level `extern`, `type`, and `fun` declarations:

```powershell
yi.exe [-o output.exe] [--asm output.asm] main.yi lib.yi ...
```

- All input files are merged into one global namespace (whole-program merge, not a module system).
- Duplicate `type`, `fun`, or `extern` names are rejected.
- The first input file provides the entry `fun main(): void`; `main` in subsequent files is ignored.
- Without `-o`, the executable is written to `a.exe`. Assembly is assembled in memory unless `--asm <path>` is passed.

## Types

| Type | Meaning |
| --- | --- |
| `i64` | Signed 64-bit integer |
| `u8` | Unsigned byte storage; reads zero-extend to `i64` |
| `str` | Immutable heap or static byte string (reference semantics) |
| `Name` | Heap-allocated product reference (`type Name { ... }`) |
| `T[]` | Heap-allocated dynamic array (reference semantics) |
| `void` | Function return type only |

Assignment and parameter passing copy references for `str`, product types, and `T[]`.

### Strings (`str`)

| Expression | Meaning |
| --- | --- |
| `s.data` | Raw address of the first byte (for Win32 interop or byte indexing) |
| `s.data[i]` | Byte (`u8`) at index `i` |
| `s.len` | Byte length, excluding the trailing NUL |

String literals are ASCII-only, pre-allocated statically in the executable (no runtime heap allocation), and include a trailing NUL byte in memory for Win32 API calls. String equality (`==`, `!=`) compares length and exact bytes (independent of locale, preserving embedded NUL bytes). Use `new u8[n]` or `bytes(s)` for mutable byte buffers.

### Dynamic arrays (`T[]`)

| Expression | Meaning |
| --- | --- |
| `new T[]` | Empty dynamic array (`len == 0`) |
| `new T[n]` | Dynamic array with `len == n` zero-initialized elements (negative `n` exits with status `1`) |
| `a.data[i]` | Element at index `i` |
| `a.len` | Current element count |
| `a.cap` | Current capacity |

### Built-in global

- `argv: str[]` — command-line arguments initialized before `main`, with `argv.data[0]` as the executable name.

## Functions & control flow

```yi
fun add(a: i64, b: i64): i64 {
    ret a + b
}

fun main(): void {
    let i = 0
    for i < 10 {
        if i == 3 {
            i = i + 1
            continue
        } else if i == 7 {
            break
        }
        print(itoa(i))
        print("\n")
        i = i + 1
    }
}
```

- `void` functions may `ret` without a value or fall off the end.
- `else if` lowers to a nested `if` in the `else` branch.
- `break` and `continue` target the nearest enclosing `for` loop.

## Product types

```yi
type Token {
    kind: str
    line: i64
}
```

- `new Token` allocates a zero-initialized object on the heap.
- Fields are accessed and mutated via `obj.field` and `obj.field = value`.

## Literals & bit operations

- Escapes in string/char literals: `\n`, `\r`, `\t`, `\\`, `\"`, `\'`, `\0`.
- Integer literals support decimal and hex (`0x` / `0X`) within non-negative `i64`.
- Bitwise operators (`&`, `|`, `<<`, `>>`) operate on `i64`. `>>` is arithmetic; shift counts outside `0..63` terminate the process.

## Windows DLL imports (`extern`)

```yi
extern "kernel32.dll" fun ExitProcess(code: i64): void
extern "kernel32.dll" fun Sleep(ms: i64): void

fun main(): void {
    Sleep(1)
    ExitProcess(0)
}
```

- `extern "library.dll" fun name(...): i64 | void` imports any Windows DLL symbol directly into the PE import table.
- Parameters are `i64`; pass raw pointers explicitly via `s.data` / `buf.data`.
- Falling off the end of `main` exits with status `0`.

## Built-in functions

| Builtin | Meaning |
| --- | --- |
| `print(s: str): void` | Writes string bytes to stdout without adding a newline |
| `exit(code: i64): void` | Terminates the process with exit code `code` (portable across Windows & Linux) |
| `host_os(): str` | Returns `"windows"` or `"linux"` for the target OS the binary was built for |
| `itoa(n: i64): str` | Formats a signed 64-bit integer as a string |
| `str_new(data, len: i64): str` | Copies `len` bytes from a raw address into a new `str` |
| `bytes(s: str): u8[]` | Copies a `str` into a new mutable `u8[]` |
| `str_slice(s: str, start: i64, end: i64): str` | Copies half-open byte slice `[start, end)` |
| `file_exists(path: str): i64` | Returns `1` if `path` can be opened for reading, `0` otherwise |
| `read_file(path: str): u8[]` | Reads a whole file into `u8[]`, or returns an empty array on failure |
| `write_file(path: str, data: u8[]): i64` | Writes all bytes and returns `data.len`, or `-1` on failure |
| `push(a: T[], x: T): void` | Appends an element to a dynamic array |
| `extend(dst: u8[], src: u8[] \| str): void` | Appends all bytes from `src` (`u8[]` or `str`, excluding a string's trailing NUL) to `dst`; supports self-extension |
| `embed("path"): u8[]` | Embeds raw file bytes at compile time; returns a fresh mutable `u8[]` at runtime |

Relative paths in `embed("...")` resolve relative to the `.yi` file containing the call. Missing files are compile errors.
