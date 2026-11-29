#!/usr/bin/env python3
"""Verify the isolated self-hosted compiler: default output, -o, --asm, and embed()."""

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


TESTS = Path(__file__).resolve().parents[1]
ROOT = TESTS.parent
sys.path.insert(0, str(TESTS))
import yi_runner


PROGRAM = """fun main(): void {
    let first = embed("asset.bin")
    let second = embed("asset.bin")
    first.data[0] = 42
    if second.data[0] == 42 {
        exit(1)
    }
    exit(first.data[0])
}
"""


def compile_program(compiler: Path, isolated: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(compiler), *args],
        cwd=isolated,
        capture_output=True,
        text=True,
        timeout=30,
    )


def main() -> int:
    is_linux = sys.platform.startswith("linux")
    default_out = "a.out" if is_linux else "a.exe"
    cross_target = "windows" if is_linux else "linux"
    cross_magic = b"MZ" if is_linux else b"\x7fELF"
    with tempfile.TemporaryDirectory() as temp:
        isolated = Path(temp)
        compiler = isolated / ("yi" if is_linux else "yi.exe")
        shutil.copy2(yi_runner.compiler_path(), compiler)

        source_dir = isolated / "src"
        source_dir.mkdir()
        (source_dir / "main.yi").write_text(PROGRAM, encoding="utf-8")
        shutil.copy2(ROOT / "src" / "codegen.yi", source_dir / "asset.bin")

        # Default compile produces a.exe (Windows) / a.out (Linux) without leaving a.asm behind.
        result = compile_program(compiler, isolated, "src/main.yi")
        if result.returncode != 0:
            print(f"  FAIL  isolated compiler failed:\n{result.stdout}\n{result.stderr[-1000:]}")
            return 1

        executable = isolated / default_out
        leftover_asm = isolated / "a.asm"
        if not executable.is_file():
            print(f"  FAIL  default compilation did not produce {default_out}")
            return 1
        if leftover_asm.exists():
            print("  FAIL  default compilation unexpectedly created a.asm")
            return 1

        process = subprocess.run([str(executable)], cwd=isolated, timeout=5)
        if process.returncode != 42:
            print(f"  FAIL  embedded byte program returned {process.returncode}, expected 42")
            return 1

        # Cross-target compilation produces valid binary header for the other OS.
        cross_out = isolated / "cross_bin"
        result = compile_program(compiler, isolated, "--target", cross_target, "-o", str(cross_out), "src/main.yi")
        if result.returncode != 0 or not cross_out.is_file():
            print(f"  FAIL  --target {cross_target} failed:\n{result.stdout}\n{result.stderr[-1000:]}")
            return 1
        if not cross_out.read_bytes().startswith(cross_magic):
            print(f"  FAIL  --target {cross_target} did not start with expected magic {cross_magic!r}")
            return 1

        # Optional --asm dumps the generated assembly text.
        custom = isolated / ("custom" if is_linux else "custom.exe")
        asm_out = isolated / "custom.asm"
        result = compile_program(compiler, isolated, "-o", str(custom), "--asm", str(asm_out), "src/main.yi")
        if result.returncode != 0 or not custom.is_file() or not asm_out.is_file():
            print("  FAIL  -o / --asm did not produce the requested outputs")
            return 1
        if "global _start" not in asm_out.read_text(encoding="ascii", errors="replace"):
            print("  FAIL  --asm output does not look like emitted x64 assembly")
            return 1

        # Missing flag arguments must fail cleanly.
        for bad_flag in ("-o", "--asm", "--target"):
            result = compile_program(compiler, isolated, bad_flag)
            if result.returncode == 0:
                print(f"  FAIL  missing {bad_flag} path was accepted")
                return 1

        # Legacy os.* method calls must be rejected.
        (source_dir / "deprecated_os.yi").write_text(
            "fun main(): void {\n    os.Sleep(1)\n}\n", encoding="utf-8"
        )
        result = compile_program(compiler, isolated, "src/deprecated_os.yi")
        if result.returncode == 0 or "method calls are not supported" not in result.stdout:
            print(f"  FAIL  legacy os.* call was accepted or rejected incorrectly: {result.stdout}")
            return 1

        # A missing embed must be an error, not silently become an empty byte array.
        (source_dir / "missing_embed.yi").write_text(
            """fun main(): void {
    let content = embed("yi-missing-embed-never-create.bin")
}
""",
            encoding="utf-8",
        )
        result = compile_program(compiler, isolated, "src/missing_embed.yi")
        if result.returncode == 0 or "embed file not found: yi-missing-embed-never-create.bin" not in result.stdout:
            print(f"  FAIL  missing embed was not rejected: {result.stdout} {result.stderr}")
            return 1

        # Invalid extend() argument types and arity must be rejected.
        bad_extends = (
            ("bad_extend_dst_str.yi", 'fun main(): void {\n    extend("dst", "src")\n}\n'),
            ("bad_extend_dst_i64.yi", 'fun main(): void {\n    let a = new i64[]\n    extend(a, "src")\n}\n'),
            ("bad_extend_src_i64.yi", 'fun main(): void {\n    let a = new u8[]\n    let b = new i64[]\n    extend(a, b)\n}\n'),
            ("bad_extend_arity.yi", 'fun main(): void {\n    let a = new u8[]\n    extend(a)\n}\n'),
        )
        for fname, src_text in bad_extends:
            (source_dir / fname).write_text(src_text, encoding="utf-8")
            result = compile_program(compiler, isolated, f"src/{fname}")
            if result.returncode == 0 or "extend expects (u8[], u8[] | str)" not in result.stdout:
                print(f"  FAIL  {fname} was not rejected: {result.stdout} {result.stderr}")
                return 1

    print("  PASS  isolated compiler, in-memory asm, -o, --asm, and mutable embed()")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
