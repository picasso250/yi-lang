#!/usr/bin/env python3
"""Compile the Yi end-to-end tests once, then run each case in isolation."""

import re
import subprocess
import sys
from pathlib import Path


TESTS = Path(__file__).resolve().parents[1]
ROOT = TESTS.parent
sys.path.insert(0, str(TESTS))
import yi_runner

IS_LINUX = sys.platform.startswith("linux")
BUNDLE_SOURCE = ROOT / "build" / "tests" / "e2e_bundle.yi"
MAIN_PATTERN = re.compile(r"^fun main(?=\s*\()", re.MULTILINE)
DECL_PATTERN = re.compile(r"^(?:fun|type)\s+([A-Za-z_][A-Za-z0-9_]*)", re.MULTILINE)
EXTERN_PATTERN = re.compile(r'^extern "[^"\n]+" fun [A-Za-z_][A-Za-z0-9_]*\([^\n]*\): [A-Za-z_][A-Za-z0-9_]*(?:\[\])?$', re.MULTILINE)


def case_symbol(source: Path) -> str:
    return f"__e2e_case_{source.stem}"


def has_windows_only_externs(source: Path) -> bool:
    text = source.read_text(encoding="utf-8")
    for match in EXTERN_PATTERN.finditer(text):
        name = match.group(0).split(" fun ", 1)[1].split("(", 1)[0]
        if name != "ExitProcess":
            return True
    return False


def write_bundle(cases: list[Path]) -> None:
    declarations = {}
    imports = {}
    parts = []
    if IS_LINUX:
        parts.append("fun ExitProcess(code: i64): void {\n    exit(code)\n}\n")
    for source in cases:
        text = source.read_text(encoding="utf-8")
        def take_extern(match):
            declaration = match.group(0)
            name = declaration.split(" fun ", 1)[1].split("(", 1)[0]
            if IS_LINUX and name == "ExitProcess":
                return ""
            prior = imports.get(name)
            if prior is not None and prior != declaration:
                raise RuntimeError(f"conflicting extern declarations of {name}")
            imports[name] = declaration
            return ""
        text = EXTERN_PATTERN.sub(take_extern, text)
        for name in DECL_PATTERN.findall(text):
            if name == "main":
                continue
            previous = declarations.get(name)
            if previous is not None:
                raise RuntimeError(
                    f"duplicate top-level name {name}: {previous.name} and {source.name}"
                )
            declarations[name] = source
        rewritten, count = MAIN_PATTERN.subn(f"fun {case_symbol(source)}", text)
        if count != 1:
            raise RuntimeError(f"expected exactly one main function in {source.name}, found {count}")
        parts.append(f"# source: {source.as_posix()}\n{rewritten.rstrip()}\n")

    dispatcher = [
        "fun main(): void {",
        "    if argv.len < 2 {",
        "        exit(126)",
        "    }",
        "    let case_name = argv.data[argv.len - 1]",
        "    argv.len = argv.len - 1",
    ]
    for source in cases:
        dispatcher.extend(
            (
                f'    if case_name == "{source.stem}" {{',
                f"        {case_symbol(source)}()",
                "        exit(0)",
                "    }",
            )
        )
    dispatcher.extend(("    exit(127)", "}"))
    parts.append("\n".join(dispatcher) + "\n")

    BUNDLE_SOURCE.parent.mkdir(parents=True, exist_ok=True)
    header = ("\n".join(imports.values()) + "\n") if imports else ""
    BUNDLE_SOURCE.write_text(header + "\n".join(parts), encoding="utf-8")


def compile_bundle(cases: list[Path]) -> Path:
    write_bundle(cases)
    relative = BUNDLE_SOURCE.relative_to(ROOT)
    executable = yi_runner.output_path(BUNDLE_SOURCE)
    executable.parent.mkdir(parents=True, exist_ok=True)
    result = subprocess.run(
        [str(yi_runner.compiler_path()), "-o", str(executable), str(relative)],
        capture_output=True,
        text=True,
        cwd=ROOT,
        timeout=60,
    )
    if result.returncode != 0:
        raise RuntimeError(f"bundle compile failed:\n{(result.stdout + result.stderr)[:1000]}")
    if not executable.is_file():
        raise RuntimeError(f"bundle compiler produced no executable: {executable}")
    return executable


def main() -> int:
    all_cases = sorted((Path(__file__).parent / "pass").glob("*.yi"))
    cases = [c for c in all_cases if not (IS_LINUX and has_windows_only_externs(c))]
    skipped = len(all_cases) - len(cases)
    try:
        executable = compile_bundle(cases)
    except Exception as error:
        print(f"E2E bundle failed: {error}")
        return 1

    failed = 0
    print(f"Running {len(cases)} end-to-end tests via {executable.name} ({executable.stat().st_size} bytes)...\n")
    for source in cases:
        try:
            ok, detail = yi_runner.run_compiled_case(
                source,
                executable,
                (source.stem,),
            )
        except subprocess.TimeoutExpired:
            ok, detail = False, "TIMEOUT"
        except Exception as error:
            ok, detail = False, f"exception: {error}"
        print(f"  {'PASS' if ok else 'FAIL':5}  {source.name:32}  {detail}")
        failed += not ok
    extra = f", {skipped} skipped (Windows-only DLL)" if skipped else ""
    print(f"\n{len(cases) - failed} passed, {failed} failed{extra}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
