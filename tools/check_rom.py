# SPDX-License-Identifier: MIT
#!/usr/bin/env python3
"""Structural checks for the built 1 MiB 3DO boot ROM image."""
import struct
import sys
from pathlib import Path

ROM_SIZE = 1 << 20
ROM_BASE = 0x03000000
TAG_BLOCK = 0x1000


def be32(b, off):
    return struct.unpack(">I", b[off:off + 4])[0]


def fail(msg):
    print("ROM check FAIL:", msg, file=sys.stderr)
    raise SystemExit(1)


def main():
    if len(sys.argv) != 2:
        print("usage: check_rom.py IMAGE", file=sys.stderr)
        return 2
    rom = Path(sys.argv[1]).read_bytes()
    if len(rom) != ROM_SIZE:
        fail(f"size {len(rom)} != {ROM_SIZE}")

    # Reset entry: ldr pc,[pc,#-4] with an absolute high-ROM target, or b.
    first = be32(rom, 0)
    if first >> 24 == 0xEA:
        target = ROM_BASE + 8 + ((first & 0xFFFFFF) << 2)
        if not (ROM_BASE <= target < ROM_BASE + ROM_SIZE):
            fail(f"reset branch target {target:#x} outside ROM")
    elif first == 0xE51FF004:
        target = be32(rom, 4)
        if not (ROM_BASE <= target < ROM_BASE + ROM_SIZE):
            fail(f"reset load target {target:#x} outside ROM")
    elif first == 0xE59FF018:
        # Low-alias exception table: eight "ldr pc, [pc, #0x18]" entries with
        # their targets in the literal pool at 0x20..0x3C.
        for i in range(8):
            if be32(rom, i * 4) != 0xE59FF018:
                fail(f"vector {i} is not ldr pc,[pc,#0x18]")
            target = be32(rom, 0x20 + i * 4)
            if not (ROM_BASE <= target < ROM_BASE + ROM_SIZE):
                fail(f"vector {i} target {target:#x} outside ROM")
    else:
        fail(f"unexpected reset word {first:#010x}")

    # RomTag table.
    tags = []
    off = TAG_BLOCK
    while off + 32 <= TAG_BLOCK + 0x100:
        e = rom[off:off + 32]
        if e[0] == 0:
            break
        tags.append((e[0], e[1], be32(rom, off + 8), be32(rom, off + 12),
                     be32(rom, off + 16)))
        off += 32
    else:
        fail("RomTag table does not terminate")
    if not tags:
        fail("empty RomTag table")

    dipir = [t for t in tags if t[0] == 0x10 and t[1] == 0x20]
    kernel = [t for t in tags if t[0] == 0x10 and t[1] == 0x31]
    if not dipir:
        fail("no ROM_DIPIR tag")
    if not kernel:
        fail("no ROM_KERNEL_CD tag")
    _sub, _typ, rel, size, dest = dipir[0]
    abs_off = TAG_BLOCK + rel
    if not (0 < abs_off and abs_off + size <= ROM_SIZE):
        fail(f"dipir range {abs_off:#x}+{size:#x} outside ROM")
    if dest != 0x200:
        fail(f"dipir destination {dest:#x} != 0x200")
    _sub, _typ, krel, ksize, _kd = kernel[0]
    if TAG_BLOCK + krel + ksize > ROM_SIZE:
        fail("kernel placeholder outside ROM")

    print(f"ROM check: PASS ({len(rom)} bytes, {len(tags)} RomTag records)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
