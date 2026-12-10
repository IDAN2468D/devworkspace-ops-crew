#!/usr/bin/env python3
"""Enforce the 200-line ceiling on Python modules under services/, shared/, and evals/."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

DEFAULT_ROOTS = ("services", "shared", "evals")
EXCLUDED_PARTS = {"__pycache__", ".venv", "venv", ".pytest_cache", ".ruff_cache"}


def count_lines(path: Path) -> int:
    with path.open("r", encoding="utf-8", errors="replace") as fh:
        return sum(1 for _ in fh)


def scan_directories(
    repo_root: Path,
    roots: tuple[str, ...] = DEFAULT_ROOTS,
    max_lines: int = 200,
) -> list[tuple[Path, int]]:
    violations: list[tuple[Path, int]] = []
    for root_name in roots:
        root_path = repo_root / root_name
        if not root_path.exists():
            continue
        for py_file in sorted(root_path.rglob("*.py")):
            if any(part in EXCLUDED_PARTS for part in py_file.parts):
                continue
            lines = count_lines(py_file)
            if lines > max_lines:
                violations.append((py_file.relative_to(repo_root), lines))
    violations.sort(key=lambda item: (-item[1], str(item[0])))
    return violations


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check Python module line limits.")
    parser.add_argument("--max-lines", type=int, default=200, help="Maximum allowed lines per file.")
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(__file__).resolve().parent.parent,
        help="Repository root directory.",
    )
    args = parser.parse_args(argv)

    violations = scan_directories(args.root, DEFAULT_ROOTS, args.max_lines)
    if violations:
        print(f"FAIL: {len(violations)} file(s) exceed {args.max_lines} lines:")
        for rel_path, count in violations:
            print(f"  {count:4d}  {rel_path.as_posix()}")
        return 1

    print(f"OK: All Python files under {', '.join(DEFAULT_ROOTS)} are <= {args.max_lines} lines.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
