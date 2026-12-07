#!/usr/bin/env python3
"""Compile and run native C unit tests for AorusSecCore (Linux and macOS)."""
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    compiler = shutil.which("clang") or shutil.which("cc") or shutil.which("gcc")
    if not compiler:
        raise RuntimeError("No C compiler found")
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "aorus_sec_core_tests"
        cmd = [
            compiler,
            "-std=c11",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-O2",
            f"-I{ROOT / 'patches/submodules/AorusSecCore/PublicHeaders'}",
            str(ROOT / "patches/submodules/AorusSecCore/Sources/AorusSecCore.c"),
            str(ROOT / "scripts/tests/AorusSecCoreTests.c"),
            "-o",
            str(out),
        ]
        if sys.platform == "darwin":
            cmd.extend(["-framework", "Foundation", "-framework", "Security", "-lobjc"])
        subprocess.run(cmd, check=True)
        subprocess.run([str(out)], check=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
