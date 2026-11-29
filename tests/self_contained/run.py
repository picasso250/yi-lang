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
import ep_runner


PROGRAM = """extern "kernel32.dll" fun ExitProcess(code: i64): void
fun main(): void {
    let first = embed("asset.bin")
    let second = embed("asset.bin")
    first.data[0] = 42
    if second.data[0] == 42 {
        ExitProcess(1)
    }
    ExitProcess(first.data[0])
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
    with tempfile.TemporaryDirectory() as temp:
        isolated = Path(temp)
        compiler = isolated / "epic.exe"
        shutil.copy2(ep_runner.compiler_path(), compiler)

        source_dir = isolated / "src"
        source_dir.mkdir()
        (source_dir / "main.ep").write_text(PROGRAM, encoding="utf-8")
        shutil.copy2(ROOT / "src" / "codegen.ep", source_dir / "asset.bin")

        # Default compile produces a.exe in memory without leaving a.asm behind.
        result = compile_program(compiler, isolated, "src/main.ep")
        if result.returncode != 0:
            print(f"  FAIL  isolated compiler failed:\n{result.stdout}\n{result.stderr[-1000:]}")
            return 1

        executable = isolated / "a.exe"
        leftover_asm = isolated / "a.asm"
        if not executable.is_file():
            print("  FAIL  default compilation did not produce a.exe")
            return 1
        if leftover_asm.exists():
            print("  FAIL  default compilation unexpectedly created a.asm")
            return 1

        process = subprocess.run([str(executable)], cwd=isolated, timeout=5)
        if process.returncode != 42:
            print(f"  FAIL  embedded byte program returned {process.returncode}, expected 42")
            return 1

        # Optional --asm dumps the generated assembly text.
        custom = isolated / "custom.exe"
        asm_out = isolated / "custom.asm"
        result = compile_program(compiler, isolated, "-o", str(custom), "--asm", str(asm_out), "src/main.ep")
        if result.returncode != 0 or not custom.is_file() or not asm_out.is_file():
            print("  FAIL  -o / --asm did not produce the requested outputs")
            return 1
        if "global _start" not in asm_out.read_text(encoding="ascii", errors="replace"):
            print("  FAIL  --asm output does not look like emitted x64 assembly")
            return 1

        # Missing flag arguments must fail cleanly.
        for bad_flag in ("-o", "--asm"):
            result = compile_program(compiler, isolated, bad_flag)
            if result.returncode == 0:
                print(f"  FAIL  missing {bad_flag} path was accepted")
                return 1

        # Legacy os.* method calls must be rejected.
        (source_dir / "deprecated_os.ep").write_text(
            "fun main(): void {\n    os.Sleep(1)\n}\n", encoding="utf-8"
        )
        result = compile_program(compiler, isolated, "src/deprecated_os.ep")
        if result.returncode == 0 or "method calls are not supported" not in result.stdout:
            print(f"  FAIL  legacy os.* call was accepted or rejected incorrectly: {result.stdout}")
            return 1

        # A missing embed must be an error, not silently become an empty byte array.
        (source_dir / "missing_embed.ep").write_text(
            """fun main(): void {
    let content = embed("epic-missing-embed-never-create.bin")
}
""",
            encoding="utf-8",
        )
        result = compile_program(compiler, isolated, "src/missing_embed.ep")
        if result.returncode == 0 or "embed file not found: epic-missing-embed-never-create.bin" not in result.stdout:
            print(f"  FAIL  missing embed was not rejected: {result.stdout} {result.stderr}")
            return 1

    print("  PASS  isolated compiler, in-memory asm, -o, --asm, and mutable embed()")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
