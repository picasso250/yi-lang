"""
Epic stage-0 compiler CLI (Python bootstrap compiler).

Usage:
    python stage0/epic.py <file.ep>
    python stage0/epic.py --main main.ep main.ep lib.ep
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import time

from ast_nodes import ProgramNode
from codegen import Emitter
from lexer import LexError, lex
from parser import ParseError, Parser

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(SCRIPT_DIR)
LINK_PY = os.path.join(SCRIPT_DIR, "link.py")
BUILD_DIR = os.path.join(REPO_ROOT, "build", "stage0")
RUNTIME_DIR = os.path.join(REPO_ROOT, "runtime")
RUNTIME_ASM_FILES = [
    "str_alloc.asm",
    "bytes.asm",
    "str_cat.asm",
    "str_equal.asm",
    "str_slice.asm",
    "embed.asm",
    "arr_push.asm",
    "extend_u8.asm",
    "itoa.asm",
    "argv.asm",
    "read_file.asm",
    "write_file.asm",
]


def find_nasm():
    """Locate NASM via EPIC_NASM, tools/nasm.exe, or PATH."""
    env_nasm = os.environ.get("EPIC_NASM")
    if env_nasm:
        candidate = os.path.abspath(os.path.expanduser(env_nasm))
        if os.path.isfile(candidate):
            return candidate
        raise RuntimeError(f"EPIC_NASM points to a missing executable: {candidate}")

    local_nasm = os.path.join(REPO_ROOT, "tools", "nasm.exe")
    if os.path.isfile(local_nasm):
        return local_nasm

    from_path = shutil.which("nasm")
    if from_path:
        return from_path

    raise RuntimeError(
        "Missing NASM: place nasm.exe in tools/nasm.exe, install NASM on PATH, "
        "or set EPIC_NASM to its executable path."
    )


def _output_paths(input_path, out_dir):
    abs_input = os.path.abspath(input_path)
    try:
        rel = os.path.relpath(abs_input, REPO_ROOT)
        if rel.startswith(".."):
            rel = os.path.basename(abs_input)
    except ValueError:
        rel = os.path.basename(abs_input)
    rel_base = os.path.splitext(rel)[0]
    out_base = os.path.join(out_dir, rel_base)
    os.makedirs(os.path.dirname(out_base), exist_ok=True)
    return out_base + ".asm", out_base + ".obj", out_base + ".exe"


def _parse_file(input_path):
    with open(input_path, "r", encoding="utf-8") as f:
        source = f.read()
    tokens = lex(source)
    parser = Parser(tokens, os.path.abspath(input_path))
    return parser.parse_program()


def _emit_runtime_helpers(emitter):
    for name in RUNTIME_ASM_FILES:
        path = os.path.join(RUNTIME_DIR, name)
        with open(path, "r", encoding="utf-8") as f:
            emitter.emit(f.read().rstrip())


def _merge_programs(input_paths, main_path):
    funcs = []
    structs = []
    externs = []
    seen_funcs = {}
    seen_structs = {}
    found_main = False
    main_abs = os.path.abspath(main_path)

    for input_path in input_paths:
        ast = _parse_file(input_path)
        is_main_file = os.path.abspath(input_path) == main_abs

        externs.extend(ast.externs)
        for struct in ast.structs:
            if struct.name in seen_structs:
                raise RuntimeError(
                    f"Duplicate type {struct.name}: {input_path} and {seen_structs[struct.name]}"
                )
            seen_structs[struct.name] = input_path
            structs.append(struct)

        for func in ast.funcs:
            if func.name == "main" and not is_main_file:
                continue
            if func.name == "main":
                found_main = True
            if func.name in seen_funcs:
                raise RuntimeError(
                    f"Duplicate function {func.name}: {input_path} and {seen_funcs[func.name]}"
                )
            seen_funcs[func.name] = input_path
            funcs.append(func)

    if not found_main:
        raise RuntimeError(f"Main file has no main function: {main_path}")

    return ProgramNode(funcs=funcs, structs=structs, externs=externs)


def compile_files(input_paths, main_path=None, out_dir=BUILD_DIR, out_exe=None):
    main_path = main_path or input_paths[0]
    nasm = find_nasm()
    asm_path, obj_path, exe_path = _output_paths(main_path, out_dir)
    if out_exe:
        exe_path = os.path.abspath(out_exe)
        os.makedirs(os.path.dirname(exe_path), exist_ok=True)

    total_start = time.perf_counter()
    stage_start = total_start
    ast = _merge_programs(input_paths, main_path)
    print(f"[1/4] Parsing {len(input_paths)} file(s) ({time.perf_counter() - stage_start:.3f} s)")

    stage_start = time.perf_counter()
    emitter = Emitter(asm_path)
    emitter.emit_program(ast)
    _emit_runtime_helpers(emitter)
    emitter.close()
    print(f"[2/4] Compiling -> {asm_path} ({time.perf_counter() - stage_start:.3f} s)")

    stage_start = time.perf_counter()
    result = subprocess.run(
        [nasm, "-f", "win64", asm_path, "-o", obj_path],
        capture_output=True, text=True,
    )
    if result.returncode != 0:
        raise RuntimeError("NASM error:\n" + result.stderr[:500])
    print(f"[3/4] Assembling -> {obj_path} ({time.perf_counter() - stage_start:.3f} s)")

    stage_start = time.perf_counter()
    manifest_path = os.path.splitext(obj_path)[0] + ".imports.json"
    with open(manifest_path, "w", encoding="utf-8") as manifest:
        json.dump({decl.name: decl.library for decl in ast.externs}, manifest)
    result = subprocess.run(
        [sys.executable, LINK_PY, obj_path, "-o", exe_path, "--import-map", manifest_path],
        capture_output=True, text=True,
    )
    if result.returncode != 0:
        raise RuntimeError("Link error:\n" + result.stderr[:500])
    print(f"[4/4] Linking -> {exe_path} ({time.perf_counter() - stage_start:.3f} s)")

    size = os.path.getsize(exe_path)
    print(f"  OK: {exe_path} ({size} bytes, total {time.perf_counter() - total_start:.3f} s)")
    return exe_path


def parse_args(argv):
    parser = argparse.ArgumentParser(
        prog="stage0/epic.py",
        description="Epic stage-0 Python bootstrap compiler",
    )
    parser.add_argument("inputs", nargs="+", help="input .ep source files")
    parser.add_argument("--main", help="file whose main function is the program entry")
    parser.add_argument("-o", "--output", help="output executable path")
    parser.add_argument("--out-dir", default=BUILD_DIR,
                        help="directory for intermediate files (default: build/stage0)")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(sys.argv[1:] if argv is None else argv)

    for input_path in args.inputs:
        if not os.path.exists(input_path):
            print(f"Error: file not found: {input_path}", file=sys.stderr)
            return 1
    if args.main:
        if not os.path.exists(args.main):
            print(f"Error: file not found: {args.main}", file=sys.stderr)
            return 1
    elif len(args.inputs) > 1:
        print("Error: --main is required when compiling multiple files", file=sys.stderr)
        return 1

    try:
        compile_files(
            args.inputs,
            main_path=args.main or args.inputs[0],
            out_dir=args.out_dir,
            out_exe=args.output,
        )
    except (LexError, ParseError, RuntimeError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
