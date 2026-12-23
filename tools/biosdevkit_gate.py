#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Run the BiosDevKit 3DO profile validator as a project quality gate.

The 3DO-capable BiosDevKit lives on the ``mao2009/3do-platform`` branch.  The
gate is pinned to one commit so a passing report is attributable to a known
validator:

    9aaa99dd771f9aeeb5ad2fed6a2bc958cfbd7885

The tool is optional on a developer machine.  When it is absent the gate
prints ``SKIP`` and succeeds, so ``make test`` stays green; when it is present
a non-zero validator exit fails the gate.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

PINNED_COMMIT = "9aaa99dd771f9aeeb5ad2fed6a2bc958cfbd7885"
DEFAULT_REPO = Path.home() / "src" / "BiosDevKit"


def find_tool(explicit):
    """Return the validator path, or None when it is not installed."""
    candidates = []
    if explicit:
        candidates.append(explicit)
    env = os.environ.get("BIOSDEVKIT")
    if env:
        candidates.append(env)
    candidates.append(DEFAULT_REPO / "target" / "release" / "biosdevkit")
    for candidate in candidates:
        path = Path(candidate).expanduser()
        if path.is_file() and os.access(path, os.X_OK):
            return path
    return None


def main():
    import argparse

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--rom", required=True, help="1 MiB 3DO boot ROM")
    parser.add_argument("--elf", help="ARM ELF the ROM was linked from")
    parser.add_argument("--biosdevkit", help="validator binary (default: $BIOSDEVKIT "
                        "or ~/src/BiosDevKit/target/release/biosdevkit)")
    args = parser.parse_args()

    tool = find_tool(args.biosdevkit)
    if tool is None:
        print(f"SKIP: biosdevkit not found (pinned commit {PINNED_COMMIT})")
        print("      build it with: cargo build --release "
              "(branch mao2009/3do-platform)")
        return 0

    command = [str(tool), "validate-3do", "--rom", args.rom]
    if args.elf:
        command += ["--elf", args.elf]
    command.append("--json")
    result = subprocess.run(command, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True)

    if result.stdout:
        print(result.stdout, end="" if result.stdout.endswith("\n") else "\n")
    if result.stderr:
        print(result.stderr, end="", file=sys.stderr)

    try:
        report = json.loads(result.stdout)
    except json.JSONDecodeError:
        report = None
    if report is not None:
        summary = report.get("summary", {})
        print("biosdevkit: {} ({} pass, {} fail, {} warn, {} skip)".format(
            str(report.get("status", "unknown")).upper(),
            summary.get("pass", 0), summary.get("fail", 0),
            summary.get("warn", 0), summary.get("skip", 0)))
    elif result.returncode == 0:
        print("biosdevkit: no JSON report", file=sys.stderr)
        return 1

    if result.returncode != 0:
        print(f"biosdevkit: FAIL (exit {result.returncode})", file=sys.stderr)
        return result.returncode
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
