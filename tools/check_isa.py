# SPDX-License-Identifier: MIT
#!/usr/bin/env python3
"""Reject ARMv4+ instructions that the ARM60 (ARMv3) does not implement."""
import re
import subprocess
import sys

FORBIDDEN = [
    "ldrh", "strh", "ldrsb", "ldrsh", "ldrd", "strd",
    "bx", "blx", "clz", "bkpt", "smlal", "umlal", "smull", "umull",
    "swp", "swpb", "ldrd", "strd",
]

LINE = re.compile(r"^\s*[0-9a-f]+:\s+(?:[0-9a-f]{8}\s+)?([a-z][a-z0-9.]*)\s*(.*)$")


def main() -> int:
    if len(sys.argv) != 3:
        print("usage: check_isa.py OBJDUMP ELF", file=sys.stderr)
        return 2
    objdump, elf = sys.argv[1], sys.argv[2]
    out = subprocess.run([objdump, "-d", elf], capture_output=True, text=True,
                         check=True).stdout
    bad = []
    for line in out.splitlines():
        m = LINE.match(line)
        if not m:
            continue
        mnemonic = m.group(1)
        if mnemonic in FORBIDDEN:
            bad.append(line.strip())
    if bad:
        print("forbidden ARMv4+ instructions:", file=sys.stderr)
        for line in bad[:40]:
            print("  " + line, file=sys.stderr)
        return 1
    print("ISA check: no forbidden instructions")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
