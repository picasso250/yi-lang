#!/usr/bin/env python3
"""Run all stage-0 tests, bootstrap fixed-point verification, and self-hosted suites."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parent
COMPILER = ROOT / "build" / ("yi" if sys.platform.startswith("linux") else "yi.exe")
SELF_HOSTED_SUITES = ("self_contained", "examples", "e2e", "assembler")


def run_step(title: str, command: list[str], env: dict[str, str] | None = None) -> bool:
    print(f"\n=== {title} ===", flush=True)
    result = subprocess.run(command, cwd=ROOT, env=env)
    return result.returncode == 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skip-build", action="store_true",
                        help="Skip bootstrap build and reuse existing build/yi.exe")
    parser.add_argument("--skip-stage0", action="store_true",
                        help="Skip Python stage-0 unit/e2e tests")
    args = parser.parse_args()

    failed: list[str] = []

    if not args.skip_stage0:
        if not run_step("stage0 surface tests", [sys.executable, str(ROOT / "stage0" / "test_surface.py")]):
            failed.append("stage0/test_surface")
        if not run_step("stage0 bundled e2e", [sys.executable, str(ROOT / "tests" / "stage0_run.py")]):
            failed.append("tests/stage0_run")

    if not args.skip_build:
        if not run_step("bootstrap + fixed point", [sys.executable, str(ROOT / "build.py")]):
            print("\nBootstrap failed; aborting self-hosted test suites.")
            return 1

    if not COMPILER.is_file():
        print(f"\nMissing compiler: {COMPILER}. Run `python build.py` first.")
        return 1

    env = os.environ.copy()
    env["YI_TEST_COMPILER"] = str(COMPILER)

    for suite in SELF_HOSTED_SUITES:
        if not run_step(f"self-hosted: {suite}", [sys.executable, str(ROOT / "tests" / suite / "run.py")], env=env):
            failed.append(suite)

    if failed:
        print(f"\nFAILED: {', '.join(failed)}")
        return 1

    print("\nALL TESTS PASSED (stage0 + byte-identical fixed point + self-hosted suites)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
