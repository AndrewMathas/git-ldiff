#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Entry point for TeX distribution wrappers and direct Python invocation."""

from pathlib import Path
import runpy
import sys


def main():
    runtime = Path(__file__).resolve().with_name("git-ldiff")
    namespace = runpy.run_path(str(runtime), run_name="_git_ldiff_runtime")
    sys.argv.insert(1, "--mode=ldiff")
    return namespace["main"]()


if __name__ == "__main__":
    raise SystemExit(main())
