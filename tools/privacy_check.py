# SPDX-License-Identifier: MIT
#!/usr/bin/env python3
"""Lightweight pre-publication privacy check.

Scans tracked files for personal absolute paths.  Additional sensitive terms
(game titles, ROM file names, hashes) are never stored in this repository:
put them one per line in the file named by $OSS_PRIVACY_DENYLIST and they are
checked too.
"""
import os
import re
import subprocess
import sys
from pathlib import Path

PATH_PATTERNS = [
    re.compile(rb"/home/[A-Za-z0-9._-]+/"),
    re.compile(rb"/Users/[A-Za-z0-9._-]+/"),
    re.compile(rb"[A-Za-z]:\\\\Users\\\\[A-Za-z0-9._-]+\\\\"),
]


def tracked_files():
    out = subprocess.run(["git", "ls-files", "-z"], capture_output=True,
                         check=True).stdout
    return [f for f in out.split(b"\0") if f]


def main() -> int:
    denylist = []
    env = os.environ.get("OSS_PRIVACY_DENYLIST")
    if env and Path(env).exists():
        denylist = [line.strip().encode() for line in
                    Path(env).read_text().splitlines() if line.strip()]

    problems = []
    for name in tracked_files():
        data = Path(name.decode()).read_bytes()
        for pat in PATH_PATTERNS:
            for m in pat.finditer(data):
                problems.append(f"{name.decode()}: absolute path "
                                f"{m.group().decode(errors='replace')}")
        for term in denylist:
            if term in data:
                problems.append(f"{name.decode()}: denylisted term")
    if problems:
        print("privacy check FAILED:", file=sys.stderr)
        for p in problems:
            print("  " + p, file=sys.stderr)
        return 1
    print(f"privacy check: PASS ({len(tracked_files())} tracked files)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
