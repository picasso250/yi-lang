"""
Yi stage-0 compiler CLI (pure-Python bootstrap compiler, zero external tools).

Usage:
    python stage0/yi.py <file.yi>
    python stage0/yi.py --main main.yi -o out.exe main.yi lib.yi
"""

import argparse
import os
import sys
import time

from asm import assemble_text
from ast_nodes import ProgramNode
from codegen import Emitter
from elf import elf_write_exe
from lexer import LexError, lex
from parser import ParseError, Parser
from pe import pe_write_exe

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(SCRIPT_DIR)
BUILD_DIR = os.path.join(REPO_ROOT, "build", "stage0")
RUNTIME_DIR = os.path.join(REPO_ROOT, "runtime")
PORTABLE_RUNTIME_ASM_FILES = [
    "str_alloc.asm",
    "bytes.asm",
    "str_cat.asm",
    "str_equal.asm",
    "str_slice.asm",
    "embed.asm",
    "arr_push.asm",
    "extend_u8.asm",
    "itoa.asm",
]


def default_target():
    return "linux" if sys.platform.startswith("linux") else "windows"


def _output_paths(input_path, out_dir, target):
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
    suffix = ".exe" if target == "windows" else ""
    return out_base + ".asm", out_base + suffix


def _parse_file(input_path):
    with open(input_path, "r", encoding="utf-8") as f:
        source = f.read()
    tokens = lex(source)
    parser = Parser(tokens, os.path.abspath(input_path))
    return parser.parse_program()


def _emit_runtime_helpers(emitter, target):
    os_file = "linux_os.asm" if target == "linux" else "windows_os.asm"
    for name in [*PORTABLE_RUNTIME_ASM_FILES, os_file]:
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


def compile_files(input_paths, main_path=None, out_dir=BUILD_DIR, out_exe=None, asm_out=None, target=None):
    target = target or default_target()
    if target not in ("windows", "linux"):
        raise RuntimeError(f"unsupported target: {target}")
    main_path = main_path or input_paths[0]
    _, default_exe = _output_paths(main_path, out_dir, target)
    exe_path = os.path.abspath(out_exe) if out_exe else default_exe
    os.makedirs(os.path.dirname(exe_path), exist_ok=True)

    total_start = time.perf_counter()
    stage_start = total_start
    ast = _merge_programs(input_paths, main_path)
    print(f"[1/4] Parsing {len(input_paths)} file(s) ({time.perf_counter() - stage_start:.3f} s)")

    stage_start = time.perf_counter()
    emitter = Emitter(asm_out)
    emitter.emit_program(ast)
    _emit_runtime_helpers(emitter, target)
    asm_text = emitter.get_text()
    emitter.close()
    print(f"[2/4] Compiling ({len(asm_text)} B asm, {time.perf_counter() - stage_start:.3f} s)")

    stage_start = time.perf_counter()
    image = assemble_text(asm_text)
    print(f"[3/4] Assembling ({len(image.text)} B .text, {len(image.data)} B .data, {time.perf_counter() - stage_start:.3f} s)")

    stage_start = time.perf_counter()
    if target == "linux":
        size = elf_write_exe(exe_path, image)
        fmt = "ELF"
    else:
        size = pe_write_exe(exe_path, image, ast.externs)
        fmt = "PE"
    print(f"[4/4] Writing {fmt} -> {exe_path} ({time.perf_counter() - stage_start:.3f} s)")

    print(f"  OK: {exe_path} ({size} bytes, total {time.perf_counter() - total_start:.3f} s)")
    return exe_path


def parse_args(argv):
    parser = argparse.ArgumentParser(
        prog="stage0/yi.py",
        description="Yi stage-0 pure-Python bootstrap compiler",
    )
    parser.add_argument("inputs", nargs="+", help="input .yi source files")
    parser.add_argument("--main", help="file whose main function is the program entry")
    parser.add_argument("-o", "--output", help="output executable path")
    parser.add_argument("--asm", help="optional path to write generated assembly")
    parser.add_argument("--target", choices=("windows", "linux"), default=default_target(),
                        help="target OS binary format (default: host OS)")
    parser.add_argument("--out-dir", default=BUILD_DIR,
                        help="directory for default output (default: build/stage0)")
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
            asm_out=args.asm,
            target=args.target,
        )
    except (LexError, ParseError, RuntimeError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
