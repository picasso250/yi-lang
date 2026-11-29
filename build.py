#!/usr/bin/env python3
"""Bootstrap Epic from Python stage-0 and verify a byte-identical fixed point.

Pipeline:
    stage0 (Python + NASM)  ->  build/seed/epic-seed.exe
    epic-seed.exe           ->  build/gen1/epic.exe
    gen1/epic.exe           ->  build/gen2/epic.exe
    assert sha256(gen1) == sha256(gen2)
    copy gen2 -> build/epic.exe
"""

from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
import shutil
import subprocess
import sys
import time


ROOT = Path(__file__).resolve().parent
BUILD = ROOT / "build"
SOURCES = (
    "src/epic.ep",
    "src/lexer.ep",
    "src/parser.ep",
    "src/codegen.ep",
    "src/asm.ep",
    "src/pe.ep",
)


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(command: list[str]) -> None:
    subprocess.run(command, cwd=ROOT, check=True)


def build_seed(seed_exe: Path) -> float:
    seed_dir = seed_exe.parent
    seed_dir.mkdir(parents=True, exist_ok=True)
    if seed_exe.exists():
        seed_exe.unlink()
    start = time.perf_counter()
    run([
        sys.executable,
        str(ROOT / "stage0" / "epic.py"),
        "--main", SOURCES[0],
        "--out-dir", str(seed_dir),
        "-o", str(seed_exe),
        *SOURCES,
    ])
    elapsed = time.perf_counter() - start
    if not seed_exe.is_file():
        raise RuntimeError(f"stage0 did not produce {seed_exe}")
    return elapsed


def compile_self(compiler: Path, output: Path) -> float:
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists():
        output.unlink()
    start = time.perf_counter()
    run([str(compiler), "-o", str(output), *SOURCES])
    elapsed = time.perf_counter() - start
    if not output.is_file():
        raise RuntimeError(f"compiler did not produce {output}")
    return elapsed


def bootstrap(clean: bool = False) -> Path:
    if clean and BUILD.exists():
        shutil.rmtree(BUILD)

    seed = BUILD / "seed" / "epic-seed.exe"
    gen1 = BUILD / "gen1" / "epic.exe"
    gen2 = BUILD / "gen2" / "epic.exe"
    final = BUILD / "epic.exe"

    print("=== [1/3] Stage-0 (Python + NASM) -> seed ===", flush=True)
    t_seed = build_seed(seed)
    print(f"seed: {seed.stat().st_size} bytes  sha256={sha256_file(seed)}  ({t_seed:.3f} s)\n", flush=True)

    print("=== [2/3] Seed -> Generation 1 (self-hosted, zero external tools) ===", flush=True)
    t_gen1 = compile_self(seed, gen1)
    h1 = sha256_file(gen1)
    print(f"gen1: {gen1.stat().st_size} bytes  sha256={h1}  ({t_gen1:.3f} s)\n", flush=True)

    print("=== [3/3] Generation 1 -> Generation 2 (fixed-point check) ===", flush=True)
    t_gen2 = compile_self(gen1, gen2)
    h2 = sha256_file(gen2)
    print(f"gen2: {gen2.stat().st_size} bytes  sha256={h2}  ({t_gen2:.3f} s)\n", flush=True)

    if gen1.read_bytes() != gen2.read_bytes():
        raise RuntimeError(f"Fixed-point mismatch: gen1={h1} != gen2={h2}")

    shutil.copy2(gen2, final)
    print(f"OK: byte-identical fixed point reached -> {final.relative_to(ROOT)}", flush=True)
    return final


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--clean", action="store_true", help="Remove build/ before bootstrapping")
    args = parser.parse_args()
    bootstrap(clean=args.clean)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
